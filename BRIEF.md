# Connector CRM — Product Brief
> Planned: 2026-05-14 | Status: Ready to build

---

## Problem

Paul manages a network of connectors — people who can open doors to target accounts via warm introductions. These relationships need active maintenance: reached out to too infrequently, they go cold; ignored until the moment an intro is needed, the ask feels transactional.

There is no lightweight system for knowing *when* to reach out to a specific connector, *why now* is the right moment, and *what happened* the last time they talked.

---

## What This Is

A relationship warm-keeping engine. A signal layer that sits on top of Via.ai (which manages the connectors themselves) and answers one question every morning:

> **"Who should I reach out to today, and why?"**

It is not a CRM. It does not manage connectors (Via.ai does that). It does not manage targets (out of scope for V1). It monitors signals and surfaces timely nudges.

---

## Core Entities

### Contact
Synced nightly from Via.ai. Read-only source of truth here.

| Field | Notes |
|-------|-------|
| `via_id` | Via.ai identifier — dedup key for sync |
| `name`, `company`, `title`, `linkedin_url` | Pulled from Via.ai |
| `tier` | Read from Via.ai — not managed here |
| `last_outreach_date` | Stamped locally when a signal is actioned |
| `synced_at` | Last sync timestamp |

### Signal
An event that makes now a good time to reach out.

| Field | Notes |
|-------|-------|
| `contact_id` | Which connector |
| `signal_type` | `decay` / `job_change` / `post` / `news` / `engagement_inbound` / `manual` |
| `signal_date` | When detected |
| `signal_note` | One-line context ("just moved to Acme as VP Eng") |
| `status` | `pending` / `actioned` / `snoozed` / `dismissed` |
| `snoozed_until` | Populated if snoozed |
| `action_type` | Pick list (see below) — populated when actioned |
| `action_note` | Free text — populated for `other` or added context |
| `actioned_at` | Timestamp |
| `source_signal_rule_id` | Which rule fired this (nullable for manual) |
| `target_contact_id` | V2 hook — null in V1 |

**Action pick list** (when marking a signal actioned):
LinkedIn DM / Comment on their post / Email / WhatsApp or text / Phone or voice call / Met in person / Shared something with them / Introduced them to someone / Other (free text)

### Signal Rule
Watch patterns that generate signals. Two sources:

| Field | Notes |
|-------|-------|
| `contact_id` | Which connector this watches |
| `rule_type` | `decay` / `job_change` / `linkedin_post` / `domain_news` / `keyword_mention` |
| `watch_source` | URL, keyword, or domain being monitored |
| `frequency` | `daily` / `weekly` |
| `active` | Boolean |
| `source` | `system` (pre-defined, seeded at deploy) or `user` (promoted from manual signal) |
| `created_from_signal_id` | Null for system rules; populated for user-promoted rules |

**System rules (seeded at deploy, apply to all contacts):**
- Decay — fires when `last_outreach_date` exceeds tier threshold
- Job change — LinkedIn monitoring via Bright Data
- Post — connector published content on LinkedIn
- News — company domain mention / funding / acquisition
- Engagement inbound — connector engaged with Paul's content

**User-defined rules:** Paul promotes a manual signal to automatic by defining a watch source. Over time, repeated manual signals of the same pattern become candidates for automatic promotion. Full auto-inference (system learns the rule without Paul defining it) is V2.

### Target Contacts *(V2 stub — schema defined, not built)*
| Field | Notes |
|-------|-------|
| `name`, `company`, `linkedin_url` | Manual watch list |

---

## Signals — V1 vs V2 Scope

| Signal | V1 | V2 |
|--------|----|----|
| Decay (relationship going cold) | ✅ | ✅ |
| Job change | ✅ | ✅ |
| Connector published a post | ✅ | ✅ |
| Company news | ✅ | ✅ |
| Connector engaged with Paul's content | ✅ | ✅ |
| Connector engaged with a **target contact's** content | — | ✅ |
| Auto-inferred signal rules (ML) | — | ✅ |

The V2 `engagement_outbound` signal reintroduces TargetContact as an entity, requires scraping target contact post engagement lists, and correlates connector identity across two LinkedIn profiles. High intent signal ("strike now for intro") but materially more complex. `target_contact_id` is nullable on `signals` from day one to support this without schema changes.

---

## Day-to-Day Workflow

```
Via.ai sync (nightly)
    ↓
Signal detection (daily cron)
  ├── System rules: decay calc + Bright Data LinkedIn monitoring
  └── User rules: custom watch sources
    ↓
Daily Slack digest (each morning)
  "3 connectors to ping today" — name, signal, days since contact, suggested hook
    ↓
Paul decides (status = the decision)
  ├── Actioned → selects action type → last_outreach_date stamps today → decay resets
  ├── Snoozed → sets duration → resurfaces later → decay does NOT reset
  └── Dismissed → signal not relevant → decay does NOT reset
    ↓
Loop repeats
```

**Snooze vs Dismiss distinction:** Snooze = "I will reach out, just not today." Dismiss = "This signal isn't worth acting on." Only `actioned` resets the decay timer.

---

## Architecture

| Layer | Choice | Rationale |
|-------|--------|-----------|
| Database | PocketBase (`your-pocketbase-instance`) | Already running, zero new infrastructure |
| Signal detection | Python cron scripts | Same pattern as Job Monitor |
| LinkedIn monitoring | Bright Data MCP | Dedicated API key — separate from Job Monitor |
| Via.ai sync | Via.ai MCP (nightly cron) | MCP already available |
| Slack digest | Python cron + Slack Block Kit | Interactive Done/Snooze/Dismiss buttons |
| Slack callbacks | Thin FastAPI endpoint | Receives button payloads, updates PocketBase |
| Dashboard | PocketBase admin UI (early) → React app | Admin UI for testing; purpose-built view later |

**V2 migration trigger:** Multi-user (Lucas or team adoption) → migrate to Supabase for row-level security. Signal complexity alone does not require migration at Paul's data volume.

**V2 write contention note:** Add a raw scrape staging table before writing resolved signals to PocketBase — prevents SQLite write locking under high-frequency concurrent scrapes.

---

## MVP Build Sequence

1. **PocketBase schema** — create `contacts`, `signals`, `signal_rules` collections; seed 5 system rules; stub `target_contacts`
2. **Via.ai sync script** — nightly cron, upsert on `via_id`, handle tier updates and inactive connectors
3. **Signal detection cron** — decay calc + Bright Data calls for job_change / post / news / engagement_inbound
4. **Slack digest + callback endpoint** — morning cron + FastAPI for button interactions
5. **Dashboard** — PocketBase admin UI for early testing, React app in a follow-on session

---

## Resolved Decisions

| # | Question | Decision |
|---|----------|----------|
| 1 | Decay thresholds | Circle 1 = 30 days / Circle 2 = 60 days / Circle 3 = 90 days. Via.ai uses "circles" not tiers — same concept. Map circle labels from Via.ai sync at setup. |
| 2 | Slack channel | Create new dedicated channel: `#connector-nudges` |
| 3 | Snooze durations | 3 days / 1 week / 2 weeks — shown as Slack Block Kit buttons. Custom date available from dashboard for edge cases. |
| 4 | Bright Data API key | Create a new dedicated key for this project — keeps it isolated from Job Monitor. Setup task in build session. |

---

## Setup Tasks (build session)

- [ ] Create `#connector-nudges` Slack channel
- [ ] Create dedicated Bright Data API key for Connector CRM
- [ ] Confirm Via.ai circle label names from MCP (to map correctly to decay thresholds)
- [ ] Create PocketBase collections and seed system signal rules
