"""
Connector CRM — Signal Detection

Runs daily. For each active contact:
  1. Decay      — purely local date math, no external calls
  2. job_change — Bright Data: scrape LinkedIn profile, compare title/company
  3. post       — Bright Data: check for LinkedIn posts in last 7 days
  4. news       — Bright Data: Google News search for company domain
  5. engagement_inbound — V2 (requires scraping Paul's LinkedIn posts)

Before firing a signal, checks for an existing pending signal of the same type
for the same contact (dedup).
"""

import re
from datetime import date, datetime, timedelta, timezone

from bs4 import BeautifulSoup

from bright_data import bd_get
from pb import pb

# ---------------------------------------------------------------------------
# Tier decay thresholds (days since last_outreach_date)
# ---------------------------------------------------------------------------

DECAY_THRESHOLDS = {
    "circle_1": 30,
    "circle_2": 60,
    "circle_3": 90,
}


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _days_since(date_str: str | None) -> int | None:
    if not date_str:
        return None
    try:
        d = datetime.fromisoformat(date_str.replace("Z", "+00:00")).date()
        return (_today() - d).days
    except (ValueError, TypeError):
        return None


def _has_pending(contact_id: str, signal_type: str) -> bool:
    existing = pb.list(
        "connector_signals",
        filter=f"contact_id='{contact_id}'&&signal_type='{signal_type}'&&status='pending'",
        per_page=1,
    )
    return bool(existing)


def _fire_signal(contact_id: str, signal_type: str, note: str, rule_id: str | None = None) -> None:
    if _has_pending(contact_id, signal_type):
        return  # dedup — already surfaced
    pb.create("connector_signals", {
        "contact_id": contact_id,
        "signal_type": signal_type,
        "signal_date": datetime.now(timezone.utc).isoformat(),
        "signal_note": note,
        "status": "pending",
        "source_signal_rule_id": rule_id or "",
    })
    print(f"    → signal: {signal_type} — {note[:60]}")


# ---------------------------------------------------------------------------
# Decay
# ---------------------------------------------------------------------------

def check_decay(contact: dict) -> None:
    tier = contact.get("tier", "circle_3")
    threshold = DECAY_THRESHOLDS.get(tier, 90)
    days = _days_since(contact.get("last_outreach_date"))

    if days is None:
        # Never reached out — treat as maximum decay
        days = 999

    if days >= threshold:
        note = (
            f"No contact in {days} days (threshold: {threshold}d for {tier.replace('_', ' ').title()})"
        )
        _fire_signal(contact["id"], "decay", note)


# ---------------------------------------------------------------------------
# LinkedIn job_change
# ---------------------------------------------------------------------------

_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title", re.IGNORECASE | re.DOTALL)


def _extract_linkedin_headline(html: str) -> str | None:
    """
    Extract current job headline from LinkedIn profile HTML.
    LinkedIn renders client-side, so this targets the og:description meta tag
    which Bright Data's renderer typically populates with the headline.

    TODO: Validate this against actual Bright Data output and adjust selectors.
    """
    soup = BeautifulSoup(html, "html.parser")

    # Try og:description first (most reliable across LinkedIn layouts)
    og_desc = soup.find("meta", property="og:description")
    if og_desc and og_desc.get("content"):
        return og_desc["content"].strip()

    # Fallback: look for the headline in structured data
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            import json
            data = json.loads(script.string or "{}")
            if data.get("@type") == "Person" and data.get("jobTitle"):
                company = ""
                if data.get("worksFor"):
                    company = data["worksFor"][0].get("name", "") if isinstance(data["worksFor"], list) else data["worksFor"].get("name", "")
                return f"{data['jobTitle']} at {company}".strip(" at")
        except Exception:
            pass

    return None


def check_job_change(contact: dict) -> None:
    linkedin_url = contact.get("linkedin_url", "")
    if not linkedin_url:
        return

    resp = bd_get(linkedin_url)
    if not resp or resp.status_code != 200:
        return

    headline = _extract_linkedin_headline(resp.text)
    if not headline:
        return

    # Check if company or title looks different from stored values
    stored_company = (contact.get("company") or "").lower()
    stored_title = (contact.get("title") or "").lower()
    headline_lower = headline.lower()

    company_match = stored_company and stored_company in headline_lower
    title_match = stored_title and stored_title in headline_lower

    if stored_company and not company_match:
        _fire_signal(
            contact["id"],
            "job_change",
            f"Possible new role: '{headline}' (was: {contact.get('title', '?')} at {contact.get('company', '?')})",
        )
    elif stored_title and not title_match and company_match:
        _fire_signal(
            contact["id"],
            "job_change",
            f"Possible title change: '{headline}' (was: {contact.get('title', '?')})",
        )


# ---------------------------------------------------------------------------
# LinkedIn post
# ---------------------------------------------------------------------------

def check_linkedin_post(contact: dict) -> None:
    linkedin_url = contact.get("linkedin_url", "")
    if not linkedin_url:
        return

    activity_url = linkedin_url.rstrip("/") + "/recent-activity/all/"
    resp = bd_get(activity_url)
    if not resp or resp.status_code != 200:
        return

    soup = BeautifulSoup(resp.text, "html.parser")

    # Look for relative timestamps indicating recent activity
    # LinkedIn activity pages show "Xd", "Xh", "Xm" relative times
    # TODO: Validate these selectors against actual Bright Data output
    time_elements = soup.find_all("time")
    recent_cutoff = _today() - timedelta(days=7)

    for elem in time_elements:
        datetime_attr = elem.get("datetime", "")
        if datetime_attr:
            try:
                post_date = datetime.fromisoformat(datetime_attr.replace("Z", "+00:00")).date()
                if post_date >= recent_cutoff:
                    _fire_signal(
                        contact["id"],
                        "post",
                        f"{contact.get('name')} posted on LinkedIn on {post_date}",
                    )
                    return  # one signal per run is enough
            except (ValueError, TypeError):
                pass

    # Fallback: look for "ago" text suggesting recent activity
    text = resp.text.lower()
    if any(marker in text for marker in [" hours ago", " hour ago", "yesterday", " days ago"]):
        _fire_signal(
            contact["id"],
            "post",
            f"{contact.get('name')} has recent LinkedIn activity",
        )


# ---------------------------------------------------------------------------
# Company news
# ---------------------------------------------------------------------------

_NEWS_SOURCES = "site:techcrunch.com OR site:crunchbase.com OR site:businesswire.com OR site:prnewswire.com"


def check_news(contact: dict) -> None:
    company = contact.get("company", "").strip()
    if not company:
        return

    search_url = f"https://www.google.com/search?q=\"{company}\"&tbm=nws&tbs=qdr:w"
    resp = bd_get(search_url)
    if not resp or resp.status_code != 200:
        return

    soup = BeautifulSoup(resp.text, "html.parser")

    # Google News results typically appear as <div class="g"> or <div class="BNeawe">
    # This is a best-effort parse — LinkedIn/Google may render differently via Bright Data
    # TODO: Validate selectors against actual Bright Data output
    result_blocks = soup.find_all("div", class_=re.compile(r"^(g|BNeawe|tF2Cxc)"))

    if result_blocks:
        first = result_blocks[0].get_text(" ", strip=True)[:200]
        _fire_signal(
            contact["id"],
            "news",
            f"Recent news about {company}: {first}",
        )


# ---------------------------------------------------------------------------
# Main runner
# ---------------------------------------------------------------------------

def run_signals(
    *,
    check_decay_enabled: bool = True,
    check_linkedin_enabled: bool = True,
    check_news_enabled: bool = True,
    dry_run: bool = False,
) -> dict:
    contacts = pb.list("connector_contacts", per_page=500)
    print(f"[signals] Processing {len(contacts)} contacts")

    stats = {"decay": 0, "job_change": 0, "post": 0, "news": 0, "errors": 0}

    for contact in contacts:
        name = contact.get("name", contact["id"])
        print(f"\n  [{contact.get('tier', '?')}] {name}")

        try:
            if check_decay_enabled:
                before = _count_pending(contact["id"])
                check_decay(contact)
                if _count_pending(contact["id"]) > before:
                    stats["decay"] += 1

            if check_linkedin_enabled and not dry_run:
                before = _count_pending(contact["id"], "job_change")
                check_job_change(contact)
                if _count_pending(contact["id"], "job_change") > before:
                    stats["job_change"] += 1

                before = _count_pending(contact["id"], "post")
                check_linkedin_post(contact)
                if _count_pending(contact["id"], "post") > before:
                    stats["post"] += 1

            if check_news_enabled and not dry_run:
                before = _count_pending(contact["id"], "news")
                check_news(contact)
                if _count_pending(contact["id"], "news") > before:
                    stats["news"] += 1

        except Exception as e:
            print(f"    [error] {name}: {e}")
            stats["errors"] += 1

    print(f"\n[signals] Done: {stats}")
    return stats


def _count_pending(contact_id: str, signal_type: str | None = None) -> int:
    f = f"contact_id='{contact_id}'&&status='pending'"
    if signal_type:
        f = f"contact_id='{contact_id}'&&signal_type='{signal_type}'&&status='pending'"
    return len(pb.list("connector_signals", filter=f, per_page=500))
