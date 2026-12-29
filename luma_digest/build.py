"""Turn one Luma listing entry (+ cached detail) into a deterministic event record."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from . import audience, extract, prize, registration, relevance
from .config import area_name, city_rule, is_london
from .luma import description_text
from .enrichment import description_hash
from .util import WEEKDAYS_ZH, iso, parse_iso


def time_window(cfg: Dict[str, Any], now: dt.datetime) -> Dict[str, Any]:
    """The time window in whole calendar days of sources.timezone: today from 00:00 up to the end of
    day `days_ahead` (14 → today and the next 14 days, the last one up to 23:59:59).

    It depends only on the date, so a run at 09:00 and one at 21:00 cover the same days. Every fetch
    records it in listing.json; an offline rerun uses that record, not the time of the rerun."""
    days = int(cfg["sources"]["days_ahead"])
    tzname = cfg["sources"]["timezone"]
    first = now.astimezone(ZoneInfo(tzname)).date()
    return {"from": first.isoformat(), "to": (first + dt.timedelta(days=days)).isoformat(), "days": days,
            "timezone": tzname}


def window_bounds(win: Dict[str, Any]) -> Tuple[dt.datetime, dt.datetime]:
    """[start, end) of a time_window(): 00:00 of the first day to 00:00 after the last day, local time."""
    tz = ZoneInfo(win["timezone"])
    first = dt.date.fromisoformat(win["from"])
    after = dt.date.fromisoformat(win["to"]) + dt.timedelta(days=1)
    return (dt.datetime(first.year, first.month, first.day, tzinfo=tz),
            dt.datetime(after.year, after.month, after.day, tzinfo=tz))


def window_ok(entry: dict, cfg: Dict[str, Any], now: dt.datetime,
              win: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    """In the window (time_window(cfg, now) unless given) and not over yet at `now`."""
    ev = entry.get("event") or {}
    start = parse_iso(ev.get("start_at"))
    if start is None:
        return False, "没有开始时间"
    end = parse_iso(ev.get("end_at")) or start
    first, after = window_bounds(win or time_window(cfg, now))
    if start >= after:
        return False, "超出时间窗"
    cutoff = max(now, first)
    if cfg["sources"]["include_ongoing"]:
        if end < cutoff:
            return False, "已结束"
    elif start < cutoff:
        return False, "已开始"
    return True, ""


# Luma keeps the room in the venue's free-text note (geo_address_info.description), not in the address:
# 「LG04, 26 Bedford Way」「ELG01」「eOffice, 3rd Floor, 60 Strand. 2 minutes from Embankment …」. Hosts also
# use that note for directions, links or a copy of the venue name, which stay out of the venue line.
_ROOM_WORD = re.compile(r"\b(?:rooms?|rm|floor|level|suite|unit|lab|hall|building|block|wing|theatre|theater|"
                        r"auditorium|lecture|seminar|classroom|basement|mezzanine|office|campus|tower)\b", re.I)
_ROOM_CODE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{1,4}[-.]?\d{1,4}[A-Za-z]?(?![A-Za-z0-9])")  # LG04, ELG01, D264, G.01
_SENTENCE_END = re.compile(r"(?<=[.!?])(?<!\bSt\.)(?<!\bRd\.)(?<!\bNo\.)(?<!\bDr\.)\s+")
ROOM_NOTE_MAX = 60


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def room_note(note: str) -> str:
    """The room/floor part of the venue note: its first sentence, if that names a room, floor or building.
    「IT lab D264, Greenwich campus. Bring your laptop.」→「IT lab D264, Greenwich campus」;
    directions (「Check in with security at reception.」), questions, links and long text → ""."""
    line = (note or "").strip().split("\n")[0].strip()
    first = _SENTENCE_END.split(line)[0].strip()
    low = first.lower()
    if not first or first.endswith((":", "?")) or "http" in low or "www." in low:
        return ""
    first = first.rstrip(" .!,;")
    if len(first) > ROOM_NOTE_MAX or not (_ROOM_WORD.search(first) or _ROOM_CODE.search(first)):
        return ""
    return first


def with_room(room: str, address: str) -> str:
    """Put the room in front of the address, writing a shared part once:
    「LG04, 26 Bedford Way」+「26 Bedford Way, London WC1H 0AP, UK」→「LG04, 26 Bedford Way, London WC1H 0AP, UK」.
    A room the address already names is not added again."""
    if not room or not address:
        return address
    r = _norm(room)
    if re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(r), _norm(address)):
        return address
    parts = [p.strip() for p in address.split(",")]
    for k in range(len(parts), 0, -1):
        head = _norm(", ".join(parts[:k]))
        cut = len(r) - len(head)
        if head and r.endswith(head) and (cut == 0 or not r[cut - 1].isalnum()):
            return ", ".join([room] + parts[k:])
    return "%s, %s" % (room, address)


def location(ev: dict, cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Area check plus the point to route to (exact for public venues, approximate otherwise).

    "unplaced": left out only because there are neither coordinates nor city names to go by (city_rule)."""
    src = cfg["sources"]
    geo = ev.get("geo_address_info") or {}
    online = ev.get("location_type") == "online"
    pc = geo.get("place_coordinate") or {}
    coord = ev.get("coordinate") or {}
    lat = pc.get("latitude", coord.get("latitude"))
    lon = pc.get("longitude", coord.get("longitude"))
    try:
        lat_f: Optional[float] = float(lat)
        lon_f: Optional[float] = float(lon)
    except (TypeError, ValueError):
        lat_f = lon_f = None
    box = src["area_bbox"]
    unplaced = False
    if lat_f is not None and lon_f is not None:
        in_area = box["south"] < lat_f < box["north"] and box["west"] < lon_f < box["east"]
    else:
        rule = city_rule(cfg)
        unplaced = rule is None and not online
        names, country = rule or ([], None)
        city = (geo.get("city") or "").strip().lower()
        in_area = country in (None, geo.get("country_code")) and city in names
    if online:
        in_area = bool(src.get("include_online"))
    private = geo.get("mode") != "shown" or ev.get("geo_address_visibility") == "guests-only"
    area_zh = area_name(cfg)
    area_bits = [geo.get("sublocality"), area_zh if (geo.get("city") or "").lower() == "london" and is_london(cfg)
                 else geo.get("city")]
    area = "，".join(b for b in area_bits if b) or area_zh or "未注明"
    if online:
        venue = "线上活动"
    elif private:
        venue = "%s（私密场地，报名后公布）" % area
    else:
        address = (geo.get("address") or "").strip()
        full = (geo.get("full_address") or "").strip()
        if full and address and not full.startswith(address):
            venue = "%s，%s" % (address, full)
        else:
            venue = full or address
        venue = with_room(room_note(geo.get("description") or ""), venue) if venue else area
    return {"in_area": in_area, "unplaced": unplaced, "lat": lat_f, "lon": lon_f, "approx": private, "venue": venue,
            "venue_private": private and not online, "area": area, "online": online}


def build_event(cfg: Dict[str, Any], entry: dict, sources: List[str], cached: Optional[dict],
                tz: dt.tzinfo) -> Dict[str, Any]:
    detail = (cached or {}).get("data")
    ev = dict((detail or {}).get("event") or {})
    ev.update(entry.get("event") or {})
    start = parse_iso(ev["start_at"]).astimezone(tz)
    end = (parse_iso(ev.get("end_at")) or parse_iso(ev["start_at"])).astimezone(tz)
    title = (ev.get("name") or "").strip()
    desc = description_text((detail or {}).get("description_mirror")) if detail else ""
    hosts = [h.get("name") for h in (entry.get("hosts") or (detail or {}).get("hosts") or []) if h.get("name")]
    calendar = ((entry.get("calendar") or (detail or {}).get("calendar") or {}).get("name") or "").strip()
    categories = [c.get("slug") for c in (detail or {}).get("categories") or [] if c.get("slug")]
    in_cat = "topic" in sources or cfg["sources"]["topic_slug"] in categories
    loc = location(ev, cfg)

    rel = relevance.assess(cfg, title, hosts, calendar, desc, in_cat, have_description=bool(detail))
    reg = registration.classify(detail, entry, pounds=is_london(cfg))
    questions = registration.questions(detail)
    restrictions = audience.detect(title, desc, cfg["audience"])
    competition = extract.is_competition(title, desc)
    # Ends on a later calendar day than it starts, overnight included (19:00 → 00:00 next day), as
    # Kimi's review asked (item 4). The page writes 「次日」 for the next day and the date for later days.
    multi_day = end.date() > start.date()
    rec: Dict[str, Any] = {
        "api_id": ev.get("api_id") or entry.get("api_id"),
        "slug": ev.get("url"),
        "url": "https://luma.com/%s" % ev.get("url"),
        "title_en": title,
        "start_iso": iso(start),
        "end_iso": iso(end),
        "date": start.strftime("%Y-%m-%d"),
        "weekday": WEEKDAYS_ZH[start.weekday()],
        "start": start.strftime("%H:%M"),
        "end": end.strftime("%H:%M"),
        "end_date": end.strftime("%Y-%m-%d"),
        "ends_next_day": end.date() > start.date(),
        "multi_day": multi_day,
        "hosts": hosts,
        "calendar": calendar,
        "sources": sorted(sources),
        "categories": categories,
        "location_type": ev.get("location_type"),
        "venue": loc["venue"],
        "venue_private": loc["venue_private"],
        "area": loc["area"],
        "lat": loc["lat"],
        "lon": loc["lon"],
        "coords_approx": loc["approx"],
        "in_area": loc["in_area"],
        "from_ai_category": in_cat,
        "matched_keywords": bool(rel["title_hits"] or rel["meta_hits"]),
        "ai_relevance": rel["tier"],
        "ai_relevance_score": rel["score"],
        "ai_evidence": rel["evidence"],
        "ai_provisional": rel["provisional"],
        "phone": registration.phone_text(detail),
        "registration_questions": questions,
        "required_questions": [q["en"] for q in questions if q["required"]],
        "restrictions": restrictions,
        "competition_rule": competition,
        "competition_hints": extract.competition_hints(desc) if competition else None,
        "_money": extract.money_amounts(desc) if competition else [],
        "prize_rule": prize.analyze(title, desc),
        "format_rule": extract.formats(title, desc, online=loc["online"] or reg["livestream_only"]),
        "food_rule": extract.food(desc),
        "agenda_rule": extract.agenda(desc),
        "description_excerpt": extract.excerpt(desc),
        "description_hash": description_hash(desc) if detail else None,
        "_description": desc,
        "detail_fetched_at": (cached or {}).get("fetched_at"),
        "detail_missing": not detail,
    }
    rec.update(reg)
    lang = audience.language(desc)
    rec["_non_english"] = lang == "other"
    if lang == "other":
        rec["restrictions"] = rec["restrictions"] + [{"kind": "language", "label": "描述主要不是英文或中文",
                                                      "evidence": extract.excerpt(desc, 80), "applies": False}]
    elif lang == "zh":
        rec["restrictions"] = rec["restrictions"] + [{"kind": "language", "label": "中文活动",
                                                      "evidence": extract.excerpt(desc, 80), "applies": False}]
    return rec
