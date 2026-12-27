"""Who an event is for: women-only, one school's students, members, executives, invite-only.

Each finding keeps the sentence it came from, so the page can show why. Matching is
deliberately conservative: a miss leaves the event visible with its description; a false
alarm only keeps it out of the picks, never out of the full list.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from .util import snippet

I = re.IGNORECASE

WOMEN_TITLE = re.compile(r"(?<![A-Za-z])(women|woman|female|ladies|girls|womxn)(?![A-Za-z])", I)
WOMEN_DESC = re.compile(
    r"women[- ]only|for women(?![A-Za-z])|open to women|only (open )?to women|women,? (and|&) non[- ]binary"
    r"|female[- ]identifying|women[- ]identifying|for female founders|female founders only"
    r"|this (event|meetup|session|community) is for women|women in tech roles", I)
INVITE = re.compile(
    r"invite[- ]only|invitation[- ]only|by invitation|by invite(?![a-z])|invited guests only|strictly invite"
    r"|referral[- ]only|by referral|must be referred|private invitation"
    r"|closed[- ]door (event|session|dinner|roundtable|meeting|gathering|forum)", I)
EXEC_TITLE = re.compile(
    r"(?<![A-Za-z])(executives?|execs?|c-suite|c-level|cxos?|cfos?|cisos?|cios?|cmos?)(?![A-Za-z])"
    r"(?!\s+(assistants?|search|summar(y|ies)|coach(es|ing)?|functions?|education|mba))"
    r"|leaders'?\s+(dinner|table|breakfast|roundtable|forum|lunch|summit)|leadership (dinner|roundtable|forum)"
    r"|private dinner for", I)
_FIELDS = (r"(?:(?:technology|tech|security|business|engineering|finance|financial|marketing|legal|hr|people|data"
           r"|ai|product|it|digital|operations|risk|innovation)(?:,|\s+and|\s*&)?\s+)*")
# 「for leaders, operators, and founders」 is a mixed audience, not executives only (getmoxie-9boo in
# Kimi's review of trial_11): the same phrase also names founders, builders, engineers ...
_MIXED_AUDIENCE = (r"(?![^.;:!?\n]{0,40}?(?<![a-z])(?:operators|founders|builders|engineers|developers|makers"
                   r"|creators|students|practitioners|anyone|everyone)(?![a-z]))")
EXEC_DESC = re.compile(
    r"for (?:senior |c-suite |c-level )?" + _FIELDS +
    r"(?:leaders|executives|decision[- ]makers|heads of|cfos|ctos|cisos|cios|cmos|cxos|directors)(?![a-z])"
    + _MIXED_AUDIENCE +
    r"|(?:cfos|cisos|cxos|executives|senior leaders)(?: and [a-z-]+)? only"
    r"|hand-?picked (?:group|guests|attendees|leaders|founders|executives|security leaders)"
    r"|select group of (?:senior )?|vp\+|director[- ]level|in-house (?:legal|counsel)|general counsel", I)
MEMBERS = re.compile(
    r"(members|fellows|faculty|employees|staff|alumni|partners|customers)( and [a-z ,]{1,40})? only"
    r"|open (only )?to (our )?(faculty|fellows|members|employees|alumni|partners|customers)"
    r"|exclusive(ly)? for (our )?(members|partners|customers)", I)
# School names must be capitalised (that is what tells "UCL students" from "all students"),
# so only the surrounding words are matched case-insensitively.
SCHOOL_A = re.compile(
    r"(?i:only (?:open )?(?:to|for)|exclusively (?:to|for)|open (?:only )?to|must be (?:a|an)|restricted to"
    r"|limited to)\s+(?i:current\s+)?((?:[A-Z][\w'&.-]*\s+){0,3}?[A-Z][\w'&.-]*)\s+"
    r"(?i:(students?|undergrad(?:uate)?s?|postgrad(?:uate)?s?|society members|alumni))")
SCHOOL_B = re.compile(r"((?:[A-Z][\w'&.-]*\s+){0,3}?[A-Z][\w'&.-]*)\s+(?i:students\s+only)")
STUDENTS = re.compile(
    r"students? only|only (open )?(to|for) (current )?(university |uni )?students|for (current )?(university )?"
    r"students and (recent )?graduates|students and recent graduates|for tech students"
    r"|for (university|uni) students"
    # "open to all students." is a students-only event; "open to all students and professionals" is not.
    r"|open to all (?:(?:university|uni) )?students(?!\s*(?:,|&|\+|/|(?:and|or|as well)\b))", I)

_NOT_SCHOOLS = {"all", "any", "our", "the", "current", "university", "uni", "tech", "and", "or", "for",
                "open", "only", "a", "an"}


def _school_ok(name: str, schools: List[str]) -> bool:
    n = name.lower()
    return any(s and (s.lower() in n or n in s.lower()) for s in schools)


def detect(title: str, description: str, cfg_audience: Dict) -> List[Dict]:
    """Return findings: {kind, label, evidence, applies}. `applies` False = noted only."""
    found: List[Dict] = []
    text = description or ""
    schools = cfg_audience.get("schools") or []
    is_student: Optional[bool] = cfg_audience.get("is_student")

    m = WOMEN_TITLE.search(title or "")
    if m:
        found.append({"kind": "women", "label": "可能仅限女性或以女性为主", "evidence": "标题：" + title,
                      "applies": not cfg_audience.get("women_events_ok")})
    else:
        m = WOMEN_DESC.search(text)
        if m:
            found.append({"kind": "women", "label": "可能仅限女性或以女性为主",
                          "evidence": snippet(text, m.start(), m.end()),
                          "applies": not cfg_audience.get("women_events_ok")})

    for rx in (SCHOOL_A, SCHOOL_B):
        m = rx.search(text) or rx.search(title or "")
        if not m:
            continue
        name = m.group(1).strip()
        if name.lower() in _NOT_SCHOOLS or name.split()[0].lower() in _NOT_SCHOOLS:
            continue
        ok = _school_ok(name, schools)
        label = "仅限 %s 的学生/成员" % name  # ok or not shows as 提示 or 注意 on the card
        found.append({"kind": "school", "label": label,
                      "evidence": snippet(m.string, m.start(), m.end()), "applies": not ok, "school": name})
        break

    if not any(f["kind"] == "school" for f in found):
        m = STUDENTS.search(text) or STUDENTS.search(title or "")
        if m:
            if is_student is True:
                applies, label = False, "面向学生"
            elif is_student is False:
                applies, label = True, "仅限学生/应届毕业生"
            else:
                applies, label = False, "面向学生/应届毕业生（请确认你是否符合）"
            found.append({"kind": "students", "label": label, "evidence": snippet(m.string, m.start(), m.end()),
                          "applies": applies})

    m = MEMBERS.search(text)
    if m:
        found.append({"kind": "members", "label": "仅限特定会员/成员", "evidence": snippet(text, m.start(), m.end()),
                      "applies": True})

    m = EXEC_TITLE.search(title or "")
    src = title
    if not m:
        m = EXEC_DESC.search(text)
        src = text
    if m:
        found.append({"kind": "executive", "label": "面向高管或资深从业者",
                      "evidence": ("标题：" + title) if src == title else snippet(text, m.start(), m.end()),
                      "applies": True})

    m = INVITE.search(title or "") or INVITE.search(text)
    if m:
        found.append({"kind": "invite", "label": "邀请制/需推荐", "evidence": snippet(m.string, m.start(), m.end()),
                      "applies": True})
    return found


def _is_cjk(c: str) -> bool:
    o = ord(c)
    return 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or 0x3040 <= o <= 0x30FF or 0xAC00 <= o <= 0xD7AF


def language(text: str) -> str:
    """'en' (mostly Latin letters), 'zh' (mostly CJK: shown as a note, no penalty) or 'other'."""
    letters = [c for c in text or "" if c.isalpha()]
    if len(letters) < 80:
        return "en"
    non_latin = [c for c in letters if not c.isascii()]
    if len(non_latin) / float(len(letters)) <= 0.35:
        return "en"
    cjk = sum(1 for c in non_latin if _is_cjk(c))
    return "zh" if cjk >= 0.6 * len(non_latin) else "other"
