"""
Via AI OAuth setup — run once to obtain and store a refresh token.

Usage:
  python3 setup_via_auth.py

Opens a browser for Via AI login, then stores access + refresh tokens to:
  ~/.connector-crm/via_tokens.json

The refresh token is long-lived (offline_access scope). The sync script uses
it to get fresh access tokens automatically without user interaction.
"""

import base64
import hashlib
import json
import os
import secrets
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Event

import requests

CLIENT_ID = "client_01KRR9505YD8J1R49019P851AN"
AUTH_ENDPOINT = "https://auth.connectvia.ai/oauth2/authorize"
TOKEN_ENDPOINT = "https://auth.connectvia.ai/oauth2/token"
REDIRECT_PORT = 29908
REDIRECT_URI = f"http://localhost:{REDIRECT_PORT}/oauth/callback"
SCOPES = "email openid profile offline_access"
TOKEN_FILE = Path.home() / ".connector-crm" / "via_tokens.json"


def _pkce() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return verifier, challenge


def _build_auth_url(challenge: str, state: str) -> str:
    params = {
        "response_type": "code",
        "client_id": CLIENT_ID,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "redirect_uri": REDIRECT_URI,
        "scope": SCOPES,
        "state": state,
    }
    return AUTH_ENDPOINT + "?" + urllib.parse.urlencode(params)


def _wait_for_code(state: str) -> str:
    """Start a local HTTP server and block until the OAuth callback arrives."""
    auth_code: list[str] = []
    done = Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/oauth/callback":
                self.send_response(404)
                self.end_headers()
                return
            params = urllib.parse.parse_qs(parsed.query)
            if params.get("state", [""])[0] != state:
                self._respond(400, "State mismatch — please retry.")
                return
            code = params.get("code", [""])[0]
            if not code:
                self._respond(400, "No code in callback.")
                return
            auth_code.append(code)
            self._respond(200, "Authenticated! You can close this tab and return to your terminal.")
            done.set()

        def _respond(self, status: int, msg: str):
            self.send_response(status)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(msg.encode())

        def log_message(self, *args):
            pass  # suppress access log

    server = HTTPServer(("localhost", REDIRECT_PORT), Handler)
    server.timeout = 1
    while not done.is_set():
        server.handle_request()
    server.server_close()

    if not auth_code:
        raise RuntimeError("No authorization code received.")
    return auth_code[0]


def _exchange(code: str, verifier: str) -> dict:
    resp = requests.post(
        TOKEN_ENDPOINT,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "client_id": CLIENT_ID,
            "redirect_uri": REDIRECT_URI,
        },
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()


def setup():
    verifier, challenge = _pkce()
    state = secrets.token_urlsafe(16)
    auth_url = _build_auth_url(challenge, state)

    print("\nOpening your browser for Via AI login...")
    print(f"If the browser doesn't open, visit:\n  {auth_url}\n")
    webbrowser.open(auth_url)

    print("Waiting for callback on localhost:29910 ...")
    code = _wait_for_code(state)
    print("Code received. Exchanging for tokens...")

    tokens = _exchange(code, verifier)

    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(json.dumps(tokens, indent=2))
    os.chmod(TOKEN_FILE, 0o600)

    if tokens.get("refresh_token"):
        print(f"\nSuccess! Refresh token stored at {TOKEN_FILE}")
        print("The sync will now auto-refresh tokens without any browser interaction.")
    else:
        print(f"\nWarning: no refresh_token in response. Stored tokens at {TOKEN_FILE}")
        print("You may need to re-run this script periodically.")

    return tokens


if __name__ == "__main__":
    setup()
