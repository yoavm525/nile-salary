"""Reads a month's clock times and tips from nile-manager (its read-only
/api/reports/month-shifts page), with the same login as the nile-manager
web app.

The login is looked for in the data folder's nile_manager.json
({"url", "username", "password"}), else in nile-manager's own web_auth.json on
this PC. Each month read is also kept in the data folder, so the tab can show
it again without waiting for the site.
"""
from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from extras import data_dir

DEFAULT_URL = "https://nile-manager-web.onrender.com"
NILE_MANAGER_AUTH = Path.home() / "nile-manager" / "web_auth.json"
TIMEOUT = 180            # the free host may need a minute to wake up, then reads the mailbox


class NotConnected(Exception):
    """No login, or the site said no."""


def login() -> dict:
    for path in (data_dir() / "nile_manager.json", NILE_MANAGER_AUTH):
        try:
            found = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if found.get("username") and found.get("password"):
            return {"url": found.get("url") or DEFAULT_URL, "username": found["username"], "password": found["password"]}
    raise NotConnected(f"No nile-manager login found. Put {{\"username\", \"password\"}} in "
                       f"{data_dir() / 'nile_manager.json'}.")


def cache_file(year: int, month: int) -> Path:
    return data_dir() / "shifts" / f"{year:04d}-{month:02d}.json"


def cached(year: int, month: int) -> dict | None:
    try:
        return json.loads(cache_file(year, month).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def fetch_month(year: int, month: int) -> dict:
    """nile-manager's answer for the month; kept in the data folder. Raises
    NotConnected, or OSError when the site can't be reached."""
    auth = login()
    query = urllib.parse.urlencode({"year": year, "month": month})
    request = urllib.request.Request(f"{auth['url'].rstrip('/')}/api/reports/month-shifts?{query}")
    token = base64.b64encode(f"{auth['username']}:{auth['password']}".encode()).decode()
    request.add_header("Authorization", f"Basic {token}")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise NotConnected("nile-manager didn't accept the login.") from e
        if e.code == 404:
            raise NotConnected("nile-manager doesn't have the shifts page yet (it needs version 0.6.0).") from e
        raise
    if data.get("problem"):
        raise NotConnected(data["problem"])
    path = cache_file(year, month)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data
