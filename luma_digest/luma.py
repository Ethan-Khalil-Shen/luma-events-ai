"""Luma public JSON API (no key): discover listings, event detail, description text."""

from __future__ import annotations

import re
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

from .http import Http
from .util import short_hash

LISTING_URL = "https://api.luma.com/discover/get-paginated-events"
DETAIL_URL = "https://api.luma.com/url"


class NotAnEvent(Exception):
    pass


def fetch_listing(http: Http, slug: str, lat: Optional[float] = None, lon: Optional[float] = None,
                  page_size: int = 50, max_pages: int = 40, delay: float = 1.0) -> Tuple[List[dict], dict]:
    """All entries of one discover listing, following has_more / next_cursor.

    info["truncated"]: stopped at max_pages with more to come; info["no_cursor"]: the last page said
    has_more but gave no next_cursor, so there was no way to ask for the next page."""
    params: Dict[str, Any] = {"slug": slug, "pagination_limit": page_size}
    if lat is not None and lon is not None:
        params["latitude"] = lat
        params["longitude"] = lon
    entries: List[dict] = []
    cursor = None
    pages = 0
    stop = None
    while True:
        p = dict(params)
        if cursor:
            p["pagination_cursor"] = cursor
        data = http.get_json(LISTING_URL + "?" + urllib.parse.urlencode(p), min_interval=delay)
        entries.extend(data.get("entries") or [])
        pages += 1
        cursor = data.get("next_cursor")
        if not data.get("has_more"):
            break
        if not cursor:
            stop = "no_cursor"
            break
        if pages >= max_pages:
            stop = "max_pages"
            break
    return entries, {"pages": pages, "truncated": stop == "max_pages", "no_cursor": stop == "no_cursor"}


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}  # 0 and False are values


# Registration status takes the cautious side: if either copy says the event is full, has a waitlist
# or is not open, the merged entry says so (the copy that says "open" may simply be the older one).
_TRUE_WINS = {"waitlist_active", "is_sold_out"}


def _merge_availability(first: Any, second: Any) -> Any:
    """registration_availability from two copies, no matter which was fetched later: anything beats
    "open", and "waitlist" beats "sold-out" (a list saying there is a waitlist means one can still join)."""
    if isinstance(first, str) and isinstance(second, str) and first and second:
        if first == "open" or second == "open":
            return second if first == "open" else first
        if {first, second} == {"sold-out", "waitlist"}:
            return "waitlist"
    return merge_entries(first, second)


def merge_entries(first: Any, second: Any) -> Any:
    """One listing entry from two copies of the same event (the city list's, then the AI list's).

    A field only one copy fills is kept; objects are merged field by field; when both fill a field
    differently, the longer text or list wins, and other values (numbers, true/false) come from the
    second copy, fetched later. Except registration status: waitlist_active / is_sold_out are true
    if either copy says true; for registration_availability anything beats "open", and "waitlist"
    beats "sold-out". Neither input is changed."""
    if _empty(second):
        return first if not _empty(first) else second
    if _empty(first):
        return second
    if isinstance(first, dict) and isinstance(second, dict):
        out = dict(first)
        for key, value in second.items():
            if key not in first:
                out[key] = value
            elif key in _TRUE_WINS and (first[key] is True or value is True):
                out[key] = True
            elif key == "registration_availability":
                out[key] = _merge_availability(first[key], value)
            else:
                out[key] = merge_entries(first[key], value)
        return out
    if isinstance(first, (str, list)) and type(first) is type(second):
        return first if len(first) > len(second) else second
    return second


def fetch_detail(http: Http, url_slug: str, delay: float = 2.0) -> dict:
    data = http.get_json(DETAIL_URL + "?" + urllib.parse.urlencode({"url": url_slug}), min_interval=delay)
    if not isinstance(data, dict) or data.get("kind") != "event" or not isinstance(data.get("data"), dict):
        raise NotAnEvent(url_slug)
    return data["data"]


def listing_signature(entry: dict) -> str:
    """Changes when something that matters for the detail page changes."""
    ev = entry.get("event") or {}
    return short_hash({
        "name": ev.get("name"),
        "start": ev.get("start_at"),
        "end": ev.get("end_at"),
        "ticket_info": entry.get("ticket_info"),
        "availability": entry.get("registration_availability"),
        "waitlist": entry.get("waitlist_active"),
        "visibility": ev.get("geo_address_visibility"),
    })


_LIST_TYPES = {"bulletList", "bullet_list", "orderedList", "ordered_list"}
_ITEM_TYPES = {"listItem", "list_item"}


def description_text(doc: Any) -> str:
    """Plain text from Luma's ProseMirror `description_mirror` (paragraphs on their own lines)."""
    lines: List[str] = []

    def inline(node: Any) -> str:
        if not isinstance(node, dict):
            return ""
        t = node.get("type")
        if t == "text":
            return node.get("text") or ""
        if t in ("hardBreak", "hard_break"):
            return "\n"
        return "".join(inline(c) for c in node.get("content") or [])

    def add(text: str, prefix: str = "") -> None:
        for part in text.split("\n"):
            part = part.strip()
            if part:
                lines.append(prefix + part)

    def block(node: Any, prefix: str = "") -> None:
        if not isinstance(node, dict):
            return
        t = node.get("type")
        if t in ("paragraph", "heading"):
            add(inline(node), prefix)
        elif t in _LIST_TYPES:
            ordered = t.lower().startswith("ordered")
            for i, li in enumerate(node.get("content") or [], 1):
                item(li, ("%d. " % i) if ordered else "• ", prefix)
        elif t in _ITEM_TYPES:
            item(node, "• ", prefix)
        elif t == "blockquote":
            for c in node.get("content") or []:
                block(c, prefix + "> ")
        elif t in ("codeBlock", "code_block"):
            add(inline(node), prefix)
        elif t in ("horizontalRule", "horizontal_rule"):
            lines.append(prefix + "---")
        elif t == "image":
            return
        else:
            for c in node.get("content") or []:
                block(c, prefix)

    def item(li: Any, mark: str, prefix: str) -> None:
        first = True
        for c in (li or {}).get("content") or []:
            if isinstance(c, dict) and c.get("type") in ("paragraph", "heading"):
                text = re.sub(r"\s*\n\s*", " ", inline(c)).strip()
                if text:
                    lines.append(prefix + (mark if first else "  ") + text)
                    first = False
            else:
                block(c, prefix + "  ")

    if isinstance(doc, dict):
        for n in doc.get("content") or []:
            block(n)
    return "\n".join(lines)


def description_links(doc: Any, limit: int = 30) -> List[str]:
    out: List[str] = []

    def walk(node: Any) -> None:
        if len(out) >= limit or not isinstance(node, dict):
            return
        for m in node.get("marks") or []:
            href = ((m or {}).get("attrs") or {}).get("href")
            if m.get("type") == "link" and href and href not in out:
                out.append(href)
        for c in node.get("content") or []:
            walk(c)

    walk(doc)
    return out
