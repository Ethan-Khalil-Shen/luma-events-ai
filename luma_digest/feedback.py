"""Feedback from the page's 「复制我的反馈」 text: 想去 / 不感兴趣, stored by event slug."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any, Dict, List

from .util import read_json, write_json

URL_RX = re.compile(r"(?:https?://)?(?:www\.)?(?:luma\.com|lu\.ma)/([A-Za-z0-9_-]+)")
WANT_HEAD = re.compile(r"^\s*想去")
NO_HEAD = re.compile(r"^\s*不感兴趣")


def parse(text: str) -> Dict[str, List[str]]:
    want: List[str] = []
    no: List[str] = []
    current = None
    for line in (text or "").splitlines():
        if WANT_HEAD.match(line):
            current = want
        elif NO_HEAD.match(line):
            current = no
        for m in URL_RX.finditer(line):
            slug = m.group(1)
            if current is not None and slug not in current:
                current.append(slug)
    return {"want": want, "no": no}


def load(path: str) -> Dict[str, Any]:
    data = read_json(path, None) or {}
    data.setdefault("want", {})
    data.setdefault("no", {})
    return data


def apply(path: str, parsed: Dict[str, List[str]], known: Dict[str, Dict[str, Any]], today: dt.date) -> Dict[str, int]:
    """Record marks; an event marked again moves to the newer section."""
    data = load(path)
    counts = {"want": 0, "no": 0, "unknown": 0}
    for section, other in (("want", "no"), ("no", "want")):
        for slug in parsed.get(section) or []:
            info = known.get(slug) or {}
            if not info:
                counts["unknown"] += 1
            data[other].pop(slug, None)
            data[section][slug] = {
                "api_id": info.get("api_id"),
                "title": info.get("title_zh") or info.get("title_en"),
                "title_en": info.get("title_en"),
                "calendar": info.get("calendar"),
                "hosts": info.get("hosts") or [],
                "start_iso": info.get("start_iso"),
                "end_iso": info.get("end_iso"),
                "marked_at": today.isoformat(),
            }
            counts[section] += 1
    write_json(path, data, indent=1)
    return counts


def unmark(path: str, slug: str) -> bool:
    data = load(path)
    found = bool(data["want"].pop(slug, None)) | bool(data["no"].pop(slug, None))
    if found:
        write_json(path, data, indent=1)
    return found
