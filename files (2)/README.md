# Webex CC CSR Dashboard — Setup Guide

Fetches Contact Session Records (CSR) from Webex CC Analyzer
via the GraphQL Search API and displays them in a local NOC dashboard.

---

## Files

| File | Purpose |
|---|---|
| `auth.py` | OAuth2 flow — run once to get tokens |
| `fetcher.py` | Pulls CSR data from Webex CC Search API |
| `dashboard.html` | Local HTML dashboard — open in browser |

---

## Step 1 — Install requirements

```bash
pip install flask requests
```

---

## Step 2 — Configure auth.py

Open `auth.py` and fill in your Integration App credentials
from https://developer.webex.com/my-apps

```python
CLIENT_ID     = "C1234abcd..."
CLIENT_SECRET = "abcdef1234..."
REDIRECT_URI  = "http://localhost:9000/callback"
```

**Important:** In your Integration App settings on the developer portal,
add this exact Redirect URI if not already present:
```
http://localhost:9000/callback
```

Required scopes your Integration App must have:
- `cjp:config_read`  ← primary scope for Search API
- `cjp:config`       ← fallback
- `offline_access`   ← enables refresh token
- `spark:kms`        ← token encryption

---

## Step 3 — Run OAuth flow (run once)

```bash
python auth.py
```

- A browser window opens → log in with your Webex Admin account
- After login, `tokens.json` is saved automatically
- You'll see: `✅ Tokens saved to tokens.json`

Tokens last ~12 hours. The script auto-refreshes using refresh_token.
If refresh_token expires (~60 days), re-run auth.py.

---

## Step 4 — Fetch CSR data

```bash
# Last 24 hours (default)
python fetcher.py

# Last 48 hours
python fetcher.py --hours 48

# Today only
python fetcher.py --today

# Specific date
python fetcher.py --date 2025-06-04
```

Terminal output example:
```
──────────────────────────────────────────────────────────────
  Webex CC CSR Report Summary
──────────────────────────────────────────────────────────────
  Total Calls               1,247
  Normal Calls              1,098  (green)
  Abandoned Calls           89     (7.1%)
  Short Calls (<30s)        60     (4.8%)

  Termination Reasons:
    abandoned                  89  ████████████
    normal                  1,098  ████...
    system_error               18  ██
    ...

  Data saved to: csr_data.json
```

---

## Step 5 — Open the dashboard

**Option A — direct file open (simplest):**
Open `dashboard.html` in your browser, then click **Load csr_data.json**

**Option B — serve locally (auto-loads data):**
```bash
python -m http.server 8080
```
Visit: http://localhost:8080/dashboard.html
The dashboard auto-loads `csr_data.json` when served this way.

---

## Dashboard Features

| Section | What it shows |
|---|---|
| Metric cards | Total / Abandoned / Short / Normal call counts + rates |
| Call volume chart | Hourly bar chart of all calls |
| Termination reasons | Doughnut chart of why calls ended |
| Problematic queues | Horizontal bar — which queues have most abandons/shorts |
| Abandoned vs Short | Hourly line chart comparing both types |
| Abandoned table | All abandoned calls with queue, duration, reason |
| Short calls table | Calls under threshold with details |
| All CSRs table | Full searchable call list |

---

## Datacenter — Important

If your Webex CC org is **not US-based**, edit `fetcher.py`:

```python
# EU
SEARCH_ENDPOINT = "https://api.wxcc-eu1.cisco.com/search"

# ANZ
SEARCH_ENDPOINT = "https://api.wxcc-anz1.cisco.com/search"
```

Your datacenter is visible in your Webex Control Hub URL or
ask your Cisco TAC / Webex CC admin.

---

## Short Call Threshold

Edit in `fetcher.py` — default is 30 seconds:

```python
SHORT_CALL_THRESHOLD_SEC = 30
```

Adjust based on your IVR traversal time. If your IVR takes
~20 seconds before routing, set threshold to 25–30s.

---

## API Used

| Item | Value |
|---|---|
| API | Webex CC Search API (GraphQL) |
| Endpoint | `POST /search` |
| Query | `taskDetails` |
| Record type | CSR (Customer Session Record) |
| Auth | OAuth2 Authorization Code |
| Docs | https://developer.webex.com/webex-contact-center/docs/api/v1/search |

---

## Next Steps (when ready)

Ask for:
- `splunk_forwarder.py` — ships csr_data.json to Splunk HEC
- Auto-refresh mode — fetcher runs on schedule, dashboard polls every 5min
- PagerDuty alert when abandon rate exceeds threshold
