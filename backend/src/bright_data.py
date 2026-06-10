"""
Bright Data Web Unlocker client — shared by all signal detection modules.
Uses a dedicated API key for this project (separate from Job Monitor).
"""

import os
import time

import requests

BD_API_KEY = os.environ.get("BD_CONNECTOR_API_KEY", "")
BD_ZONE = os.environ.get("BD_CONNECTOR_ZONE", "web_unlocker1")

_MAX_RETRIES = 3
_BASE_DELAY = 2
_REQUEST_TIMEOUT = 60


def bd_get(url: str, *, zone: str | None = None) -> requests.Response | None:
    if not BD_API_KEY:
        print(f"  [bright_data] BD_CONNECTOR_API_KEY not set — skipping {url[:60]}")
        return None
    _zone = zone or BD_ZONE
    last_exc: Exception | None = None
    for attempt in range(_MAX_RETRIES):
        try:
            return requests.post(
                "https://api.brightdata.com/request",
                json={"zone": _zone, "url": url, "format": "raw"},
                headers={
                    "Authorization": f"Bearer {BD_API_KEY}",
                    "Content-Type": "application/json",
                },
                timeout=_REQUEST_TIMEOUT,
            )
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            last_exc = e
            if attempt < _MAX_RETRIES - 1:
                delay = _BASE_DELAY * (2 ** attempt)
                print(f"  [bright_data] timeout (attempt {attempt+1}/{_MAX_RETRIES}), retry in {delay}s")
                time.sleep(delay)
        except requests.RequestException as e:
            print(f"  [bright_data] request error: {e}")
            return None
    print(f"  [bright_data] failed after {_MAX_RETRIES} attempts: {last_exc}")
    return None
