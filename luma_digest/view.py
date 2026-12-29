"""Display pieces for the local page, built from the public events in digest.json.

The page shows each field the way it reads most easily:
  - a private venue as just 「私密」, the journey as just its time (no route);
  - guests as a table, one person and one position per row;
  - the agenda as rows of time + item, top to bottom;
  - any field with several parallel items as a list, one item per line.

This only shapes what the page shows. digest.json and the card-template data stay as they are.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

N = "未注明"
_PAIRS = {"（": "）", "(": ")", "【": "】", "[": "]", "“": "”", "‘": "’", "《": "》", "「": "」"}
_TRIM = " 　\t\r\n，,。；;、"


def _clean(s: str) -> str:
    return (s or "").strip(_TRIM)


def split_top(text: Optional[str], seps: str) -> List[str]:
    """Split at any character of `seps` that is not inside brackets or quotes; trims, drops empties."""
    text = text or ""
    out: List[str] = []
    buf: List[str] = []
    stack: List[str] = []
    for ch in text:
        if stack and ch == stack[-1]:
            stack.pop()
        elif ch in _PAIRS:
            stack.append(_PAIRS[ch])
        elif ch in seps and not stack:
            out.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    out.append("".join(buf))
    if stack:  # unbalanced brackets: a plain split is better than one long line
        out = re.split("[" + re.escape(seps) + "]", text)
    return [c for c in (_clean(x) for x in out) if c]


# ---------------------------------------------------------------- venue and journey

def venue_text(pub: Dict[str, Any]) -> str:
    if pub.get("venue_private"):
        return "私密"
    return pub.get("venue") or N


def transit_text(pub: Dict[str, Any]) -> str:
    if pub.get("transit") == "":  # a region without journeys (config.travel_enabled)
        return ""
    minutes = pub.get("tfl_minutes")
    if isinstance(minutes, int):
        return "约 %d 分钟%s" % (minutes, "（AI 估计）" if pub.get("transit_estimated") else "")
    if pub.get("venue") == "线上活动":
        return "线上活动，不用出门"
    return "未知"


# ---------------------------------------------------------------- guests

_NO_NAME = ("姓名未注明", "未写姓名", "姓名未写")
_FROM = re.compile(r"^(?P<label>评委|嘉宾|讲者|导师|主讲人?|分享嘉宾)们?来自\s*(?P<rest>.+)$")
_LABEL_COLON = re.compile(r"^(?P<label>[^：:（(、]{1,10})[：:]\s*(?P<rest>.+)$")
_LABEL_SPACE = re.compile(r"^(?P<label>主持人?|评委|嘉宾|讲者|主讲人?|导师|分享嘉宾)\s+(?P<rest>\S.*)$")


def _trailing_paren(item: str) -> Tuple[str, Optional[str]]:
    """'Paul Carleton（Anthropic）' -> ('Paul Carleton', 'Anthropic'); nested brackets are kept whole."""
    s = item.strip()
    if not s or s[-1] not in "）)":
        return s, None
    depth = 0
    for i in range(len(s) - 1, -1, -1):
        if s[i] in "）)":
            depth += 1
        elif s[i] in "（(":
            depth -= 1
            if depth == 0:
                name, role = s[:i].strip(), s[i + 1:-1].strip()
                return (name, role or None) if name else (s, None)
    return s, None


def parse_guests(text: Optional[str]) -> List[Tuple[str, Optional[str], Optional[str]]]:
    """The one-line guest summary -> [(name, role, label)], e.g.
    「圆桌主持：Federico Paoletti（Exogene）、Brian Wang（ARIA）；主持 Oliver Bailey」."""
    rows: List[Tuple[str, Optional[str], Optional[str]]] = []
    if not text or _clean(text) in (N, "无"):
        return rows
    for group in split_top(text, "；;\n"):
        if group.startswith(N):
            continue
        m = _FROM.match(group)
        if m:  # 「评委来自 McKinsey、Wise」: no names, one row
            rows.append(("（姓名未注明）", "%s，来自 %s" % (m.group("label"), m.group("rest").strip()), None))
            continue
        label = None
        m = _LABEL_COLON.match(group) or _LABEL_SPACE.match(group)
        if m:
            label, group = m.group("label").strip(), m.group("rest")
        parsed = [_trailing_paren(x) for x in split_top(group, "、")]
        # 「A、B（主办）」: the trailing 主办 covers the names before it that have no role
        if len(parsed) > 1 and parsed[-1][1] == "主办" and all(r is None for _, r in parsed[:-1]):
            parsed = [(n, "主办") for n, _ in parsed]
        for name, role in parsed:
            if role and any(k in role for k in _NO_NAME):
                name, role = "（姓名未注明）", name
            rows.append((name, role, label))
    return rows


def backgrounds(pub: Dict[str, Any]) -> Tuple[List[Tuple[str, str, str]], List[str]]:
    """speaker_backgrounds items 「姓名｜职位、公司｜背景」 -> ([(name, position, background)], notes)."""
    people: List[Tuple[str, str, str]] = []
    notes: List[str] = []
    for item in pub.get("speaker_backgrounds") or []:
        parts = [p.strip() for p in re.split(r"[｜|]", str(item))]
        if len(parts) >= 2 and parts[0] and not parts[0].startswith(N):
            people.append((parts[0], parts[1] or N, "；".join(p for p in parts[2:] if p)))
        else:
            note = re.sub(r"^%s[：:]\s*" % N, "", str(item)).strip()
            if note and note != N:
                notes.append(note)
    return people, notes


def _name_key(name: str) -> str:
    s = re.sub(r"^(dr\.?|prof\.?|professor)\s+", "", name.strip().lower())
    return re.sub(r"\s+", " ", s)


def guest_rows(pub: Dict[str, Any]) -> List[List[str]]:
    """[[name, position]]: people from speaker_backgrounds first (fuller positions), then anyone
    else in the guest summary (hosts, judges...). The same person appears once."""
    rows: List[Dict[str, Any]] = []

    def find(key: str) -> Optional[Dict[str, Any]]:
        for r in rows:
            k = r["key"]
            if k and (k == key or (min(len(k), len(key)) >= 3 and (
                    re.search(r"(?<!\w)%s(?!\w)" % re.escape(key), k)
                    or re.search(r"(?<!\w)%s(?!\w)" % re.escape(k), key)))):
                return r
        return None

    def add(name: str, role: Optional[str], label: Optional[str] = None) -> None:
        key = "" if name.startswith("（") else _name_key(name)
        tags = [t for t in (label, "主办" if role == "主办" else None) if t]
        row = find(key) if key else None
        if row is None:
            row = {"key": key, "name": name, "role": role if role and role != "主办" else "", "tags": []}
            rows.append(row)
        for t in tags:
            if t not in row["tags"] and t not in row["role"]:
                row["tags"].append(t)

    people, _ = backgrounds(pub)
    for name, position, _bg in people:
        add(name, position)
    for name, role, label in parse_guests(pub.get("guests")):
        add(name, role, label)
    out = []
    for r in rows:
        role, tags = r["role"], "、".join(r["tags"])
        if role and tags:
            name_part, inner = _trailing_paren(role)
            if inner and all(len(x) <= 6 for x in inner.split("、")):  # 「…（评委）」 + 技术分享 -> 「…（评委、技术分享）」
                role = "%s（%s、%s）" % (name_part, inner, tags)
            else:
                role = "%s（%s）" % (role, tags)
        out.append([r["name"], role or tags or N])
    return out


def background_rows(pub: Dict[str, Any]) -> Tuple[List[List[str]], List[str]]:
    """For the details: [[name, background]] of people whose background is given, plus notes."""
    people, notes = backgrounds(pub)
    rows = [[n, bg] for n, _pos, bg in people if bg and "未写更多背景" not in bg]
    return rows, notes


# ---------------------------------------------------------------- agenda

_T = r"\d{1,2}(?:[:：.]\d{2}(?:\s*(?:am|pm))?|\s*(?:am|pm))"
# 「19:30 起」「15:00 前」「21:00 后」 belong to the time; 「前台」「后门」 do not.
_AGENDA = re.compile(r"^(?P<t>" + _T + r"(?:\s*[-–—~～至到]\s*" + _T + r")?"
                     r"(?:\s*(?:起|前(?![台排端门厅])|后(?![台排端门厅])))?)(?!\d)\s*(?P<x>.*)$", re.I)


def agenda_rows(text: Optional[str]) -> List[List[str]]:
    """「17:00 入场；17:20 欢迎」 -> [["17:00", "入场"], ["17:20", "欢迎"]]; an item without a time keeps "".
    No rows when there is no agenda (「未注明」, 「未注明（描述被截断）」): see agenda_note."""
    if not text or _clean(text).startswith(N):
        return []
    rows = []
    for item in split_top(text, "；;\n"):
        m = _AGENDA.match(item)
        if m:
            when = re.sub(r"\s+", " ", m.group("t").replace("：", ":")).strip()
            what = m.group("x").strip().lstrip("/|:：-–—•·，, ").strip()
            rows.append([when, what or N])
        else:
            rows.append(["", item])
    if len(rows) == 1 and not rows[0][0]:  # one line without a time: plain text reads better than a table
        return []
    return rows


def agenda_note(text: Optional[str]) -> str:
    """What the page shows when agenda_rows gives no rows."""
    s = _clean(text or "")
    return s or N


# ---------------------------------------------------------------- other fields

def food_items(text: Optional[str]) -> List[str]:
    s = _clean(text or "")
    if not s or s == N:
        return [N]
    s = re.sub(r"^描述提到[：:]\s*", "", s)
    return split_top(s, "；;、，\n") or [N]


def why_items(text: Optional[str]) -> List[str]:
    return split_top(text, "；;。\n") or [N]


def labelled_items(text: Optional[str]) -> List[str]:
    """「合作：Google Cloud、Superteam UK；主办：sequel」 -> one line each, every line keeping its label:
    ["合作：Google Cloud", "合作：Superteam UK", "主办：sequel"]."""
    out: List[str] = []
    for group in split_top(text, "；;\n"):
        m = _LABEL_COLON.match(group)
        if m:
            out.extend("%s：%s" % (m.group("label").strip(), x) for x in split_top(m.group("rest"), "、"))
        else:
            out.extend(split_top(group, "、"))
    return out


def host_rows(pub: Dict[str, Any]) -> List[List[Any]]:
    hosts = [h for h in pub.get("hosts") or [] if h]
    sponsors = pub.get("sponsors_partners") or N
    return [
        ["主办/联合主办", hosts or [N]],
        ["日历", [(pub.get("calendar") or "").strip() or N]],
        ["赞助与合作方", (labelled_items(sponsors) or [N]) if _clean(sponsors) != N else [N]],
    ]


def question_options(pub: Dict[str, Any]) -> List[List[str]]:
    """Answer options of each registration question, one per line (same order as the questions)."""
    out = []
    for q in pub.get("registration_questions_full") or []:
        if q.get("options_list"):  # the original list: an option may itself contain " / "
            out.append([str(o).strip() for o in q["options_list"] if str(o).strip()])
            continue
        opts = q.get("options") or ""
        out.append([o.strip() for o in str(opts).split(" / ") if o.strip()] if opts else [])
    return out


def audience_rows(pub: Dict[str, Any]) -> List[List[Any]]:
    text = pub.get("audience_and_capacity") or ""
    capacity, _, audience = text.partition("。适合人群：")
    rows: List[List[Any]] = []
    if _clean(capacity):
        rows.append(["人数", split_top(capacity, "；;。\n")])
    rows.append(["适合人群", split_top(pub.get("audience_zh") or audience or N, "；;、\n") or [N]])
    return rows


COMPETITION_LABELS = [("c", "比赛内容"), ("t", "主题/赛道"), ("p", "奖品"), ("m", "奖金"), ("o", "福利")]
TODO_ZH = "等 AI 补写中文说明"


def competition_rows(pub: Dict[str, Any]) -> List[List[Any]]:
    """Five labelled rows, each a list of items. Without AI text the page shows Chinese placeholders
    (and any prize amounts), never the English original."""
    if not pub.get("competition"):
        return []
    detail = pub.get("competition_detail") or {}
    if detail:
        return [[label, split_top(str(detail.get(k) or N), "；;\n") or [N]] for k, label in COMPETITION_LABELS]
    cash = (pub.get("prize") or {}).get("cash") or []  # only real cash, never credits or subscription values
    money = ["描述里写的现金奖：" + "、".join(cash[:6]), TODO_ZH] if cash else [TODO_ZH]
    return [[label, money if k == "m" else [TODO_ZH]] for k, label in COMPETITION_LABELS]


def prize_view(pub: Dict[str, Any]) -> Dict[str, Any]:
    p = pub.get("prize") or {}
    return {"kind": p.get("kind"), "label": p.get("label"), "items": p.get("cash_items") or []}


def notes(pub: Dict[str, Any]) -> List[str]:
    """Audience notes that did not keep the event out of the picks (e.g. 「面向学生」).
    Exclusions are shown separately, as 注意."""
    shown = {x["label"] for x in pub.get("exclusions") or []}
    labels = [r["label"] for r in pub.get("restrictions") or [] if r.get("label") and r["label"] not in shown]
    return list(dict.fromkeys(labels))


def event_view(pub: Dict[str, Any]) -> Dict[str, Any]:
    bg_rows, bg_notes = background_rows(pub)
    return {
        "venue": venue_text(pub),
        "transit": transit_text(pub),
        "food": food_items(pub.get("food")),
        "guests": guest_rows(pub),
        "why": why_items(pub.get("recommendation_reason")),
        "warn": [x["label"] for x in pub.get("exclusions") or []],
        "notes": notes(pub),
        "agenda": agenda_rows(pub.get("agenda")),
        "agenda_note": agenda_note(pub.get("agenda")),
        "qopts": question_options(pub),
        "bg": bg_rows,
        "bg_notes": bg_notes,
        "hosts": host_rows(pub),
        "audience": audience_rows(pub),
        "comp": competition_rows(pub),
        "prize": prize_view(pub),
    }


def page_view(events: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    return {e["slug"]: event_view(e) for e in events}
