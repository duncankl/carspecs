"""Small cached HTTP helper. Responses go to .cache/ so re-runs are fast and polite."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import requests

from ..registry import ROOT

CACHE = ROOT / ".cache"
HEADERS = {"User-Agent": "carspecs-importer/0.1 (personal research database)"}


def cached_path(name: str) -> Path:
    p = CACHE / name
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def fetch_file(url: str, dest: Path, max_age_days: float = 30, refresh: bool = False) -> Path:
    if dest.exists() and not refresh and time.time() - dest.stat().st_mtime < max_age_days * 86400:
        return dest
    r = requests.get(url, headers=HEADERS, timeout=120)
    r.raise_for_status()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(r.content)
    return dest


def get_json(url: str, max_age_days: float = 30, refresh: bool = False):
    key = hashlib.sha1(url.encode()).hexdigest()[:16]
    p = cached_path(f"json/{key}.json")
    if p.exists() and not refresh and time.time() - p.stat().st_mtime < max_age_days * 86400:
        return json.loads(p.read_text())
    for attempt in range(4):
        try:
            r = requests.get(url, headers=HEADERS, timeout=60)
            r.raise_for_status()
            data = r.json()
            p.write_text(json.dumps(data))
            time.sleep(0.2)
            return data
        except requests.RequestException:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)
