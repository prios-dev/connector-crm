"""
Connector CRM — Via AI Sync

Pulls circle members from the Via AI MCP server and upserts into PocketBase.
Nightly cron. Idempotent — safe to run multiple times.

Auth: Uses the OAuth token cached by mcp-remote (Claude Desktop).
      Token TTL is 15 minutes. If expired, open Claude Desktop, trigger any
      Via AI tool, then re-run within 15 minutes.

Via AI circle → PocketBase tier mapping:
  A → circle_1  (highest priority)
  B → circle_2
  C → circle_3
"""

from datetime import datetime, timezone

from pb import pb
from via_client import get_all_members, normalize_member


def run_sync(dry_run: bool = False) -> dict:
    print(f"[sync] Starting Via AI sync (dry_run={dry_run})")

    raw_members = get_all_members()
    print(f"[sync] Fetched {len(raw_members)} contacts from Via AI")

    stats = {"created": 0, "updated": 0, "skipped": 0, "errors": 0}

    # Load existing contacts indexed by via_id for O(1) lookup
    existing = {c["via_id"]: c for c in pb.list("connector_contacts", per_page=500) if c.get("via_id")}

    for node in raw_members:
        normalized = normalize_member(node)
        normalized["synced_at"] = datetime.now(timezone.utc).isoformat()
        via_id = normalized["via_id"]
        if not via_id:
            stats["skipped"] += 1
            continue

        try:
            if via_id in existing:
                record = existing[via_id]
                # Only update fields that changed (preserve last_outreach_date)
                changed = {
                    k: v for k, v in normalized.items()
                    if k not in ("last_outreach_date",) and record.get(k) != v
                }
                if changed:
                    if not dry_run:
                        pb.update("connector_contacts", record["id"], changed)
                    print(f"  [update] {normalized['name']} ({', '.join(changed.keys())})")
                    stats["updated"] += 1
                else:
                    stats["skipped"] += 1
            else:
                if not dry_run:
                    pb.create("connector_contacts", normalized)
                print(f"  [create] {normalized['name']} ({normalized['tier']})")
                stats["created"] += 1
        except Exception as e:
            print(f"  [error]  {normalized.get('name', via_id)}: {e}")
            stats["errors"] += 1

    print(f"[sync] Done: {stats}")
    return stats
