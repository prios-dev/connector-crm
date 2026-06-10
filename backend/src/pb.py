"""
PocketBase client — auth + CRUD helpers for the connector-crm collections.

Usage:
    from pb import pb

    contacts = pb.list("connector_contacts", filter="tier='circle_1'")
    pb.create("connector_signals", {...})
    pb.update("connector_signals", record_id, {"status": "actioned"})
"""

import os
import time
from pathlib import Path

import requests

# ---------------------------------------------------------------------------
# .env loading
# ---------------------------------------------------------------------------

_root = Path(__file__).parent.parent
for _name in (".env", ".env.local"):
    _path = _root / _name
    if _path.exists():
        for _line in _path.read_text().splitlines():
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _k, _v = _line.split("=", 1)
                os.environ.setdefault(_k.strip(), _v.strip())

PB_URL = os.environ.get("PB_URL", "http://localhost:8090")
PB_EMAIL = os.environ.get("PB_EMAIL", "")
PB_PASSWORD = os.environ.get("PB_PASSWORD", "")


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------

class PocketBase:
    def __init__(self, url: str, email: str, password: str) -> None:
        self._url = url.rstrip("/")
        self._email = email
        self._password = password
        self._token: str = ""
        self._token_exp: float = 0.0

    def _ensure_auth(self) -> None:
        if self._token and time.time() < self._token_exp - 60:
            return
        resp = requests.post(
            f"{self._url}/api/collections/_superusers/auth-with-password",
            json={"identity": self._email, "password": self._password},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        self._token = data["token"]
        # PocketBase superuser tokens expire in 1 day by default
        self._token_exp = time.time() + 86400

    def _headers(self) -> dict:
        self._ensure_auth()
        return {"Authorization": self._token}

    # -----------------------------------------------------------------------
    # CRUD
    # -----------------------------------------------------------------------

    def list(
        self,
        collection: str,
        *,
        filter: str = "",
        sort: str = "",
        expand: str = "",
        per_page: int = 200,
        page: int = 1,
    ) -> list[dict]:
        params: dict = {"perPage": per_page, "page": page}
        if sort:
            params["sort"] = sort
        if filter:
            params["filter"] = filter
        if expand:
            params["expand"] = expand
        resp = requests.get(
            f"{self._url}/api/collections/{collection}/records",
            headers=self._headers(),
            params=params,
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json().get("items", [])

    def get(self, collection: str, record_id: str) -> dict:
        resp = requests.get(
            f"{self._url}/api/collections/{collection}/records/{record_id}",
            headers=self._headers(),
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()

    def create(self, collection: str, data: dict) -> dict:
        resp = requests.post(
            f"{self._url}/api/collections/{collection}/records",
            headers=self._headers(),
            json=data,
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()

    def update(self, collection: str, record_id: str, data: dict) -> dict:
        resp = requests.patch(
            f"{self._url}/api/collections/{collection}/records/{record_id}",
            headers=self._headers(),
            json=data,
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()

    def delete(self, collection: str, record_id: str) -> None:
        resp = requests.delete(
            f"{self._url}/api/collections/{collection}/records/{record_id}",
            headers=self._headers(),
            timeout=15,
        )
        resp.raise_for_status()

    def first(self, collection: str, *, filter: str = "", sort: str = "") -> dict | None:
        items = self.list(collection, filter=filter, sort=sort, per_page=1)
        return items[0] if items else None


pb = PocketBase(PB_URL, PB_EMAIL, PB_PASSWORD)
