# Connector CRM — Deploy Guide

## Prerequisites

- VPS with Python 3.11+, nginx
- PocketBase already running at `_`
- Access to `_` admin

---

## Step 1 — Clone and install

```bash
cd /opt
git clone <repo> connector-crm
cd connector-crm/backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

---

## Step 2 — Configure .env

```bash
cp .env.example .env
nano .env
```

Fill in:
| Key | Where to get it |
|-----|-----------------|
| `PB_PASSWORD` | Your PocketBase admin password |
| `VIA_AI_API_URL` | Via.ai API base URL (check Via.ai MCP docs or dashboard) |
| `VIA_AI_API_KEY` | Via.ai API key |
| `BD_CONNECTOR_API_KEY` | Create a new key at brightdata.com → dedicated for this project |
| `SLACK_WEBHOOK_URL` | See Step 4 |
| `SLACK_SIGNING_SECRET` | See Step 4 |

**Via.ai field mapping:** Run `python -c "from sync import _fetch_via_contacts; print(__import__('json').dumps(_fetch_via_contacts()[:1], indent=2))"` after setting `VIA_AI_API_URL` and `VIA_AI_API_KEY` to inspect the raw response. Adjust `CIRCLE_MAP` in `sync.py` to match the actual circle field values.

---

## Step 3 — Create PocketBase collections

```bash
cd /opt/connector-crm
python schema/setup_collections.py
```

Verify at `https://_/_/` — you should see 4 new collections.

---

## Step 4 — Set up Slack

### a) Create incoming webhook

1. Go to `api.slack.com/apps` → your app → Incoming Webhooks
2. Create a new `#connector-nudges` channel
3. Add webhook → copy URL → paste as `SLACK_WEBHOOK_URL` in `.env`

### b) Enable interactive components (for Done/Snooze/Dismiss buttons)

1. In your Slack app: Features → Interactivity & Shortcuts → ON
2. Set Request URL: `https://your-domain.com/slack/actions`
3. Copy the Signing Secret → paste as `SLACK_SIGNING_SECRET` in `.env`
4. Reinstall app to workspace

---

## Step 5 — Seed test data (optional)

```bash
cd /opt/connector-crm/backend/src
python seed.py
python run_signals.py --no-linkedin --no-news  # test decay detection only
python run_digest.py                            # test Slack message
```

---

## Step 6 — systemd services

**`/etc/systemd/system/connector-api.service`**
```ini
[Unit]
Description=Connector CRM API
After=network.target

[Service]
User=ubuntu
WorkingDirectory=/opt/connector-crm/backend/src
EnvironmentFile=/opt/connector-crm/backend/.env
ExecStart=/opt/connector-crm/backend/venv/bin/python run_api.py
Restart=always

[Install]
WantedBy=multi-user.target
```

```bash
systemctl enable connector-api
systemctl start connector-api
```

---

## Step 7 — nginx

```nginx
server {
    server_name your-domain.com;

    location /slack/ {
        proxy_pass http://127.0.0.1:8002;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }

    location /health {
        proxy_pass http://127.0.0.1:8002;
    }
}
```

Certbot: `certbot --nginx -d your-domain.com`

---

## Step 8 — cron jobs

```cron
# Via.ai sync — nightly 2am
0 2 * * * /opt/connector-crm/backend/venv/bin/python /opt/connector-crm/backend/src/run_sync.py >> /var/log/connector-sync.log 2>&1

# Signal detection — daily 6am
0 6 * * * /opt/connector-crm/backend/venv/bin/python /opt/connector-crm/backend/src/run_signals.py >> /var/log/connector-signals.log 2>&1

# Slack digest — weekday mornings 8am
0 8 * * 1-5 /opt/connector-crm/backend/venv/bin/python /opt/connector-crm/backend/src/run_digest.py >> /var/log/connector-digest.log 2>&1
```

---

## Troubleshooting

| Symptom | Check |
|---------|-------|
| No contacts syncing | `VIA_AI_API_URL`/`VIA_AI_API_KEY` set? Run `run_sync.py` manually. |
| No signals firing | Run `run_signals.py --no-linkedin --no-news` to test decay only |
| Slack buttons not working | Verify `your-domain.com/slack/actions` is reachable; check nginx + systemd |
| LinkedIn signals empty | `BD_CONNECTOR_API_KEY` set? Bright Data zone active? |
| Duplicate decay signals | Dedup runs before firing — check for stale `pending` records in PocketBase |

---

## V2 Checklist

- [ ] Action type picker — Slack modal on Done button (LinkedIn DM / Email / etc.)
- [ ] Snooze 2 weeks button
- [ ] `engagement_outbound` signal — connector engaged with a target contact's LinkedIn post
- [ ] Auto-promote manual signals to watch rules
- [ ] Migrate to Supabase when multi-user (Lucas adoption trigger)
