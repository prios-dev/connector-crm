# Connector CRM

A relationship warm-keeping engine for people who manage a network of connectors — individuals who can open doors to target accounts via warm introductions.

Answers one question every morning: **"Who should I reach out to today, and why?"**

It is not a full CRM. It monitors relationship decay and external signals (job changes, LinkedIn posts, company news) and surfaces timely nudges via a daily Slack digest. Built on top of Via.ai for contact management.

Built as part of an AI-assisted GTM experiment. Peer-programmed with Claude Code.

---

## What It Does

1. Syncs contacts nightly from Via.ai
2. Runs daily signal detection per contact:
   - **Decay** — relationship going cold based on last outreach date and relationship tier
   - **Job change** — connector moved to a new role (Bright Data LinkedIn monitoring)
   - **Post** — connector published content on LinkedIn
   - **Company news** — funding, acquisition, or press mention
   - **Engagement inbound** — connector engaged with your content
3. Sends a morning Slack digest: top connectors to ping today, with context
4. Slack buttons let you mark each nudge as Done / Snooze / Dismiss
5. Actioning a nudge resets the decay timer; snoozing resurfaces it later; dismissing closes it without resetting

---

## Architecture

| Layer | Technology |
|-------|-----------|
| Database | PocketBase |
| Via.ai sync | Python cron script (nightly) |
| Signal detection | Python cron script (daily) |
| LinkedIn / news monitoring | Bright Data |
| Slack digest | Python + Slack Block Kit |
| Slack callbacks | FastAPI (Done / Snooze / Dismiss buttons) |

---

## Credentials Required

Copy `backend/.env.example` to `backend/.env` and fill in values.

| Variable | Where to get it |
|----------|----------------|
| `PB_URL` | Your PocketBase instance URL |
| `PB_EMAIL` | PocketBase admin email |
| `PB_PASSWORD` | PocketBase admin password |
| `VIA_AI_API_URL` | Via.ai API base URL |
| `VIA_AI_API_KEY` | Via.ai API key |
| `BD_CONNECTOR_API_KEY` | Bright Data console — create a dedicated key for this project |
| `BD_CONNECTOR_ZONE` | Bright Data zone (default: `web_unlocker1`) |
| `SLACK_WEBHOOK_URL` | Slack API → Incoming Webhooks → your `#connector-nudges` channel |
| `SLACK_SIGNING_SECRET` | Slack app → Basic Information → Signing Secret |
| `CONNECTOR_MAX_NUDGES` | Max nudges per daily digest (default: 5) |

---

## Setup

See `DEPLOY.md` for the full step-by-step guide. Quick summary:

### 1. Install dependencies

```bash
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # fill in credentials
```

### 2. Create PocketBase collections

```bash
python schema/setup_collections.py
```

Verify in your PocketBase admin — you should see 4 new collections: `contacts`, `signals`, `signal_rules`, `target_contacts`.

### 3. Set up Slack

- Create a `#connector-nudges` channel
- Add an Incoming Webhook → copy URL → set as `SLACK_WEBHOOK_URL`
- Enable Interactivity → set Request URL to `https://your-domain.com/slack/actions`
- Copy Signing Secret → set as `SLACK_SIGNING_SECRET`

### 4. Start the API service

```bash
cd backend/src
python run_api.py
```

Or register as a systemd service — see `DEPLOY.md`.

### 5. Set up cron jobs

```cron
# Via.ai sync — nightly 2am
0 2 * * * /path/to/venv/bin/python /path/to/backend/src/run_sync.py

# Signal detection — daily 6am
0 6 * * * /path/to/venv/bin/python /path/to/backend/src/run_signals.py

# Slack digest — weekday mornings 8am
0 8 * * 1-5 /path/to/venv/bin/python /path/to/backend/src/run_digest.py
```

---

## Testing

```bash
# Seed test contacts
python backend/src/seed.py

# Test decay detection only (no external API calls)
python backend/src/run_signals.py --no-linkedin --no-news

# Test Slack digest output
python backend/src/run_digest.py
```

---

## Via.ai Field Mapping

After setting `VIA_AI_API_URL` and `VIA_AI_API_KEY`, inspect the raw response to confirm field names:

```bash
python -c "from sync import _fetch_via_contacts; print(__import__('json').dumps(_fetch_via_contacts()[:1], indent=2))"
```

Adjust `CIRCLE_MAP` in `backend/src/sync.py` to match the actual circle/tier field values from your Via.ai instance.

---

## Relationship Tiers (Decay Thresholds)

| Tier | Decay fires after |
|------|------------------|
| Circle 1 (closest) | 30 days |
| Circle 2 | 60 days |
| Circle 3 | 90 days |

---

## Signal Actions

When you action a nudge in Slack, choose from:
LinkedIn DM / Comment on their post / Email / WhatsApp or text / Phone or voice call / Met in person / Shared something with them / Introduced them to someone / Other

Only **actioned** resets the decay timer. Snooze resurfaces without resetting. Dismiss closes without resetting.

---

## V2 Roadmap (Not Built)

- Action type picker — Slack modal on Done button
- `engagement_outbound` signal — connector engaged with a target contact's LinkedIn post
- Auto-promote manual signals to watch rules (schema stub already in place)
- Migrate to Supabase when multi-user
