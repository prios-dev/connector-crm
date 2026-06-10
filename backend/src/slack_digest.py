"""
Connector CRM — Slack Digest

Sends a morning Block Kit digest of pending signals to #connector-nudges.
Each signal card has Done / Snooze 3d / Snooze 1w / Dismiss buttons.

Button interactions come back to the FastAPI /slack/actions endpoint.
Uses the `response_url` from each interaction to replace the original card
with a confirmation message (no bot token required).

Configure:
  SLACK_WEBHOOK_URL   — Incoming webhook for #connector-nudges
  ANTHROPIC_API_KEY   — Enables Claude-generated draft openers per signal
"""

import json
import os
from datetime import datetime, timezone

import requests

from pb import pb

SLACK_WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL", "")
MAX_NUDGES = int(os.environ.get("CONNECTOR_MAX_NUDGES", "5"))

SIGNAL_TYPE_LABELS = {
    "decay": "Relationship going cold",
    "job_change": "New role / company",
    "post": "Posted on LinkedIn",
    "news": "Company news",
    "engagement_inbound": "Engaged with your content",
    "manual": "Manual signal",
}

DAYS_SINCE_LABELS = {
    "circle_1": 30,
    "circle_2": 60,
    "circle_3": 90,
}


def _generate_opener(signal: dict, contact: dict) -> str | None:
    """Call Claude Haiku to draft a suggested message opener for this signal."""
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return None

    name = contact.get("name", "this person")
    title = contact.get("title", "")
    company = contact.get("company", "")
    tier = contact.get("tier", "circle_3").replace("_", " ")
    signal_type = signal.get("signal_type", "").replace("_", " ")
    signal_note = signal.get("signal_note", "")

    last_outreach = contact.get("last_outreach_date", "")
    if last_outreach:
        try:
            d = datetime.fromisoformat(last_outreach.replace("Z", "+00:00"))
            days = (datetime.now(timezone.utc) - d).days
            last_contact_str = f"{days} days ago"
        except Exception:
            last_contact_str = "unknown"
    else:
        last_contact_str = "never"

    contact_desc = name
    if title and company:
        contact_desc += f", {title} at {company}"
    elif company:
        contact_desc += f" at {company}"

    prompt = (
        f"You are helping Paul write a message to a connector in his network.\n\n"
        f"Contact: {contact_desc}\n"
        f"Relationship tier: {tier}\n"
        f"Signal: {signal_type} — {signal_note}\n"
        f"Last contact: {last_contact_str}\n\n"
        f"Write a 1-2 sentence suggested opener for Paul to send this person. "
        f"Direct, warm, specific to the signal — not a template. "
        f"No em dashes, no 'hope this finds you well', no filler. "
        f"Could be a LinkedIn DM, a text, or the opening line of an email. "
        f"Return only the message text, nothing else."
    )

    try:
        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": "claude-haiku-4-5-20251001",
                "max_tokens": 150,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()["content"][0]["text"].strip()
    except Exception as e:
        print(f"[digest] opener generation failed for {name}: {e}")
        return None


def _days_since_label(contact: dict) -> str:
    last = contact.get("last_outreach_date")
    if not last:
        return "never reached out"
    from datetime import datetime, timezone
    try:
        d = datetime.fromisoformat(last.replace("Z", "+00:00"))
        days = (datetime.now(timezone.utc) - d).days
        return f"{days}d ago"
    except Exception:
        return "unknown"


def _build_signal_block(signal: dict, contact: dict, opener: str | None = None) -> list[dict]:
    signal_id = signal["id"]
    signal_type = signal.get("signal_type", "manual")
    signal_note = signal.get("signal_note", "")
    label = SIGNAL_TYPE_LABELS.get(signal_type, signal_type.replace("_", " ").title())
    name = contact.get("name", "Unknown")
    company = contact.get("company", "")
    tier = contact.get("tier", "circle_3").replace("_", " ").title()
    days_label = _days_since_label(contact)

    header = f"*{name}*" + (f" · {company}" if company else "")
    subtext = f"`{label}` · {tier} · Last contact: {days_label}"
    if signal_note:
        subtext += f"\n> {signal_note}"

    blocks = [
        {"type": "divider"},
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"{header}\n{subtext}"},
        },
    ]

    if opener:
        blocks.append({
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": f"💬 _{opener}_"}],
        })

    blocks.append({
        "type": "actions",
        "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "✅ Done"},
                    "style": "primary",
                    "action_id": "signal_actioned",
                    "value": signal_id,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "⏰ Snooze 3d"},
                    "action_id": "signal_snooze_3d",
                    "value": signal_id,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "⏰ Snooze 1w"},
                    "action_id": "signal_snooze_7d",
                    "value": signal_id,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "❌ Dismiss"},
                    "style": "danger",
                    "action_id": "signal_dismissed",
                    "value": signal_id,
                },
            ],
        },
    ]
    return blocks


def send_digest() -> None:
    if not SLACK_WEBHOOK_URL:
        print("[digest] SLACK_WEBHOOK_URL not set — skipping")
        return

    # Load pending signals, sorted by urgency
    # Priority: decay > job_change > post > news > engagement_inbound > manual
    type_priority = {"decay": 0, "job_change": 1, "post": 2, "news": 3, "engagement_inbound": 4, "manual": 5}
    signals = pb.list(
        "connector_signals",
        filter="status='pending'",
        per_page=50,
    )

    # Also surface snoozed signals where snoozed_until has passed
    from datetime import datetime, timezone
    now_iso = datetime.now(timezone.utc).isoformat()
    snoozed = pb.list(
        "connector_signals",
        filter=f"status='snoozed'&&snoozed_until<='{now_iso}'",
        per_page=20,
    )
    for s in snoozed:
        pb.update("connector_signals", s["id"], {"status": "pending"})
        signals.append({**s, "status": "pending"})

    signals.sort(key=lambda s: type_priority.get(s.get("signal_type", "manual"), 99))
    signals = signals[:MAX_NUDGES]

    if not signals:
        print("[digest] No pending signals — nothing to send")
        return

    # Load contact data for each signal
    contact_cache: dict[str, dict] = {}
    for sig in signals:
        cid = sig.get("contact_id", "")
        if cid and cid not in contact_cache:
            try:
                contact_cache[cid] = pb.get("connector_contacts", cid)
            except Exception:
                contact_cache[cid] = {"name": "Unknown", "id": cid}

    # Build full Block Kit message
    header_blocks: list[dict] = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"Connector Nudges — {len(signals)} to review",
            },
        }
    ]

    has_anthropic = bool(os.environ.get("ANTHROPIC_API_KEY", ""))
    if has_anthropic:
        print(f"[digest] Generating openers for {len(signals)} signals...")
    else:
        print("[digest] ANTHROPIC_API_KEY not set — skipping draft openers")

    signal_blocks: list[dict] = []
    for sig in signals:
        cid = sig.get("contact_id", "")
        contact = contact_cache.get(cid, {"name": "Unknown", "id": cid})
        opener = _generate_opener(sig, contact) if has_anthropic else None
        signal_blocks.extend(_build_signal_block(sig, contact, opener))

    blocks = header_blocks + signal_blocks

    try:
        resp = requests.post(
            SLACK_WEBHOOK_URL,
            data=json.dumps({"blocks": blocks}),
            headers={"Content-Type": "application/json"},
            timeout=15,
        )
        resp.raise_for_status()
        print(f"[digest] Sent {len(signals)} nudges to Slack")
    except Exception as e:
        print(f"[digest] Failed to send Slack message: {e}")
