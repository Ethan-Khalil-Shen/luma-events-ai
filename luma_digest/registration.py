"""Registration state, price text and registration questions.

State, first match:
  sold out          -> 已满可候补 (waitlist active) / 已满
  unlock code       -> 需解锁码 only when the event offers an unlock code (`show_unlock_code_option`)
                       and no ticket can be taken without one. A ticket anyone can take is shown, not
                       switched off, free or pay-what-you-want from £0, and not reserved for a role
                       (volunteers, mentors, investors ...), while Luma says tickets are on offer
                       (`has_available_ticket_types`). Paid tickets do not count: an event where you
                       either have a code or pay (mowfgky0) is 需解锁码. An event with such a ticket
                       is classified by it below (sbjc2xzd: 免费需审核), as decided on 2026-12-04.
  free              -> 免费需审核 (approval required) / 免费直接报: a free ticket open to everyone,
                       including pay-what-you-want tickets with a £0 minimum ("Event is free. Pay
                       what you can.")
  paid              -> 收费 (no free ticket open to everyone; free tickets reserved for
                       members, volunteers, speakers, sponsors... do not count)
  otherwise free    -> 免费需审核 (approval required) / 免费直接报
The listing entry (fetched every run) overrides the cached detail for counts and sold-out
status, so the state stays fresh without re-fetching every detail page.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from .util import money_text

OPEN = "免费直接报"
APPROVAL = "免费需审核"
PAID = "收费"
UNLOCK = "需解锁码"
WAITLIST = "已满可候补"
FULL = "已满"
STATES = [OPEN, APPROVAL, PAID, UNLOCK, WAITLIST, FULL]

ROLE_TICKET = re.compile(r"member|volunteer|speaker|presenter|mentor|investor|sponsor|staff|crew|judge|"
                         r"partner|exhibitor|organi[sz]er|press|media|vip|panelist|host", re.IGNORECASE)
ONLINE_TICKET = re.compile(r"live ?stream|online|virtual|remote|zoom|webinar", re.IGNORECASE)


def _flexible_min0(t: dict) -> bool:
    """Pay what you want with a £0 minimum. Luma keeps this on each ticket and, for the event, in
    ticket_info["price"] ({"cents": 1500, "min_cents": 0, "is_flexible": true})."""
    return isinstance(t, dict) and bool(t.get("is_flexible")) and not (t.get("min_cents") or 0)


def _is_free(t: dict) -> bool:
    return t.get("type") == "free" or not (t.get("cents") or t.get("min_cents")) or _flexible_min0(t)


def classify(detail: Optional[dict], entry: Optional[dict], pounds: bool = True) -> Dict[str, Any]:
    """pounds: write the £0 minimum of a pay-what-you-want ticket as £0 (London); False: in its own currency."""
    detail = detail or {}
    entry = entry or {}
    ti: Dict[str, Any] = dict(detail.get("ticket_info") or {})
    ti.update(entry.get("ticket_info") or {})
    availability = entry.get("registration_availability") or detail.get("registration_availability")
    if "waitlist_active" in entry:
        waitlist_active = bool(entry.get("waitlist_active"))
    else:
        waitlist_active = bool(detail.get("waitlist_active"))
    if entry:
        sold_out = bool(ti.get("is_sold_out")) or availability in ("sold-out", "waitlist")
    else:
        sold_out = bool(detail.get("sold_out") or ti.get("is_sold_out")) or availability in ("sold-out", "waitlist")

    tickets = detail.get("ticket_types") or []
    visible = [t for t in tickets if not t.get("is_hidden")]
    enabled = [t for t in visible if not t.get("is_disabled")]
    approval = bool(ti.get("require_approval")) or any(t.get("require_approval") for t in enabled)
    free_open = [t for t in enabled if _is_free(t) and not ROLE_TICKET.search(t.get("name") or "")]
    paid = [t for t in enabled if not _is_free(t)]
    flexible_min0 = (_flexible_min0(ti.get("price")) or _flexible_min0(ti)
                     or any(_flexible_min0(t) for t in free_open))
    livestream_only = bool(enabled) and all(ONLINE_TICKET.search(t.get("name") or "") for t in enabled)
    on_offer = detail.get("has_available_ticket_types") is not False
    without_code = free_open if on_offer else []  # tickets anyone can take without an unlock code

    notes: List[str] = []
    if sold_out:
        state = WAITLIST if waitlist_active else FULL
    elif detail and detail.get("show_unlock_code_option") and not without_code:
        state = UNLOCK
        if not on_offer:
            notes.append("Luma 显示现在没有不用码就能选的票")
        else:
            if paid:
                notes.append("不用码只能买收费票")
            if any(_is_free(t) for t in enabled):  # none is open to everyone here
                notes.append("免费票只给特定身份")
    elif ti.get("is_free") is True or free_open or (not enabled and flexible_min0):
        state = APPROVAL if approval else OPEN
        if flexible_min0:
            own = next((t.get("currency") for t in [*free_open, ti.get("price"), ti] if _flexible_min0(t)), None)
            notes.append("可自选付款金额，最低 " + _zero("gbp" if pounds else own))
        if paid:
            if free_open and all(re.search(r"student", t.get("name") or "", re.I) for t in free_open):
                notes.append("免费票限学生，其他票收费")
            else:
                notes.append("另有收费票")
    elif paid or ti.get("is_free") is False:
        state = PAID
        if any(_is_free(t) for t in enabled):
            notes.append("免费票只给特定身份")
    else:
        state = APPROVAL if approval else OPEN

    price = price_text(enabled if detail else [], ti)
    if state == OPEN:
        detail_text = "免费，无需审核"
    elif state == APPROVAL:
        detail_text = "免费，需主办方审核"
    elif state == WAITLIST:
        detail_text = "已满，可加入候补" + ("；加入需审核" if approval else "")
    elif state == FULL:
        detail_text = "已满，无候补"
    elif state == PAID:
        detail_text = "收费｜" + price + ("；需审核" if approval else "")
    else:
        detail_text = "需解锁码｜" + price + ("；需审核" if approval else "")
    if notes:
        detail_text += "（" + "；".join(notes) + "）"
    if ti.get("is_near_capacity") and state in (OPEN, APPROVAL):
        detail_text += "；Luma 标记为接近满员"
    if livestream_only and state in (OPEN, APPROVAL, WAITLIST):
        detail_text += "；只剩线上直播票"

    caps = [t.get("max_capacity") for t in enabled if t.get("max_capacity")]
    guest_count = entry.get("guest_count", detail.get("guest_count"))
    return {
        "state": state,
        "state_detail": detail_text,
        "approval_required": approval,
        "price": price,
        "livestream_only": livestream_only,
        "flexible_min0": flexible_min0,
        "sold_out": sold_out,
        "waitlist_active": waitlist_active,
        "registration_availability": availability,
        "spots_remaining": ti.get("spots_remaining"),
        "near_capacity": bool(ti.get("is_near_capacity")),
        "guest_count": guest_count if isinstance(guest_count, int) else None,
        "capacity": caps or None,
    }


def _zero(currency: Optional[str]) -> str:
    return money_text(100, currency)[:-1] + "0"  # "£1" -> "£0"


def ticket_price(t: dict) -> str:
    """「£15」「免费」, or for pay what you want 「可自选金额（建议 £15，最低 £0）」."""
    cur = t.get("currency")
    if t.get("is_flexible"):
        bits = ["建议 " + money_text(t["cents"], cur)] if t.get("cents") else []
        bits.append("最低 " + (money_text(t["min_cents"], cur) if t.get("min_cents") else _zero(cur)))
        return "可自选金额（%s）" % "，".join(bits)
    return money_text(t.get("cents") or t.get("min_cents"), cur)


def price_text(tickets: List[dict], ticket_info: Dict[str, Any]) -> str:
    if tickets:
        return "；".join("%s %s" % ((t.get("name") or "票").strip(), ticket_price(t)) for t in tickets)
    p = ticket_info.get("price") or {}
    if ticket_info.get("is_free") is True:
        return "免费"
    if isinstance(p, dict) and p.get("is_flexible"):
        return ticket_price(p)
    if isinstance(p, dict) and p.get("cents"):
        return money_text(p.get("cents"), p.get("currency"))
    return "未注明"


def questions(detail: Optional[dict]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for q in (detail or {}).get("registration_questions") or []:
        label = (q.get("label") or "").strip()
        if not label:
            continue
        out.append({"en": label, "required": bool(q.get("required")), "options": q.get("options") or None,
                    "type": q.get("question_type")})
        if q.get("question_type") == "company" and q.get("collect_job_title"):
            out.append({"en": (q.get("job_title_label") or "What is your job title?").strip(),
                        "required": bool(q.get("required")), "options": None, "type": "job-title"})
    return out


def phone_text(detail: Optional[dict]) -> str:
    req = (detail or {}).get("phone_number_requirement")
    if req == "required":
        return "需填写手机号（必填）"
    if req == "optional":
        return "可填手机号（选填）"
    return ""


def capacity_text(reg: Dict[str, Any]) -> str:
    gc = reg.get("guest_count")
    parts = ["已报名 %d 人" % gc if gc else "已报名：未公开"]
    if reg.get("capacity"):
        parts.append("容量 " + "/".join(str(c) for c in reg["capacity"]))
    sr = reg.get("spots_remaining")
    if sr is None:
        parts.append("剩余名额：未公开")
    elif sr == 0:
        parts.append("剩余名额：0（已满）")
    elif sr >= 1000:
        parts.append("剩余名额：接口显示 %d（基本等于不设上限）" % sr)
    else:
        parts.append("剩余名额：%d" % sr)
    if reg.get("near_capacity"):
        parts.append("Luma 标记为接近满员")
    return "；".join(parts)
