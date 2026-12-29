"""Exclusions, the nightly picks (no time overlap), same-slot alternatives and 'also worth a look'."""

from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, Optional, Tuple

from .config import travel_enabled
from .util import WEEKDAY_KEYS, parse_iso

# code -> (label, hard). Hard reasons keep an event out of picks AND 'also worth a look'.
HARD = True
SOFT = False


def exclusions(ev: Dict[str, Any], cfg: Dict[str, Any], now: dt.datetime, feedback: Dict[str, Any]) -> List[Dict]:
    ex = cfg["exclude_from_picks"]
    out: List[Dict] = []

    def add(code: str, label: str, hard: bool) -> None:
        out.append({"code": code, "label": label, "hard": hard})

    st = ev["state"]
    if st == "收费" and ex.get("paid"):
        add("paid", "收费", HARD)
    if st == "需解锁码" and ex.get("unlock_code"):
        add("unlock_code", "需解锁码", HARD)
    if st == "已满" and ex.get("sold_out_no_waitlist"):
        add("full", "已满且无候补", HARD)
    if st == "已满可候补" and ex.get("waitlist"):
        add("waitlist", "已满，只能候补", SOFT)
    for f in ev.get("restrictions") or []:
        if not f.get("applies"):
            continue
        kind = f["kind"]
        if kind == "women" and ex.get("women_only"):
            add("women_only", f["label"], HARD)
        elif kind == "school" and ex.get("other_school_only"):
            add("other_school_only", f["label"], HARD)
        elif kind == "students" and ex.get("students_only_if_not_student"):
            add("students_only", f["label"], HARD)
        elif kind == "members" and ex.get("members_only"):
            add("members_only", f["label"], HARD)
        elif kind == "executive" and ex.get("executive_only"):
            add("executive_only", f["label"], HARD)
        elif kind == "invite" and ex.get("invite_only"):
            add("invite_only", f["label"], SOFT)
    travel = travel_enabled(cfg)  # another region than London has no journeys to hold against an event
    limit = cfg["travel"]["max_minutes"]
    mins = ev.get("tfl_minutes") if travel else None
    if isinstance(mins, int) and mins > limit and ex.get("over_travel_limit"):
        add("over_travel_limit", "路程约 %d 分钟%s，超过 %d 分钟上限" % (
            mins, "（AI 估计）" if ev.get("transit_estimated") else "", limit), HARD)
    if ev.get("livestream_only") and ex.get("livestream_only"):
        add("livestream_only", "现场名额没了，只剩线上直播票", HARD)
    if ev.get("ai_relevance") == "low" and ex.get("low_ai_relevance"):
        add("low_ai_relevance", "AI 相关度低", HARD)
    start = parse_iso(ev["start_iso"])
    if ex.get("too_late") and start is not None:
        need = (mins if isinstance(mins, int) else 30) + cfg["travel"]["too_late_buffer_minutes"]
        if start <= now:
            add("too_late", "活动已经开始", HARD)
        elif travel and start - now < dt.timedelta(minutes=need):
            add("too_late", "距开始不到 %d 分钟，来不及赶到" % need, HARD)
    if ex.get("disliked") and ev["slug"] in (feedback.get("no") or {}):
        add("disliked", "你标过「不感兴趣」", HARD)
    if ex.get("outside_available_times") and not in_available_times(ev, cfg["picks"].get("available_times") or []):
        add("outside_available_times", "不在你设定的可参加时段", HARD)
    return out


def in_available_times(ev: Dict[str, Any], windows: List[Dict]) -> bool:
    if not windows:
        return True
    start = parse_iso(ev["start_iso"])
    if start is None:
        return True
    day = WEEKDAY_KEYS[start.weekday()]
    hm = start.strftime("%H:%M")
    for w in windows:
        days = [d.lower()[:3] for d in (w.get("days") or WEEKDAY_KEYS)]
        if day in days and w["from"].zfill(5) <= hm <= w["to"].zfill(5):
            return True
    return False


def _interval(ev: Dict[str, Any]) -> Tuple[dt.datetime, dt.datetime]:
    s = parse_iso(ev["start_iso"])
    e = parse_iso(ev["end_iso"]) or s
    if e <= s:
        e = s + dt.timedelta(hours=1)
    return s, e


def overlaps(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    s1, e1 = _interval(a)
    s2, e2 = _interval(b)
    return s1 < e2 and s2 < e1


def rank_key(ev: Dict[str, Any]) -> Tuple:
    return (-ev["recommendation_stars"], -ev["rule_score"], ev["start_iso"], ev["title_en"])


def pick_ok(ev: Dict[str, Any]) -> bool:
    """Picks take only events with no exclusion at all. Soft ones (invite only; full with a waitlist, out of
    the picks since 2026-12-06 by configuration choice) may still be alternatives or 'also worth a look'."""
    return not ev["exclusions"]


def choose(events: List[Dict[str, Any]], cfg: Dict[str, Any], committed: List[Dict[str, Any]]) -> Dict[str, Any]:
    pc = cfg["picks"]
    allow = cfg["allow_in_also_worth"]

    def hard(ev: Dict) -> bool:
        return any(x["hard"] for x in ev["exclusions"])

    def also_ok(ev: Dict) -> bool:
        if hard(ev):
            return False
        for x in ev["exclusions"]:
            if x["code"] == "invite_only" and not allow.get("invite_only"):
                return False
            if x["code"] == "waitlist" and not allow.get("waitlist"):
                return False
        return True

    committed_slugs = {c["slug"] for c in committed}
    pool = sorted([e for e in events if e["slug"] not in committed_slugs], key=rank_key)
    max_same = int(pc.get("max_same_goal") or pc["count"])
    picks: List[Dict] = []
    held: List[Dict] = []  # skipped only because their goal already has max_same picks
    for ev in pool:
        if len(picks) >= pc["count"]:
            break
        if not pick_ok(ev) or ev["recommendation_stars"] < 2:
            continue
        if any(overlaps(ev, p) for p in picks) or any(overlaps(ev, c) for c in committed):
            continue
        goal = ev.get("primary_goal")
        if goal and sum(1 for p in picks if p.get("primary_goal") == goal) >= max_same:
            held.append(ev)
            continue
        picks.append(ev)
    for ev in held:  # not enough variety available: fill the remaining places by rank
        if len(picks) >= pc["count"]:
            break
        if not any(overlaps(ev, p) for p in picks) and not any(overlaps(ev, c) for c in committed):
            picks.append(ev)
    picks.sort(key=rank_key)

    picked = {p["slug"] for p in picks}
    alts: Dict[str, List[Dict]] = {p["slug"]: [] for p in picks}
    used = set(picked)
    for p in picks:
        floor = max(pc["alternative_min_stars"], p["recommendation_stars"] - 1)
        for ev in pool:
            if len(alts[p["slug"]]) >= pc["alternatives_per_pick"]:
                break
            if ev["slug"] in used or not also_ok(ev) or ev["recommendation_stars"] < floor:
                continue
            if overlaps(ev, p):
                alts[p["slug"]].append(ev)
                used.add(ev["slug"])

    also: List[Dict] = []
    for ev in pool:
        if len(also) >= pc["also_worth"]:
            break
        if ev["slug"] in used or not also_ok(ev) or ev["recommendation_stars"] < pc["also_worth_min_stars"]:
            continue
        also.append(ev)
        used.add(ev["slug"])
    also.sort(key=lambda e: (e["start_iso"], e["title_en"]))
    return {"picks": picks, "alternatives": alts, "also_worth": also}


def alt_note(ev: Dict[str, Any], cash_label: Optional[str] = None) -> str:
    bits = ["★%d" % ev["recommendation_stars"], ev["state"]]
    if cash_label:
        bits.append(cash_label)
    soft = [x["label"] for x in ev["exclusions"] if not x["hard"]]
    if soft:
        bits.append("；".join(soft))
    if isinstance(ev.get("tfl_minutes"), int):
        bits.append("约 %d 分钟%s" % (ev["tfl_minutes"], "（AI 估计）" if ev.get("transit_estimated") else ""))
    return "｜".join(bits) + "｜与精选时间重叠"


def drawback_text(ev: Dict[str, Any]) -> Optional[str]:
    labels = [x["label"] for x in ev.get("exclusions") or []]
    return "；".join(labels) if labels else None
