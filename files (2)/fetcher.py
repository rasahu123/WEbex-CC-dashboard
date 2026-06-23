"""
fetcher.py — Webex CC CSR Report Fetcher
==========================================
Fetches Contact Session Records (CSR) from the Webex CC
Search API (GraphQL /taskDetails) and:

  1. Prints a summary to terminal
  2. Saves full data to csr_data.json for the dashboard

Usage:
    python fetcher.py                  # Last 24 hours
    python fetcher.py --hours 48       # Last 48 hours
    python fetcher.py --today          # Today only
    python fetcher.py --date 2025-06-04  # Specific date

Requirements:
    pip install requests
    tokens.json must exist (run auth.py first)
"""

import argparse
import json
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

# ─────────────────────────────────────────────────────
#  CONFIG
# ─────────────────────────────────────────────────────

# Webex CC datacenter — change if your org is not US
# US:   https://api.wxcc-us1.cisco.com/search
# EU:   https://api.wxcc-eu1.cisco.com/search
# ANZ:  https://api.wxcc-anz1.cisco.com/search
SEARCH_ENDPOINT = "https://api.wxcc-us1.cisco.com/search"

OUTPUT_FILE = "csr_data.json"
PAGE_SIZE   = 100    # Max per page (API supports up to 100)

# Short call threshold in seconds — calls shorter than this are flagged
SHORT_CALL_THRESHOLD_SEC = 20

# ─────────────────────────────────────────────────────
#  TOKEN LOADER (from auth.py)
# ─────────────────────────────────────────────────────

def get_access_token() -> str:
    try:
        from auth import get_valid_access_token
        return get_valid_access_token()
    except Exception as e:
        print(f"❌  Could not load token: {e}")
        print("    Run: python auth.py  first")
        sys.exit(1)

# ─────────────────────────────────────────────────────
#  GRAPHQL QUERY — CSR (taskDetails)
# ─────────────────────────────────────────────────────

def build_csr_query(from_epoch_ms: int, to_epoch_ms: int, cursor: str = None) -> str:
    """
    Uses taskDetails GraphQL query to fetch CSR fields.
    These are the exact fields available in Webex CC Analyzer CSR report.
    Ref: https://github.com/WebexSamples/webex-contact-center-api-samples
         /blob/main/reporting-samples/graphql-sample/DataDictionary/CSR.md
    """
    if cursor is None:
        pagination_arg = ""
    else:
        pagination_arg = f'pagination: {{ cursor: "{cursor}" }}'
    return """
    {
      taskDetails(
        from: %d
        to: %d
        %s
      ) {
        tasks {
          id
          status
          channelType
          direction
          abandonedType
          terminationType
          terminationReason
          totalDuration
          connectedDuration
          transferCount
          queueDuration
          selfserviceDuration
          lastEntryPoint {
            id
            name
          }
          lastQueue {
            id
            name
          }
          endedTime
          createdTime
          origin
          destination
        }
        pageInfo {
          hasNextPage
          endCursor
        }
      }
    }
    """ % (from_epoch_ms, to_epoch_ms, pagination_arg)


# ─────────────────────────────────────────────────────
#  API CALL
# ─────────────────────────────────────────────────────

def fetch_page(access_token: str, query: str) -> dict:
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type":  "application/json",
    }
    resp = requests.post(
        SEARCH_ENDPOINT,
        headers=headers,
        json={"query": query},
        timeout=30,
    )

    if resp.status_code == 401:
        print("❌  401 Unauthorized — token may be expired. Re-run auth.py")
        sys.exit(1)
    if resp.status_code == 403:
        print("❌  403 Forbidden — check scopes: cjp:config_read is required")
        sys.exit(1)
    if resp.status_code != 200:
        print(f"❌  API error {resp.status_code}: {resp.text[:300]}")
        sys.exit(1)

    data = resp.json()
    if "errors" in data:
        print(f"❌  GraphQL errors: {json.dumps(data['errors'], indent=2)}")
        sys.exit(1)

    return data


# ─────────────────────────────────────────────────────
#  FETCH ALL PAGES
# ─────────────────────────────────────────────────────

def fetch_all_csrs(from_epoch_ms: int, to_epoch_ms: int) -> list:
    access_token = get_access_token()
    all_tasks = []
    cursor = None
    page = 1

    from_dt = datetime.fromtimestamp(from_epoch_ms / 1000, tz=timezone.utc)
    to_dt   = datetime.fromtimestamp(to_epoch_ms   / 1000, tz=timezone.utc)
    print(f"\n  Fetching CSRs from {from_dt.strftime('%Y-%m-%d %H:%M UTC')} "
          f"to {to_dt.strftime('%Y-%m-%d %H:%M UTC')}")
    print(f"  Endpoint: {SEARCH_ENDPOINT}\n")

    while True:
        query = build_csr_query(from_epoch_ms, to_epoch_ms, cursor)
        print(f"  Fetching page {page} (offset: {cursor})...", end="", flush=True)

        data     = fetch_page(access_token, query)
        tasks    = data.get("data", {}).get("taskDetails", {}).get("tasks", [])
        page_info = data.get("data", {}).get("taskDetails", {}).get("pageInfo", {})

        all_tasks.extend(tasks)
        print(f" {len(tasks)} records (total: {len(all_tasks)})")

        if not page_info.get("hasNextPage"):
            break

        cursor = page_info.get("endCursor")
        page  += 1
        time.sleep(0.3)   # Rate-limit courtesy

    return all_tasks


# ─────────────────────────────────────────────────────
#  ANALYSIS
# ─────────────────────────────────────────────────────

def analyse_csrs(tasks: list) -> dict:
    total = len(tasks)
    abandoned, short_calls, normal = [], [], []

    for t in tasks:
        duration = t.get("totalDuration") or 0
        is_abandoned = bool(t.get("abandonedType"))

        if is_abandoned:
            abandoned.append(t)
        elif duration < SHORT_CALL_THRESHOLD_SEC and duration > 0:
            short_calls.append(t)
        else:
            normal.append(t)

    # Termination reason breakdown
    term_reasons = {}
    for t in tasks:
        reason = t.get("terminationType") or t.get("terminationReason") or "unknown"
        term_reasons[reason] = term_reasons.get(reason, 0) + 1

    # Queue breakdown
    queue_stats = {}
    for t in abandoned + short_calls:
        q = (t.get("lastQueue") or {}).get("name") or "Unknown Queue"
        queue_stats[q] = queue_stats.get(q, 0) + 1

    # Hourly distribution
    hourly = {}
    for t in tasks:
        ts = t.get("createdTime")
        if ts:
            try:
                dt = datetime.fromtimestamp(ts / 1000, tz=timezone.utc)
                hour_key = dt.strftime("%Y-%m-%d %H:00")
                hourly[hour_key] = hourly.get(hour_key, 0) + 1
            except Exception:
                pass

    return {
        "summary": {
            "total":        total,
            "abandoned":    len(abandoned),
            "short_calls":  len(short_calls),
            "normal":       len(normal),
            "abandon_rate": round(len(abandoned) / total * 100, 1) if total else 0,
            "short_rate":   round(len(short_calls) / total * 100, 1) if total else 0,
            "threshold_sec": SHORT_CALL_THRESHOLD_SEC,
            "fetched_at":   datetime.now(timezone.utc).isoformat(),
        },
        "termination_reasons": term_reasons,
        "queue_breakdown":     queue_stats,
        "hourly_distribution": dict(sorted(hourly.items())),
        "abandoned_calls":     abandoned[:500],    # Cap for dashboard
        "short_calls":         short_calls[:500],
        "all_tasks":           tasks[:1000],
    }


# ─────────────────────────────────────────────────────
#  TERMINAL PRINT
# ─────────────────────────────────────────────────────

BOLD  = "\033[1m"
RED   = "\033[1;31m"
YEL   = "\033[1;33m"
GRN   = "\033[0;32m"
CYAN  = "\033[0;36m"
RESET = "\033[0m"

def print_summary(analysis: dict):
    s = analysis["summary"]
    sep = "─" * 60

    print(f"\n{BOLD}{sep}{RESET}")
    print(f"{BOLD}  Webex CC CSR Report Summary{RESET}")
    print(f"{BOLD}{sep}{RESET}")
    print(f"  {'Total Calls':<25} {BOLD}{s['total']}{RESET}")
    print(f"  {'Normal Calls':<25} {GRN}{s['normal']}{RESET}")
    print(f"  {'Abandoned Calls':<25} {RED}{s['abandoned']}{RESET}  ({s['abandon_rate']}%)")
    print(f"  {'Short Calls (<{s[\"threshold_sec\"]}s)':<25} {YEL}{s['short_calls']}{RESET}  ({s['short_rate']}%)")
    print(f"\n  {BOLD}Termination Reasons:{RESET}")
    for reason, count in sorted(analysis["termination_reasons"].items(),
                                key=lambda x: -x[1]):
        bar = "█" * min(count, 40)
        print(f"    {reason:<30} {count:>5}  {CYAN}{bar}{RESET}")

    print(f"\n  {BOLD}Problematic Queues:{RESET}")
    for queue, count in sorted(analysis["queue_breakdown"].items(),
                               key=lambda x: -x[1])[:10]:
        print(f"    {queue:<35} {RED}{count}{RESET}")

    print(f"\n{sep}")
    print(f"  Data saved to: {OUTPUT_FILE}")
    print(f"  Open dashboard: python -m http.server 8080  then visit http://localhost:8080/dashboard.html")
    print(f"{sep}\n")


# ─────────────────────────────────────────────────────
#  MAIN
# ─────────────────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(description="Webex CC CSR Fetcher")
    parser.add_argument("--hours",  type=int,   default=24,    help="Hours to look back (default: 24)")
    parser.add_argument("--today",  action="store_true",       help="Fetch today only (midnight to now)")
    parser.add_argument("--date",   type=str,   default=None,  help="Specific date YYYY-MM-DD")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    now = datetime.now(timezone.utc)

    if args.date:
        day_start = datetime.strptime(args.date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        day_end   = day_start + timedelta(days=1)
        from_ms   = int(day_start.timestamp() * 1000)
        to_ms     = int(day_end.timestamp()   * 1000)
    elif args.today:
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        from_ms   = int(day_start.timestamp() * 1000)
        to_ms     = int(now.timestamp()       * 1000)
    else:
        from_ms   = int((now - timedelta(hours=args.hours)).timestamp() * 1000)
        to_ms     = int(now.timestamp() * 1000)

    print(f"\n{'='*60}")
    print(f"  Webex CC CSR Fetcher")
    print(f"{'='*60}")

    tasks    = fetch_all_csrs(from_ms, to_ms)
    analysis = analyse_csrs(tasks)

    # Save for dashboard
    with open(OUTPUT_FILE, "w") as f:
        json.dump(analysis, f, indent=2)

    print_summary(analysis)
