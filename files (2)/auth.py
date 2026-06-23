"""
auth.py — Webex OAuth2 Authorization Code Flow
================================================
Run this FIRST to get your access_token + refresh_token.
It opens a browser, you log in with your Webex admin account,
and tokens are saved to tokens.json for the fetcher to use.

Usage:
    python auth.py

Requirements:
    pip install flask requests
"""

import json
import os
import threading
import time
import webbrowser
from urllib.parse import urlencode, urlparse, parse_qs

import requests
from flask import Flask, request, redirect

# ─────────────────────────────────────────────────────
#  CREDENTIALS — loaded from credentials.py in parent folder
#  (parent folder is NOT served by the HTTP server)
# ─────────────────────────────────────────────────────
import sys
_PARENT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, _PARENT_DIR)
try:
    from credentials import CLIENT_ID, CLIENT_SECRET
except ImportError:
    print("❌  credentials.py not found in parent folder.")
    print("    Create it with CLIENT_ID and CLIENT_SECRET defined.")
    sys.exit(1)

REDIRECT_URI = "http://localhost:9000/callback"

SCOPES = " ".join([
    "cjp:config_read",
    "cjp:config",
    "cjp:config_write",
    "cjp:user",
    "cjp:task_write",
    "cjp:task_read",
])

# Stored in parent folder — never inside the web-served files (2) directory
TOKEN_FILE = os.path.join(_PARENT_DIR, "tokens.json")

# ─────────────────────────────────────────────────────

WEBEX_AUTH_URL  = "https://webexapis.com/v1/authorize"
WEBEX_TOKEN_URL = "https://webexapis.com/v1/access_token"

app = Flask(__name__)
auth_done = threading.Event()


def build_auth_url() -> str:
    params = {
        "client_id":     CLIENT_ID,
        "response_type": "code",
        "redirect_uri":  REDIRECT_URI,
        "scope":         SCOPES,
        "state":         "webex_csr_dashboard",
    }
    return f"{WEBEX_AUTH_URL}?{urlencode(params)}"


def exchange_code_for_tokens(code: str) -> dict:
    resp = requests.post(WEBEX_TOKEN_URL, data={
        "grant_type":    "authorization_code",
        "client_id":     CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "code":          code,
        "redirect_uri":  REDIRECT_URI,
    }, timeout=15)
    resp.raise_for_status()
    return resp.json()


def refresh_access_token(refresh_token: str) -> dict:
    """Call this when access_token expires (expires in ~12 hours)."""
    resp = requests.post(WEBEX_TOKEN_URL, data={
        "grant_type":    "refresh_token",
        "client_id":     CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "refresh_token": refresh_token,
    }, timeout=15)
    resp.raise_for_status()
    return resp.json()


def save_tokens(token_data: dict):
    token_data["saved_at"] = time.time()
    with open(TOKEN_FILE, "w") as f:
        json.dump(token_data, f, indent=2)
    print(f"\n✅  Tokens saved to {TOKEN_FILE}")
    print(f"    Access Token  : {token_data['access_token'][:40]}...")
    print(f"    Expires in    : {token_data.get('expires_in', '?')} seconds")
    print(f"    Refresh Token : {'present ✓' if token_data.get('refresh_token') else 'NOT present ✗'}\n")


def load_tokens() -> dict | None:
    if not os.path.exists(TOKEN_FILE):
        return None
    with open(TOKEN_FILE) as f:
        return json.load(f)


def get_valid_access_token() -> str:
    """
    Returns a valid access token, auto-refreshing if expired.
    Call this from fetcher.py instead of hardcoding tokens.
    """
    tokens = load_tokens()
    if not tokens:
        raise RuntimeError("No tokens.json found. Run auth.py first.")

    saved_at    = tokens.get("saved_at", 0)
    expires_in  = tokens.get("expires_in", 43200)  # 12h default
    elapsed     = time.time() - saved_at

    # Refresh if within 5 minutes of expiry
    if elapsed >= (expires_in - 300):
        print("⚠️  Access token expired — refreshing...")
        refresh_token = tokens.get("refresh_token")
        if not refresh_token:
            raise RuntimeError("No refresh_token available. Re-run auth.py.")
        new_tokens = refresh_access_token(refresh_token)
        save_tokens(new_tokens)
        return new_tokens["access_token"]

    return tokens["access_token"]


# ─────────────────────────────────────────────────────
#  OAUTH CALLBACK ROUTE
# ─────────────────────────────────────────────────────

@app.route("/callback")
def callback():
    error = request.args.get("error")
    if error:
        auth_done.set()
        return f"<h2>Auth Error: {error}</h2><p>{request.args.get('error_description','')}</p>", 400

    code  = request.args.get("code")
    state = request.args.get("state")

    if not code:
        auth_done.set()
        return "<h2>No code received</h2>", 400

    print(f"\n📥  Authorization code received. Exchanging for tokens...")
    try:
        tokens = exchange_code_for_tokens(code)
        save_tokens(tokens)
        auth_done.set()
        return """
        <html><body style='font-family:monospace;padding:2rem;background:#0d1117;color:#58d68d'>
        <h2>✅ Authentication Successful!</h2>
        <p>Tokens saved to <strong>tokens.json</strong></p>
        <p>You can close this window and run <strong>python fetcher.py</strong></p>
        </body></html>
        """
    except Exception as e:
        auth_done.set()
        return f"<h2>Token exchange failed</h2><pre>{e}</pre>", 500


# ─────────────────────────────────────────────────────
#  MAIN
# ─────────────────────────────────────────────────────

if __name__ == "__main__":
    if CLIENT_ID == "YOUR_CLIENT_ID":
        print("⚠️  Fill in CLIENT_ID and CLIENT_SECRET in auth.py first!")
        exit(1)

    auth_url = build_auth_url()
    print("\n" + "="*60)
    print("  Webex CC OAuth2 — Authorization Flow")
    print("="*60)
    print(f"\n  Opening browser for Webex login...")
    print(f"  If browser doesn't open, visit:\n  {auth_url}\n")

    # Start Flask in background thread
    server = threading.Thread(
        target=lambda: app.run(port=9000, debug=False, use_reloader=False),
        daemon=True
    )
    server.start()
    time.sleep(1)

    # Open browser
    webbrowser.open(auth_url)

    # Wait for callback
    print("  Waiting for Webex login...")
    auth_done.wait(timeout=120)

    if auth_done.is_set():
        print("  Auth flow complete. Run: python fetcher.py")
    else:
        print("  ⚠️  Timeout waiting for auth. Try again.")
