"""Compose the standard JSON, the needs-enrichment list and the card-template page data."""

from __future__ import annotations

import datetime as dt
import html
import json
import re
from typing import Any, Dict, List, Optional

from . import SCHEMA, __version__, prize
from .config import DEFAULTS
from .enrichment import (FIELD_GUIDE, FIELD_GUIDE_NO_TRAVEL, INSTRUCTIONS_ZH, FACT_FIELDS, JUDGEMENT_FIELDS,
                         questions_zh)
from .picks import alt_note, drawback_text, pick_ok
from .registration import capacity_text

N = "未注明"
RULE_NOTE = "规则初评：按 config.jsonc 里的偏好关键词和报名/路程条件自动打分，仅供参考，不代表主办方"
RULE_NOTE_NO_TRAVEL = "规则初评：按 config.jsonc 里的偏好关键词和报名条件自动打分，仅供参考，不代表主办方"
AI_NOTE = "AI（%s）按当前偏好所作的判断，不代表主办方，也不保证能通过审核"


def cash_label(pub: Dict[str, Any]) -> Optional[str]:
    """「现金奖 最高 $1,000」 when the event has a cash prize, else None."""
    p = pub.get("prize") or {}
    return p.get("label") if p.get("kind") == "cash" else None


def public_event(ev: Dict[str, Any], enrich: Dict[str, Any], fresh_judgement: bool, travel: bool = True
                 ) -> Dict[str, Any]:
    """travel: whether this region has journeys (config.travel_enabled); without, their fields are empty."""
    facts = enrich.get("facts") or {}
    judgement = (enrich.get("judgement") or {}) if fresh_judgement else {}
    jsource = (enrich.get("judgement_meta") or {}).get("source") or "AI"
    zh_q = questions_zh(facts, ev["registration_questions"])
    sponsors = facts.get("sponsors_partners") or N
    audience_zh = facts.get("audience_zh") or N
    competition = facts["competition"] if "competition" in facts else ev["competition_rule"]
    stars = judgement.get("recommendation_stars") or ev["rule_stars"]
    reason = judgement.get("recommendation_reason") or ev["rule_reason"]
    out = {
        "i": ev.get("i"),
        "api_id": ev["api_id"],
        "slug": ev["slug"],
        "url": ev["url"],
        "title_en": ev["title_en"],
        "title_zh": facts.get("title_zh"),
        "date": ev["date"],
        "weekday": ev["weekday"],
        "start": ev["start"],
        "end": ev["end"],
        "end_date": ev["end_date"],
        "ends_next_day": ev["ends_next_day"],
        "multi_day": ev["multi_day"],
        "start_iso": ev["start_iso"],
        "end_iso": ev["end_iso"],
        "guests": facts.get("guests") or N,
        "format": facts.get("format") or ev["format_rule"],
        "food": facts.get("food") or ev["food_rule"],
        "venue": ev["venue"],
        "venue_private": ev["venue_private"],
        "area": ev["area"],
        "lat": ev["lat"],
        "lon": ev["lon"],
        "transit": ev["transit"],
        "tfl_minutes": ev.get("tfl_minutes"),
        "tfl_lines": ev.get("tfl_lines") or [],
        "transit_estimated": bool(ev.get("transit_estimated")),  # AI estimate (ai_fill), not TfL
        "transit_approx": ev["coords_approx"],
        "state": ev["state"],
        "state_detail": ev["state_detail"],
        "approval_required": ev["approval_required"],
        "price": ev["price"],
        "phone": ev["phone"],
        "required_questions": ev["required_questions"],
        "registration_questions_full": [
            {"zh": zh_q[i], "en": q["en"], "required": q["required"],
             "options": " / ".join(str(o) for o in q["options"]) if q.get("options") else None, "type": q["type"],
             "options_list": [str(o) for o in q["options"]] if q.get("options") else []}
            for i, q in enumerate(ev["registration_questions"])],
        "hosts": ev["hosts"],
        "calendar": ev["calendar"],
        "hosts_and_sponsors": "Luma 主办/联合主办：%s；日历：%s；赞助与合作方：%s" % (
            "、".join(ev["hosts"]) or N, ev["calendar"] or N, sponsors),
        "sponsors_partners": sponsors,
        "guest_count": ev.get("guest_count"),
        "guest_count_public": bool(ev.get("guest_count")),
        "capacity": ev.get("capacity"),
        "spots_remaining": ev.get("spots_remaining"),
        "near_capacity": ev.get("near_capacity"),
        "audience_zh": audience_zh,
        "audience_and_capacity": "%s。适合人群：%s" % (capacity_text(ev), audience_zh),
        "competition": bool(competition),
        "competition_detail": facts.get("competition_detail") if competition else None,
        # cash vs other prizes, from the English description and the AI's 「奖金」 field
        "prize": prize.combine(ev.get("prize_rule"), facts.get("competition_detail") if competition else None,
                               bool(competition)),
        "competition_hints_en": ev.get("competition_hints") if competition and not facts.get(
            "competition_detail") else None,
        "detailed_intro_zh": facts.get("detailed_intro_zh"),
        "description_excerpt_en": ev["description_excerpt"],
        "agenda": facts.get("agenda") or ev.get("agenda_rule") or N,
        "speaker_backgrounds": facts.get("speaker_backgrounds") or [],
        "from_ai_category": ev["from_ai_category"],
        "matched_keywords": ev["matched_keywords"],
        "ai_relevance": ev["ai_relevance"],
        "ai_relevance_score": ev["ai_relevance_score"],
        "ai_evidence": ev["ai_evidence"],
        "restrictions": ev["restrictions"],
        "exclusions": ev["exclusions"],
        "eligible_for_picks": pick_ok(ev),
        "goal_tags": ev["goal_tags"],
        "goal_scores": ev["goal_scores"],
        "rule_stars": ev["rule_stars"],
        "rule_score": ev["rule_score"],
        "rule_reason": ev["rule_reason"],
        "recommendation_stars": int(stars),
        "recommendation_reason": reason,
        "recommendation_source": "ai" if judgement.get("recommendation_stars") else "rule",
        "recommendation_note": (AI_NOTE % jsource) if judgement.get("recommendation_stars") else (
            RULE_NOTE if travel else RULE_NOTE_NO_TRAVEL),
        "new": ev["new"],
        "liked": ev.get("liked", False),
        "needs_enrichment": ev["needs"],
        "needs_enrichment_why": ev["needs_why"],
        "facts_source": (enrich.get("facts_meta") or {}).get("source"),
        "detail_fetched_at": ev["detail_fetched_at"],
        "detail_missing": ev["detail_missing"],
    }
    return out


def low_event(ev: Dict[str, Any]) -> Dict[str, Any]:
    return {k: ev.get(k) for k in ("api_id", "slug", "url", "title_en", "date", "weekday", "start", "end",
                                   "state", "venue", "calendar", "ai_relevance_score", "ai_evidence", "new")}


def needs_item(ev: Dict[str, Any], pub: Dict[str, Any]) -> Dict[str, Any]:
    fill: Dict[str, Any] = {}
    if "facts" in ev["needs"]:
        for f in FACT_FIELDS:
            fill[f] = None
    if "judgement" in ev["needs"]:
        for f in JUDGEMENT_FIELDS:
            fill[f] = None
    desc = ev.get("_description") or ""
    return {
        "api_id": ev["api_id"],
        "slug": ev["slug"],
        "url": ev["url"],
        "need": ev["needs"],
        "why": ev["needs_why"],
        "title_en": ev["title_en"],
        "when": "%s %s %s–%s" % (ev["date"], ev["weekday"], ev["start"], ev["end"]),
        "hosts": ev["hosts"],
        "calendar": ev["calendar"],
        "venue": ev["venue"],
        "transit": ev["transit"],
        "state_detail": ev["state_detail"],
        "audience_capacity": capacity_text(ev),
        "restrictions": [r["label"] for r in ev["restrictions"]],
        "registration_questions_en": [q["en"] + ("（必填）" if q["required"] else "（选填）") for q in
                                      ev["registration_questions"]],
        "rule_stars": ev["rule_stars"],
        "rule_reason": ev["rule_reason"],
        "competition_rule": ev["competition_rule"],
        "current_title_zh": pub.get("title_zh"),
        "description_en": desc if len(desc) <= 9000 else desc[:9000] + "…（已截断）",
        "fill": fill,
    }


def needs_document(items: List[Dict], preferences: str, generated_at: str, travel: bool = True) -> Dict[str, Any]:
    return {
        "schema": SCHEMA + "/needs-enrichment",
        "generated_at": generated_at,
        "instructions_zh": INSTRUCTIONS_ZH,
        "preferences": preferences,
        "field_guide": FIELD_GUIDE if travel else FIELD_GUIDE_NO_TRAVEL,
        "count": len(items),
        "items": items,
    }


# ---------- page data for templates/page-picks-tpl.tsx (short keys) ----------

def days_after_start(pub: Dict[str, Any]) -> int:
    """Calendar days from the start date to the end date: 0 same day, 1 ends the next day."""
    return (dt.date.fromisoformat(pub["end_date"]) - dt.date.fromisoformat(pub["date"])).days


def _range_end(pub: Dict[str, Any]) -> str:
    """The end of 「19:00–…」: the time; 「次日 00:00」 comes from "nx"; two or more days later, the date too."""
    if days_after_start(pub) >= 2:
        return "%d月%d日 %s" % (int(pub["end_date"][5:7]), int(pub["end_date"][8:10]), pub["end"])
    return pub["end"]


def page_event(pub: Dict[str, Any]) -> Dict[str, Any]:
    zh_title = pub["title_zh"] or pub["title_en"]
    intro = pub["detailed_intro_zh"] or ("（暂无中文介绍，英文原文摘录）" + (pub["description_excerpt_en"] or N))
    qa = [{"z": q["zh"] or q["en"], "e": q["en"] if len(q["en"]) <= 150 else q["en"][:150] + "…",
           "r": 1 if q["required"] else 0, "o": (q["options"] or "")[:160]}
          for q in pub["registration_questions_full"]]
    tags = list(pub["goal_tags"])
    if cash_label(pub):  # the card template shows tags as chips, so a cash prize shows there too
        tags.insert(0, cash_label(pub))
    if pub["recommendation_source"] == "rule":
        tags.append("规则初评")
    out: Dict[str, Any] = {
        "i": pub["i"], "n": pub["title_en"], "z": zh_title, "u": pub["slug"], "d": pub["date"],
        "w": pub["weekday"], "s": pub["start"], "e": _range_end(pub),
        "nx": 1 if days_after_start(pub) == 1 else 0,
        "g": pub["guests"], "f": pub["format"], "fd": pub["food"], "v": pub["venue"], "tr": pub["transit"],
        "st": pub["state"], "sd": pub["state_detail"], "ph": pub["phone"], "c": 1 if pub["competition"] else 0,
        "ji": intro, "ag": pub["agenda"], "sk": pub["speaker_backgrounds"] or ["未注明"],
        "sh": pub["hosts_and_sponsors"], "rc": pub["audience_and_capacity"], "qa": qa,
        "wy": pub["recommendation_reason"], "rs": pub["recommendation_stars"], "nw": 1 if pub["new"] else 0,
        "dr": drawback_text(pub) or "", "tg": tags,
        "tm": pub["tfl_minutes"] if isinstance(pub["tfl_minutes"], int) else -1,
    }
    if pub["competition"]:
        cd = pub["competition_detail"]
        if cd:
            for k in ("c", "t", "p", "m", "o"):
                out["c" + k] = cd.get(k) or N
        else:
            hints = pub.get("competition_hints_en") or {}
            for k in ("c", "t", "p", "m", "o"):
                lst = hints.get("c" + k) or []
                out["c" + k] = ("（英文原文）" + " / ".join(lst)) if lst else N
    return out


def page_data(pubs: List[Dict[str, Any]], choice: Dict[str, Any], by_slug: Dict[str, Dict]) -> Dict[str, Any]:
    events = [page_event(p) for p in pubs]
    picks = []
    for p in choice["picks"]:
        alts = []
        for a in choice["alternatives"].get(p["slug"], []):
            pa = by_slug[a["slug"]]
            alts.append({"u": pa["slug"], "z": pa["title_zh"] or pa["title_en"], "n": pa["title_en"],
                         "s": pa["start"], "e": _range_end(pa), "st": pa["state"],
                         "note": alt_note(a, cash_label(pa))})
        pp = by_slug[p["slug"]]
        picks.append({"u": pp["slug"], "why": pp["recommendation_reason"], "tags": pp["goal_tags"], "alts": alts})
    more = [e["slug"] for e in choice["also_worth"]]
    return {"EVENTS": events, "PICKS": picks, "MORE": more}


class TemplateError(Exception):
    pass


_TSX_TRANSIT = re.compile(r"[ \t]*<div>\s*<span style=\{k\}>交通</span>\s*\{ev\.tr\}\s*</div>\n?")


def fill_tsx(template: str, data: Dict[str, Any], today: str, title_label: str, total: int,
             preferences: str = "", region: str = DEFAULTS["region"]["display_name_zh"],
             timezone: str = DEFAULTS["sources"]["timezone"], travel: bool = True) -> str:
    """Fill templates/page-picks-tpl.tsx. Every replacement must match, or nothing is written.

    region, timezone and travel are those of the digest (config.recorded_region); the template is written for
    London, and without travel its 「交通」 item and the exclusion for long journeys are taken out."""

    def js(obj: Any) -> str:
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))

    def rep(text: str, old: str, new: str) -> str:
        if old not in text:
            raise TemplateError("模板里找不到：%s" % old[:60])
        return text.replace(old, new, 1)

    if timezone != DEFAULTS["sources"]["timezone"]:
        template = rep(template, "时间均为 " + DEFAULTS["sources"]["timezone"], "时间均为 " + timezone)
    if not travel:
        template, n = _TSX_TRANSIT.subn("", template)
        if n != 1:
            raise TemplateError("模板里找不到「交通」一项")
        template = rep(template, "收费、需解锁码或路程过远", "收费或需解锁码")
    if preferences:
        # Show the preferences this digest was built with (a JSON string is a safe JSX expression).
        template = re.sub(r"你的偏好：[^\n]*?(?=下面的精选和匹配度)", lambda _m: "{%s}" % js(preferences),
                          template, count=1)
    out = rep(template, "__EVENTS__", js(data["EVENTS"]))
    out = rep(out, "__PICKS__", js(data["PICKS"]))
    out = rep(out, "__MORE__", js(data["MORE"]))
    out, n = re.subn(r'const TODAY = "\d{4}-\d{2}-\d{2}";', 'const TODAY = "%s";' % today, out, count=1)
    if n != 1:
        raise TemplateError("模板里找不到 TODAY 常量")
    title = 'title="%s AI 活动 · 未来两周（%s）"' % (html.escape(region), title_label)
    out, n = re.subn(r'title="伦敦 AI 活动 · 未来两周（[^）"]*）"', lambda _m: title, out, count=1)
    if n != 1:
        raise TemplateError("模板里找不到页面标题")
    out, n = re.subn(r"从 \d+ 场里选出", "从 %d 场里选出" % total, out, count=1)
    if n != 1:
        raise TemplateError("模板里找不到场次数说明")
    out = out.replace("是 Kimi 的判断", "是助手的判断（标「规则初评」的是按规则自动打分）")
    return out
