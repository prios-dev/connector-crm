"""
Connector CRM — FastAPI Slack Callback Endpoint

Receives button interaction payloads from Slack (Block Kit interactive messages).
Updates PocketBase, then posts a confirmation back via response_url.

Endpoints:
  POST /slack/actions    — Slack button interactions
  GET  /health           — Health check

Deploy this behind nginx at your-domain.com/slack/actions.
Set this URL as the Interactivity Request URL in your Slack app settings.
"""

import json
import os
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any

import requests
from fastapi import FastAPI, Form, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from pb import pb

app = FastAPI(title="Connector CRM API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["POST", "GET"],
    allow_headers=["*"],
)

SLACK_SIGNING_SECRET = os.environ.get("SLACK_SIGNING_SECRET", "")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _snooze_until(days: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def _post_response(response_url: str, text: str, replace: bool = True) -> None:
    if not response_url:
        return
    payload: dict[str, Any] = {"text": text}
    if replace:
        payload["replace_original"] = True
    try:
        requests.post(response_url, json=payload, timeout=10)
    except Exception as e:
        print(f"[api] Failed to post response_url: {e}")


# ---------------------------------------------------------------------------
# Slack signature verification (optional but recommended in production)
# ---------------------------------------------------------------------------

def _verify_slack_signature(request_body: bytes, timestamp: str, signature: str) -> bool:
    if not SLACK_SIGNING_SECRET:
        return True  # skip verification if secret not configured
    import hashlib
    import hmac
    base = f"v0:{timestamp}:{request_body.decode()}"
    expected = "v0=" + hmac.new(
        SLACK_SIGNING_SECRET.encode(), base.encode(), hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


# ---------------------------------------------------------------------------
# Action handlers
# ---------------------------------------------------------------------------

def _handle_actioned(signal_id: str) -> str:
    signal = pb.get("connector_signals", signal_id)
    if signal.get("status") != "pending":
        return "Already handled."

    pb.update("connector_signals", signal_id, {
        "status": "actioned",
        "actioned_at": _now(),
    })

    # Stamp last_outreach_date on the contact — resets the decay timer
    contact_id = signal.get("contact_id")
    if contact_id:
        pb.update("connector_contacts", contact_id, {
            "last_outreach_date": _now(),
        })

    contact = pb.get("connector_contacts", contact_id) if contact_id else {}
    name = contact.get("name", "this contact")
    return f"✅ Marked as done for *{name}*. Decay timer reset."


def _handle_snoozed(signal_id: str, days: int) -> str:
    signal = pb.get("connector_signals", signal_id)
    if signal.get("status") not in ("pending", "snoozed"):
        return "Already handled."

    pb.update("connector_signals", signal_id, {
        "status": "snoozed",
        "snoozed_until": _snooze_until(days),
    })

    contact = pb.get("connector_contacts", signal.get("contact_id", "")) if signal.get("contact_id") else {}
    name = contact.get("name", "this contact")
    return f"⏰ Snoozed {days}d for *{name}*. Will resurface in the next digest."


def _handle_dismissed(signal_id: str) -> str:
    signal = pb.get("connector_signals", signal_id)
    if signal.get("status") != "pending":
        return "Already handled."

    pb.update("connector_signals", signal_id, {"status": "dismissed"})

    contact = pb.get("connector_contacts", signal.get("contact_id", "")) if signal.get("contact_id") else {}
    name = contact.get("name", "this contact")
    return f"❌ Dismissed signal for *{name}*. Decay timer not reset."


ACTION_HANDLERS = {
    "signal_actioned": lambda sid, _: _handle_actioned(sid),
    "signal_snooze_3d": lambda sid, _: _handle_snoozed(sid, 3),
    "signal_snooze_7d": lambda sid, _: _handle_snoozed(sid, 7),
    "signal_snooze_14d": lambda sid, _: _handle_snoozed(sid, 14),
    "signal_dismissed": lambda sid, _: _handle_dismissed(sid),
}


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/slack/actions")
async def slack_actions(request: Request, payload: str = Form(...)):
    try:
        data = json.loads(urllib.parse.unquote(payload))
    except (json.JSONDecodeError, ValueError) as e:
        return Response(content=f"Bad payload: {e}", status_code=400)

    if data.get("type") != "block_actions":
        return Response(content="Unhandled interaction type", status_code=200)

    response_url = data.get("response_url", "")
    actions = data.get("actions", [])

    for action in actions:
        action_id = action.get("action_id", "")
        signal_id = action.get("value", "")

        handler = ACTION_HANDLERS.get(action_id)
        if not handler:
            continue

        try:
            reply = handler(signal_id, data)
            _post_response(response_url, reply)
        except Exception as e:
            print(f"[api] Error handling {action_id} for {signal_id}: {e}")
            _post_response(response_url, f"Error processing action: {e}")

    # Always return 200 immediately — Slack expects a fast response
    return Response(content="", status_code=200)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("api:app", host="0.0.0.0", port=8003, reload=False)
