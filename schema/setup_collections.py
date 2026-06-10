"""
Connector CRM — PocketBase Collection Setup

Creates all 4 collections in PocketBase and seeds the 5 system signal rules.

Run once at deploy time:
    python schema/setup_collections.py

Collections created:
  1. connector_target_contacts  (V2 stub — no inbound relations)
  2. connector_contacts          (Via.ai sync target)
  3. connector_signal_rules      (watch patterns)
  4. connector_signals           (event log)
"""

import json
import os
import sys
from pathlib import Path

import requests

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

PB_URL = os.environ.get("PB_URL", "http://localhost:8090")
PB_EMAIL = os.environ.get("PB_EMAIL", "")
PB_PASSWORD = os.environ.get("PB_PASSWORD", "")

_env = Path(__file__).parent.parent / "backend" / ".env"
if _env.exists():
    for line in _env.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

PB_PASSWORD = os.environ.get("PB_PASSWORD", PB_PASSWORD)


def _auth() -> str:
    resp = requests.post(
        f"{PB_URL}/api/collections/_superusers/auth-with-password",
        json={"identity": PB_EMAIL, "password": PB_PASSWORD},
    )
    resp.raise_for_status()
    return resp.json()["token"]


def _headers(token: str) -> dict:
    return {"Authorization": token, "Content-Type": "application/json"}


def _create_collection(token: str, payload: dict) -> dict:
    resp = requests.post(
        f"{PB_URL}/api/collections",
        headers=_headers(token),
        json=payload,
    )
    if resp.status_code == 400 and "already exists" in resp.text:
        print(f"  [skip] {payload['name']} already exists")
        r = requests.get(f"{PB_URL}/api/collections/{payload['name']}", headers=_headers(token))
        r.raise_for_status()
        return r.json()
    resp.raise_for_status()
    data = resp.json()
    print(f"  [ok]   {payload['name']} created (id={data['id']})")
    return data


# ---------------------------------------------------------------------------
# Collection definitions
# ---------------------------------------------------------------------------

def _text(name: str, *, required: bool = False, max: int = 0) -> dict:
    return {"type": "text", "name": name, "required": required,
            "max": max, "min": 0, "pattern": "", "autogeneratePattern": "",
            "primaryKey": False, "hidden": False, "presentable": False}


def _url(name: str, *, required: bool = False) -> dict:
    return {"type": "url", "name": name, "required": required,
            "hidden": False, "presentable": False}


def _date(name: str, *, required: bool = False) -> dict:
    return {"type": "date", "name": name, "required": required,
            "hidden": False, "presentable": False}


def _bool(name: str, *, required: bool = False) -> dict:
    return {"type": "bool", "name": name, "required": required,
            "hidden": False, "presentable": False}


def _select(name: str, values: list[str], *, required: bool = False, max_select: int = 1) -> dict:
    return {"type": "select", "name": name, "required": required,
            "maxSelect": max_select, "values": values,
            "hidden": False, "presentable": False}


def _relation(name: str, collection_id: str, *, required: bool = False) -> dict:
    return {"type": "relation", "name": name, "required": required,
            "collectionId": collection_id, "cascadeDelete": False,
            "maxSelect": 1, "hidden": False, "presentable": False}


# ---------------------------------------------------------------------------
# Main setup
# ---------------------------------------------------------------------------

def setup(token: str) -> None:
    print("\n=== Creating collections ===\n")

    # 1. connector_target_contacts (V2 stub — create first, no inbound deps)
    tc = _create_collection(token, {
        "name": "connector_target_contacts",
        "type": "base",
        "fields": [
            _text("name", required=True),
            _text("company"),
            _url("linkedin_url"),
            _date("added_at"),
        ],
    })

    # 2. connector_contacts
    cc = _create_collection(token, {
        "name": "connector_contacts",
        "type": "base",
        "fields": [
            _text("via_id"),
            _text("name", required=True),
            _text("company"),
            _text("title"),
            _url("linkedin_url"),
            _select("tier", ["circle_1", "circle_2", "circle_3"]),
            _date("last_outreach_date"),
            _date("synced_at"),
        ],
    })

    # 3. connector_signal_rules  (contact_id relation; created_from_signal_id added later)
    sr = _create_collection(token, {
        "name": "connector_signal_rules",
        "type": "base",
        "fields": [
            _relation("contact_id", cc["id"]),          # nullable — system rules apply to all
            _select("rule_type", ["decay", "job_change", "linkedin_post", "domain_news", "keyword_mention"], required=True),
            _text("watch_source"),
            _select("frequency", ["daily", "weekly"], required=True),
            _bool("active"),
            _select("source", ["system", "user"], required=True),
            _text("created_from_signal_id"),             # text ref to signal id (avoids circular relation)
        ],
    })

    # 4. connector_signals
    _create_collection(token, {
        "name": "connector_signals",
        "type": "base",
        "fields": [
            _relation("contact_id", cc["id"], required=True),
            _select("signal_type", [
                "decay", "job_change", "post", "news", "engagement_inbound", "manual"
            ], required=True),
            _date("signal_date", required=True),
            _text("signal_note", max=2000),
            _select("status", ["pending", "actioned", "snoozed", "dismissed"], required=True),
            _date("snoozed_until"),
            _select("action_type", [
                "linkedin_dm", "comment_on_post", "email", "whatsapp_text",
                "phone_call", "met_in_person", "shared_something",
                "introduced_someone", "other",
            ]),
            _text("action_note", max=2000),
            _date("actioned_at"),
            _relation("source_signal_rule_id", sr["id"]),
            _relation("target_contact_id", tc["id"]),   # V2 stub
        ],
    })

    print("\n=== Seeding system signal rules ===\n")
    _seed_system_rules(token, sr["id"])


def _seed_system_rules(token: str, rules_collection_id: str) -> None:
    system_rules = [
        {
            "rule_type": "decay",
            "watch_source": "tier_thresholds:circle_1=30,circle_2=60,circle_3=90",
            "frequency": "daily",
            "active": True,
            "source": "system",
        },
        {
            "rule_type": "job_change",
            "watch_source": "linkedin_profile",
            "frequency": "weekly",
            "active": True,
            "source": "system",
        },
        {
            "rule_type": "linkedin_post",
            "watch_source": "linkedin_activity",
            "frequency": "daily",
            "active": True,
            "source": "system",
        },
        {
            "rule_type": "domain_news",
            "watch_source": "google_news",
            "frequency": "weekly",
            "active": True,
            "source": "system",
        },
        {
            "rule_type": "keyword_mention",
            "watch_source": "google_news",
            "frequency": "weekly",
            "active": True,
            "source": "system",
        },
    ]

    for rule in system_rules:
        resp = requests.post(
            f"{PB_URL}/api/collections/connector_signal_rules/records",
            headers=_headers(token),
            json=rule,
        )
        if resp.ok:
            print(f"  [ok]   system rule: {rule['rule_type']}")
        else:
            print(f"  [skip] {rule['rule_type']}: {resp.text[:80]}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    if not PB_PASSWORD:
        print("ERROR: PB_PASSWORD not set. Add it to backend/.env or set in environment.")
        sys.exit(1)
    token = _auth()
    setup(token)
    print(f"\nDone. Collections live at {PB_URL}/_/\n")
