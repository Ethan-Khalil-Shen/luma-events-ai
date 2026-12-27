"""Small shared helpers: time parsing, JSON files, hashing, text snippets."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
from typing import Any, Optional

WEEKDAYS_ZH = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
WEEKDAY_KEYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

_FRACTION = re.compile(r"^(.*T\d{2}:\d{2}:\d{2})\.(\d+)(.*)$")


def parse_iso(value: Optional[str]) -> Optional[dt.datetime]:
    """Parse Luma/TfL ISO timestamps on Python 3.9 (handles 'Z' and any fraction length)."""
    if not value:
        return None
    s = str(value).strip().replace("Z", "+00:00")
    m = _FRACTION.match(s)
    if m:
        s = "%s.%s%s" % (m.group(1), (m.group(2) + "000000")[:6], m.group(3))
    d = dt.datetime.fromisoformat(s)
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d


def iso(d: dt.datetime) -> str:
    return d.isoformat(timespec="seconds")


def read_json(path: str, default: Any = None) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default


def write_json(path: str, obj: Any, indent: Optional[int] = None) -> None:
    """Write JSON through '<path>.tmp' and an atomic rename, so a crash never leaves half a file.

    The .tmp name is fixed, so a leftover from a crash is simply reused next time.
    """
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=indent)
        fh.write("\n")
    os.replace(tmp, path)


def write_text(path: str, text: str) -> None:
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def short_hash(obj: Any, length: int = 12) -> str:
    if not isinstance(obj, str):
        obj = json.dumps(obj, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(obj.encode("utf-8")).hexdigest()[:length]


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def snippet(text: str, start: int, end: int, radius: int = 60) -> str:
    a = max(0, start - radius)
    b = min(len(text), end + radius)
    s = normalize_space(text[a:b])
    return ("…" if a > 0 else "") + s + ("…" if b < len(text) else "")


def money_text(cents: Optional[int], currency: Optional[str]) -> str:
    if not cents:
        return "免费"
    cur = (currency or "gbp").upper()
    sym = {"GBP": "£", "USD": "$", "EUR": "€"}.get(cur, cur + " ")
    if cents % 100 == 0:
        return "%s%d" % (sym, cents // 100)
    return "%s%.2f" % (sym, cents / 100.0)


def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def word_regex(pattern: str, ignore_case: bool = True) -> "re.Pattern[str]":
    """Compile a user-written pattern so it only matches whole words."""
    flags = re.IGNORECASE if ignore_case else 0
    return re.compile(r"(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])" % pattern, flags)
