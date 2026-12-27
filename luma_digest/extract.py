"""Rule-based extraction from the English description, used until AI-written text exists.

Everything here only reports what the text says ("描述提到"), never guesses.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

I = re.IGNORECASE

FORMS = ["讲座/分享", "圆桌", "Demo 展示", "社交酒会", "社交聚会", "晚宴", "工作坊", "黑客松/比赛", "线上"]

_FORMAT_RULES = [
    ("黑客松/比赛", re.compile(r"hackathon|hack ?day|hack ?night|game ?jam|buildathon|codeathon|datathon"
                          r"|(?<![a-z])hack(?![a-z])|pitch competition|competition", I),
     re.compile(r"hackathon|game ?jam|buildathon|codeathon|datathon|pitch competition", I)),
    ("工作坊", re.compile(r"workshop|hands[- ]on|masterclass|bootcamp|tutorial|code[- ]along|build session", I),
     re.compile(r"workshop|hands[- ]on|masterclass|bootcamp|code[- ]along", I)),
    ("圆桌", re.compile(r"round ?table|round-table", I), re.compile(r"round ?table|round-table", I)),
    ("Demo 展示", re.compile(r"demo|showcase|show (and|&) tell|open mic", I),
     re.compile(r"demo night|demo day|show (and|&) tell|open mic|live demos", I)),
    ("讲座/分享", re.compile(r"talks?|fireside|keynote|panel|lecture|q&a|summit|conference|seminar"
                         r"|reading (club|group)|paper club|speakers?", I),
     re.compile(r"fireside|keynote|panel discussion|lightning talks|talks? (by|from)|speakers? include"
                r"|reading (club|group)|paper club", I)),
    ("晚宴", re.compile(r"dinner|supper", I), re.compile(r"(private|seated|formal|intimate) dinner", I)),
    ("社交酒会", re.compile(r"drinks|happy hour|mixer|cocktail|after hours|after dark|(?<![a-z])pub(?![a-z])"
                        r"|party|social(?! media)", I),
     re.compile(r"happy hour|drinks reception|cocktail reception|mixer", I)),
    ("社交聚会", re.compile(r"meet-?up|networking|community|gathering|breakfast|brunch|coffee|walk|club", I),
     re.compile(r"networking|meet-?up", I)),
]


def formats(title: str, description: str, online: bool = False) -> List[str]:
    title = title or ""
    found: List[str] = []
    for name, title_rx, _ in _FORMAT_RULES:
        if title_rx.search(title):
            found.append(name)
    for name, _, desc_rx in _FORMAT_RULES:
        if name not in found and desc_rx.search(description or ""):
            found.append(name)
    found = found[:3]
    if online and "线上" not in found:
        found.append("线上")
    if not found:
        found = ["社交聚会"]
    return found


_FOOD = [
    (r"pizzas?", "披萨"), (r"breakfast", "早餐"), (r"brunch", "早午餐"), (r"lunch", "午餐"),
    (r"dinner|supper", "晚餐"), (r"canap[eé]s|snacks|bites|nibbles|finger food", "小食"),
    (r"pastr(y|ies)|croissants?", "糕点"), (r"coffee", "咖啡"), (r"(?<![a-z])tea(?![a-z])", "茶"),
    (r"refreshments", "茶点"), (r"beers?|pints", "啤酒"), (r"(?<![a-z])wine(?![a-z])", "葡萄酒"),
    (r"cocktails?", "鸡尾酒"), (r"drinks|beverages", "饮品"), (r"(?<![a-z])food(?![a-z])|catering", "食物"),
]
_FOOD_RX = [(re.compile(p, I), zh) for p, zh in _FOOD]


def food(description: str) -> str:
    seen: List[str] = []
    for rx, zh in _FOOD_RX:
        if rx.search(description or "") and zh not in seen:
            seen.append(zh)
    if not seen:
        return "未注明"
    return "描述提到：" + "、".join(seen[:6])


_TIME_LINE = re.compile(r"^\s*(?:[-•*>]\s*)?(\d{1,2}[:.]\d{2}|\d{1,2}\s?(?:am|pm))(?![\d])", I)


def agenda(description: str, limit: int = 12) -> Optional[str]:
    rows = [ln.strip(" •-*>") for ln in (description or "").splitlines() if _TIME_LINE.match(ln)]
    rows = [r for r in rows if len(r) <= 200]
    if len(rows) < 2:
        return None
    return "；".join(rows[:limit])


_COMP_TITLE = re.compile(r"hackathon|(?<![a-z])hack(?![a-z])|game ?jam|buildathon|codeathon|datathon|challenge"
                         r"|competition|prize|bounty|pitch", I)
_COMP_DESC_STRONG = re.compile(r"hackathon|game ?jam|buildathon|codeathon|datathon", I)
_COMP_DESC_PRIZE = re.compile(r"prizes?|bount(y|ies)|cash award", I)
_COMP_DESC_CONTEST = re.compile(r"judg(e|es|ed|ing)|tracks?|submissions?|compete|competition|challenge|teams? of", I)


def is_competition(title: str, description: str) -> bool:
    if _COMP_TITLE.search(title or ""):
        return True
    d = description or ""
    return bool(_COMP_DESC_STRONG.search(d) or (_COMP_DESC_PRIZE.search(d) and _COMP_DESC_CONTEST.search(d)))


_NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"  # 1,500 / 1500 / 7.50, never a trailing comma
_MONEY = re.compile(r"(?:[£$€]\s?" + _NUM + r"(?:\s?(?:[kK]|[mM]n?)(?![A-Za-z]))?"
                    r"|" + _NUM + r"\s?(?:USD|GBP|EUR|USDC)\b)")
_PRIZE_CONTEXT = re.compile(r"prizes?|winners?|(?<![a-z])win(?![a-z])|awards?|cash|bount(y|ies)|1st|2nd|3rd"
                            r"|first place|grand|reward|stablecoins?|share of", I)


def money_amounts(text: str, limit: int = 4) -> List[str]:
    """Amounts from sentences about prizes (not e.g. 'up to $350,000 in startup credits')."""
    out: List[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
        if not _PRIZE_CONTEXT.search(sentence):
            continue
        for m in _MONEY.finditer(sentence):
            s = re.sub(r"\s+", "", m.group(0))
            if s not in out:
                out.append(s)

    def value(s: str) -> float:
        num = re.sub(r"[^\d.]", "", s.replace(",", ""))
        try:
            v = float(num)
        except ValueError:
            return 0.0
        low = s.lower()
        if low.endswith("k"):
            return v * 1000
        if low.endswith("m") or low.endswith("mn"):
            return v * 1000000
        return v

    return sorted(out, key=value, reverse=True)[:limit]


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_HINT_GROUPS = {
    "cc": re.compile(r"challenge|build|hackathon|game jam|teams?|solo|submit|demo|pitch|format|rules?", I),
    "ct": re.compile(r"tracks?|themes?|categor(y|ies)|brief|prompts?", I),
    "cp": re.compile(r"prizes?|award|winners?|win (a|the)|bount(y|ies)|trophy", I),
    "cm": _MONEY,
    "co": re.compile(r"credits|swag|perks|free (food|lunch|pizza|drinks)|mentor|every(one|body) (gets|receives)"
                     r"|each participant|all participants", I),
}


def competition_hints(description: str, per_field: int = 3) -> Dict[str, List[str]]:
    sentences = [s.strip(" •-*") for s in _SENTENCE_SPLIT.split(description or "")]
    sentences = [s for s in sentences if 12 <= len(s) <= 260]
    out: Dict[str, List[str]] = {k: [] for k in _HINT_GROUPS}
    used = set()
    for key in ("cm", "cp", "ct", "co", "cc"):
        for s in sentences:
            if len(out[key]) >= per_field:
                break
            if s in used:
                continue
            if _HINT_GROUPS[key].search(s):
                out[key].append(s)
                used.add(s)
    return out


def excerpt(description: str, limit: int = 420) -> str:
    text = re.sub(r"\n+", " / ", (description or "").strip())
    return text if len(text) <= limit else text[:limit].rstrip() + "…"
