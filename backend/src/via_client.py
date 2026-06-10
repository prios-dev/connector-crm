"""
Via AI MCP client — calls the Via AI MCP server via HTTP using OAuth tokens.

Token priority (first valid source wins):
  1. ~/.connector-crm/via_tokens.json  — set up by setup_via_auth.py
     Has a refresh_token (offline_access scope) → auto-refreshes silently.
  2. ~/.mcp-auth/mcp-remote-*/[hash]_tokens.json  — mcp-remote / Claude Desktop
     Access token only, 15-min TTL. Fallback for quick use.

Run setup_via_auth.py once to get a persistent refresh token.

Circle name → tier mapping:
  A → circle_1  (highest priority)
  B → circle_2
  C → circle_3
"""

import base64
import hashlib
import json
import os
import time
from pathlib import Path

import requests

VIA_MCP_URL = "https://mcp.connectvia.ai/mcp"
TOKEN_ENDPOINT = "https://auth.connectvia.ai/oauth2/token"
CLIENT_ID = "client_01KRR9505YD8J1R49019P851AN"

_CONNECTOR_TOKEN_FILE = Path.home() / ".connector-crm" / "via_tokens.json"
_MCP_AUTH_DIR = Path.home() / ".mcp-auth"

# Maps Via AI single-letter circle names to connector_contacts tier values.
CIRCLE_TIER_MAP: dict[str, str] = {
    "A": "circle_1",
    "B": "circle_2",
    "C": "circle_3",
}


# ---------------------------------------------------------------------------
# Token management
# ---------------------------------------------------------------------------

def _jwt_exp(token: str) -> float:
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return float(json.loads(base64.urlsafe_b64decode(payload)).get("exp", 0))


def _is_valid(token: str, buffer_secs: int = 60) -> bool:
    try:
        return time.time() < _jwt_exp(token) - buffer_secs
    except Exception:
        return False


def _refresh_access_token(refresh_token: str) -> str:
    """Exchange a refresh token for a new access token. Updates the token file."""
    resp = requests.post(
        TOKEN_ENDPOINT,
        data={"grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": CLIENT_ID},
        timeout=15,
    )
    resp.raise_for_status()
    new_tokens = resp.json()

    # Persist updated tokens
    existing = json.loads(_CONNECTOR_TOKEN_FILE.read_text()) if _CONNECTOR_TOKEN_FILE.exists() else {}
    existing.update(new_tokens)
    _CONNECTOR_TOKEN_FILE.write_text(json.dumps(existing, indent=2))
    os.chmod(_CONNECTOR_TOKEN_FILE, 0o600)

    return new_tokens["access_token"]


def _load_connector_token() -> str | None:
    """Load from ~/.connector-crm/via_tokens.json, refreshing if needed."""
    if not _CONNECTOR_TOKEN_FILE.exists():
        return None
    data = json.loads(_CONNECTOR_TOKEN_FILE.read_text())
    access = data.get("access_token", "")
    if _is_valid(access):
        return access
    refresh = data.get("refresh_token", "")
    if refresh:
        print("[via_client] Access token expired — refreshing silently...")
        return _refresh_access_token(refresh)
    return None


def _load_mcp_remote_token() -> str | None:
    """Fallback: read the mcp-remote / Claude Desktop cached token."""
    url_hash = hashlib.md5(VIA_MCP_URL.encode()).hexdigest()
    if not _MCP_AUTH_DIR.exists():
        return None
    for version_dir in _MCP_AUTH_DIR.iterdir():
        if not version_dir.is_dir():
            continue
        candidate = version_dir / f"{url_hash}_tokens.json"
        if candidate.exists():
            data = json.loads(candidate.read_text())
            token = data.get("access_token", "")
            if _is_valid(token):
                return token
    return None


def get_access_token() -> str:
    token = _load_connector_token() or _load_mcp_remote_token()
    if token:
        return token
    raise RuntimeError(
        "No valid Via AI token found.\n"
        "Run: python3 setup_via_auth.py\n"
        "This opens a browser once and stores a refresh token for future syncs."
    )


# ---------------------------------------------------------------------------
# MCP HTTP transport
# ---------------------------------------------------------------------------

def _call(tool: str, args: dict) -> dict:
    """Call a Via AI MCP tool. Returns the parsed JSON data payload."""
    token = get_access_token()
    resp = requests.post(
        VIA_MCP_URL,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": args},
        },
        timeout=30,
    )
    resp.raise_for_status()
    # Response is SSE: "data: {...}\n\n"
    text = resp.text.strip()
    if text.startswith("data: "):
        text = text[6:]
    result = json.loads(text)
    if result.get("result", {}).get("isError"):
        raise RuntimeError(f"Via AI returned error for {tool}: {result}")
    content_text = result.get("result", {}).get("content", [{}])[0].get("text", "{}")
    return json.loads(content_text)


# ---------------------------------------------------------------------------
# High-level helpers
# ---------------------------------------------------------------------------

def get_circles() -> dict[str, str]:
    """Returns {circle_name: circle_id} for all user-defined circles."""
    data = _call("GetUserCircles", {})
    return {
        tag["name"]: tag["id"]
        for tag in data.get("data", {}).get("innerCircleTags", [])
    }


def get_all_members() -> list[dict]:
    """
    Fetch all circle members with full contact details, handling pagination.
    Returns a list of raw edge node dicts from the Via AI response.
    """
    members: list[dict] = []
    after: str | None = None

    while True:
        args: dict = {"first": 100}
        if after:
            args["after"] = after
        data = _call("GetUserCircleMembers", args)
        page = data.get("data", {}).get("innerCircleMembers", {})
        edges = page.get("edges", [])
        members.extend(edge["node"] for edge in edges)
        page_info = page.get("pageInfo", {})
        if not page_info.get("hasNextPage"):
            break
        after = page_info.get("endCursor")

    return members


def normalize_member(node: dict) -> dict:
    """
    Map a Via AI circle member node to connector_contacts fields.

    Via AI node shape:
      {id, person: {id, fullName, primaryEmail, primaryLinkedInUrl,
                    primaryEmployment: {companyName, jobTitle}},
       tags: [{name: "A"|"B"|"C"}]}
    """
    person = node.get("person") or {}
    employment = person.get("primaryEmployment") or {}
    tags = node.get("tags") or []

    tag_name = tags[0].get("name", "C") if tags else "C"
    tier = CIRCLE_TIER_MAP.get(tag_name, "circle_3")

    return {
        "via_id": person.get("id", ""),
        "name": person.get("fullName", ""),
        "email": person.get("primaryEmail", ""),
        "company": employment.get("companyName", ""),
        "title": employment.get("jobTitle", ""),
        "linkedin_url": person.get("primaryLinkedInUrl", ""),
        "tier": tier,
    }
