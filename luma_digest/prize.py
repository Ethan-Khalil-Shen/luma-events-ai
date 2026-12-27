"""Prize money: does an event offer a cash prize, and how much?

Cash: money paid to winners — cash prizes, prize pools, stablecoins, bounties, grants.
Not cash: credits, subscriptions, vouchers, tickets, swag, and the stated value of such prizes
("6 months of Devin Max ($1,200 each)" is a subscription, not $1,200 in cash).

Two sources:
  - the English description (always there): each amount in a prize sentence is judged by the words
    of its own clause;
  - the AI-written Chinese competition_detail, when there is one: 「奖金」(m) lists cash prizes,
    「奖品」(p) everything else.
When the AI wrote competition_detail, its 「奖金」 alone decides the cash prize (2026-12-06): the rules read
"plus $50 cash for completing a short survey" (a reward for filling in a survey) as a 「现金奖 $50」.
The page emphasises cash prizes; other prizes get a plain label.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from .extract import _MONEY

I = re.IGNORECASE

_ZH_MONEY = re.compile(r"(?P<num>\d[\d,]*(?:\.\d+)?)\s*(?P<wan>万)?\s*(?P<cur>美元|美金|英镑|欧元)")
_ZH_SYMBOL = {"美元": "$", "美金": "$", "英镑": "£", "欧元": "€"}

_PRIZE_LINE = re.compile(
    r"prizes?|winners?|(?<![a-z])win(?:s|ning)?(?![a-z])|awards?|awarded|(?<![a-z])cash(?![a-z])|bount(?:y|ies)"
    r"|(?<![a-z0-9])(?:1st|2nd|3rd|[4-9]th)(?![a-z])|(?:first|second|third) place|runners?[- ]up|grand"
    r"|rewards?|stablecoins?|share of|prize pool|track winner|top (?:\d+|three|five|ten)|(?<![a-z])best\s"
    r"|up for grabs|challenge", I)
_PRIZE_HEADER = re.compile(r"prizes?|awards?|rewards?|bount(?:y|ies)|what (?:you(?:'ll| will| can)? )?win"
                           r"|up for grabs", I)
_CASH = re.compile(r"(?<![a-z])cash(?![a-z])|prize money|prize pool|pool of|prize fund|stablecoins?"
                   r"|(?<![a-z])usd[ct](?![a-z])|bank transfer|paid (?:to|out|in)|bount(?:y|ies)"
                   r"|(?<![a-z])grants?(?![a-z])|cheque", I)
_UNCLEAR = re.compile(r"in prizes|prizes? worth|worth of prizes|prize package|prizes? (?:total(?:l)?ing|valued)", I)
_NOT_CASH = re.compile(
    r"credits?|(?<![a-z])months?(?![a-z])|years? of|a year(?![a-z])|subscriptions?|(?<![a-z])plans?(?![a-z])"
    r"|licen[cs]es?|worth|(?<![a-z])valued?(?![a-z])|vouchers?|gift ?cards?|swag|merch|tickets?"
    r"|of compute|(?<![a-z])gpus?(?![a-z])|(?<![a-z])tokens?(?![a-z])|hardware|laptops?|devices?|headphones"
    r"|troph(?:y|ies)|access|memberships?|perks?|discounts?|coupons?|(?<![a-z])tools?(?![a-z])|software"
    r"|(?<![a-z])products?(?![a-z])|equity", I)
_NOT_PRIZE = re.compile(
    r"(?<![a-z])rais(?:e|ed|es|ing)(?![a-z])|funding|valuation|revenue|(?<![a-z])arr(?![a-z])|salar(?:y|ies)"
    r"|invest(?:ed|ment|ments|ors?)?(?![a-z])|backed|(?<![a-z])fund(?![a-z])|portfolio|turnover"
    r"|early.?bird|(?<![a-z])entry(?![a-z])|admission|(?<![a-z])fees?(?![a-z])|(?<![a-z])prices?(?![a-z])"
    r"|(?<![a-z])costs?(?![a-z])|deposit|donat|refund|raffle|prize draw|lucky draw|(?<![a-z])off(?![a-z])"
    r"|(?<![a-z])surveys?(?![a-z])|questionnaires?", I)
_POOL = re.compile(r"share of|prize pool|pool of|prize fund|in total|total of|totall?ing", I)
# Words that really mean "there are prizes" ("the best strategy wins" alone does not).
_STRONG_PRIZE = re.compile(r"prizes?|awards?|rewards?|bount(?:y|ies)|(?<![a-z])cash(?![a-z])|up for grabs", I)
_TBD = re.compile(r"(?:prizes?|rewards?|awards?)\s+(?:are\s+|will be\s+|to be\s+)?"
                  r"(?:announced|revealed|confirmed|tb[ac])|prizes?\s*[:\-–]\s*tb[ac]", I)
_BOUND = re.compile(r"[;；,，|•·]|\s[-–—]\s|\s(?:plus|and|or|with|\+)\s", I)
_PARENS = re.compile(r"\([^()]*\)|（[^（）]*）")

_ZH_NONCASH = re.compile(r"额度|积分|订阅|价值|会员|许可|代金券|礼品卡|周边|门票")
_ZH_CASH = re.compile(r"现金|稳定币|奖金|悬赏|资助")
_ZH_POOL = re.compile(r"共分|总奖金|奖金池|总额|总计")
_ZH_NO_CASH = re.compile(r"(?:无|没有|不设|不提供)(?:现金|奖金)")
# A reward for filling in a survey is not a prize, in whichever field the AI put it (2026-12-06: Claude wrote
# 「完成 brox.ai 简短问卷可得 $50 现金」 into 「奖金」).
_ZH_SURVEY = re.compile(r"问卷|调查|调研")


# ---------------------------------------------------------------- amounts

def money_value(s: str) -> Tuple[str, float]:
    """('$', 1000.0) for "$1,000"; '1.5万英镑' style strings are normalised before they get here."""
    up = s.upper()
    cur = "£" if ("£" in s or "GBP" in up) else "€" if ("€" in s or "EUR" in up) else "$"
    m = re.search(r"\d[\d,]*(?:\.\d+)?", s)
    num = float(m.group(0).replace(",", "")) if m else 0.0
    tail = s.strip().lower()
    if re.search(r"\d\s*k$", tail):
        num *= 1000
    elif re.search(r"\d\s*mn?$", tail):
        num *= 1000000
    return cur, num


def _fmt(cur: str, num: float) -> str:
    return "%s%s" % (cur, "{:,.0f}".format(num) if num == int(num) else "{:,.2f}".format(num))


def amounts(text: str) -> List[Tuple[int, int, str]]:
    """[(start, end, "$1,000")] for "$1,000", "£3k", "500 USDC" and "1000 美元" / "1.5万英镑"."""
    out = [(m.start(), m.end(), re.sub(r"\s+", "", m.group(0))) for m in _MONEY.finditer(text or "")]
    for m in _ZH_MONEY.finditer(text or ""):
        if any(s <= m.start() < e for s, e, _ in out):
            continue
        num = float(m.group("num").replace(",", "")) * (10000 if m.group("wan") else 1)
        out.append((m.start(), m.end(), _fmt(_ZH_SYMBOL[m.group("cur")], num)))
    return sorted(out)


def _merge(*lists: List[str]) -> List[str]:
    """Unique amounts (by currency and value), largest first."""
    seen: Dict[Tuple[str, float], str] = {}
    for lst in lists:
        for a in lst or []:
            seen.setdefault(money_value(a), a)
    return [seen[k] for k in sorted(seen, key=lambda k: -k[1])]


def _inside_parens(text: str, start: int) -> int:
    """Index of the bracket that encloses position `start`, or -1."""
    for o, c in (("(", ")"), ("（", "）")):
        i = text.rfind(o, 0, start)
        if i != -1 and text.rfind(c, 0, start) < i:
            return i
    return -1


# ---------------------------------------------------------------- the English description

def _clause(line: str, start: int, end: int) -> str:
    """The words that say what an amount is: its own clause, without other brackets. An amount in
    brackets ("($1,200 each)") is the value of what comes just before the bracket."""
    open_ = _inside_parens(line, start)
    if open_ != -1:
        close = line.find(")" if line[open_] == "(" else "）", end)
        before = line[:open_]
        cut = max([m.end() for m in _BOUND.finditer(before)] or [0])
        return before[cut:] + " " + line[open_ + 1:close if close != -1 else len(line)]
    cut = max([m.end() for m in _BOUND.finditer(line[:start])] or [0])
    m = _BOUND.search(line, end)
    return _PARENS.sub(" ", line[cut:m.start() if m else len(line)])


def _judge(clause: str) -> Optional[str]:
    if _NOT_PRIZE.search(re.sub(r"prize fund", " ", clause, flags=I)):
        return None
    if _CASH.search(clause):
        return "cash"
    if _UNCLEAR.search(clause):
        return "unclear"
    if _NOT_CASH.search(clause):
        return "noncash"
    return "cash"  # a bare amount in a prize sentence: "1st: $500", "$1,000 for the Track 1 winner"


def _sentences(title: str, description: str) -> List[str]:
    out = [title or ""]
    for raw in re.split(r"\n+", description or ""):
        out.extend(s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9£$€])", raw) if s.strip())
    return out


def analyze(title: str, description: str) -> Dict[str, Any]:
    """Rule reading of the English text: cash amounts, a stated pool, and whether other prizes exist."""
    cash: List[str] = []
    unclear: List[str] = []
    pool: Optional[str] = None
    noncash = tbd = prize_words = False
    carry = 0
    prev_prize = False
    for s in _sentences(title, description):
        found = amounts(s)
        prize_line = bool(_PRIZE_LINE.search(s))
        header = len(s) <= 60 and not found and bool(_PRIZE_HEADER.search(s))
        if not found and not prize_line and len(s) <= 40:  # a new short heading ends a prize list
            carry = 0
        is_prize = prize_line or carry > 0 or (prev_prize and bool(found) and len(s) <= 160)
        carry = 8 if header else max(carry - 1, 0)
        if _TBD.search(s):
            tbd = True
        if not is_prize:
            prev_prize = False
            continue
        prev_prize = True
        if _STRONG_PRIZE.search(s):
            prize_words = True
        if not found:
            if _NOT_CASH.search(s) and not _NOT_PRIZE.search(s):
                noncash = True
            continue
        for start, end, amt in found:
            kind = _judge(_clause(s, start, end))
            if kind == "cash":
                cash.append(amt)
                if pool is None and _POOL.search(s[max(0, start - 40):end + 15]):
                    pool = amt
            elif kind == "unclear":
                unclear.append(amt)
            elif kind == "noncash":
                noncash = True
    return {"cash": _merge(cash), "pool": pool, "unclear": _merge(unclear), "noncash": noncash, "tbd": tbd,
            "prize_words": prize_words}


# ---------------------------------------------------------------- the AI's Chinese fields

def _split(text: str) -> List[str]:
    return [x.strip(" 　，,。；;") for x in re.split(r"[；;\n]", text or "") if x.strip(" 　，,。；;")]


_ZH_BOUND = re.compile(r"[、，,；;：:]")


def _zh_clause(item: str, start: int, end: int) -> str:
    """Same idea as _clause, for the Chinese fields: 「每位队员 3 个月 ElevenLabs Pro（每人价值 $297）」
    is judged on its own, not on 「资助」 elsewhere in the sentence."""
    open_ = _inside_parens(item, start)
    if open_ != -1:
        close = item.find("）" if item[open_] == "（" else ")", end)
        before = item[:open_]
        cut = max([m.end() for m in _ZH_BOUND.finditer(before)] or [0])
        return before[cut:] + " " + item[open_ + 1:close if close != -1 else len(item)]
    cut = max([m.end() for m in _ZH_BOUND.finditer(item[:start])] or [0])
    m = _ZH_BOUND.search(item, end)
    return _PARENS.sub(" ", item[cut:m.start() if m else len(item)])


def analyze_ai(detail: Any) -> Optional[Dict[str, Any]]:
    """competition_detail: 「奖金」(m) is cash unless an item is clearly a value or credits;
    in 「奖品」(p) only items that say 现金/稳定币/悬赏/奖金 count as cash. An item of 「奖金」 that says
    there is cash without an amount (「获胜者可获现金（金额未注明）」) sets cash_unspecified. Items about a
    survey (问卷/调查/调研) are never prizes."""
    if not isinstance(detail, dict):
        return None
    cash: List[str] = []
    items: List[str] = []
    pool: Optional[str] = None
    unspecified = False
    for field, default_cash in (("m", True), ("p", False)):
        for item in _split(str(detail.get(field) or "")):
            if item.startswith("未注明") or _ZH_SURVEY.search(item):
                continue
            found = amounts(item)
            if field == "m" and not found and _ZH_CASH.search(item) and not _ZH_NO_CASH.search(item):
                unspecified = True
                items.append(item)
                continue
            took = False
            for start, end, amt in found:
                ctx = _zh_clause(item, start, end)
                if _ZH_NONCASH.search(ctx) and not _ZH_CASH.search(ctx):
                    continue
                if not default_cash and not _ZH_CASH.search(ctx):
                    continue
                cash.append(amt)
                took = True
                if pool is None and _ZH_POOL.search(ctx):
                    pool = amt
            if took:
                items.append(item)
    p = str(detail.get("p") or "").strip()
    m = str(detail.get("m") or "")
    return {
        "cash": _merge(cash), "pool": pool, "items": items, "cash_unspecified": unspecified,
        "noncash": bool(p) and not p.startswith("未注明") and "未注明" not in p and "待公布" not in p,
        "unknown": "未注明" in p and not p.startswith("未注明"),
        "tbd": "待公布" in p or "待公布" in m,
    }


# ---------------------------------------------------------------- what the page shows

def cash_phrase(cash: List[str], pool: Optional[str]) -> str:
    if pool:
        return "现金奖池 %s" % pool
    if len(cash) > 1:
        return "现金奖 最高 %s" % cash[0]
    return "现金奖 %s" % cash[0]


def combine(rule: Optional[Dict[str, Any]], detail: Any, competition: bool) -> Dict[str, Any]:
    """The prize summary for one event (stored in digest.json as "prize"). With the AI's competition_detail,
    the cash prize is the AI's alone: it read the whole description, the rules only the words around
    each amount. A pool the rules found still names the AI's amount when it is the same sum."""
    rule = rule or {}
    from_ai = analyze_ai(detail)
    ai = from_ai or {}
    if from_ai is not None:
        cash = list(from_ai["cash"])
        same = rule.get("pool") and money_value(rule["pool"]) in {money_value(a) for a in cash}
        pool = from_ai["pool"] or (rule["pool"] if same else None)
    else:
        cash = _merge(rule.get("cash"))
        pool = rule.get("pool")
    kind: Optional[str] = None
    label: Optional[str] = None
    items: List[str] = []
    if cash:
        kind, label = "cash", cash_phrase(cash, pool)
        items = list(ai.get("items") or []) or ["描述里写的现金奖：" + "、".join(cash[:6])]
    elif ai.get("cash_unspecified"):
        kind, label = "cash", "现金奖（金额未写明）"
        items = list(ai.get("items") or [])
    elif competition:
        if ai.get("noncash") or rule.get("noncash"):
            kind, label = "noncash", "有奖品（非现金）"
        elif rule.get("unclear"):
            kind, label = "unclear", "奖品总值 %s（未写明是否现金）" % rule["unclear"][0]
        elif ai.get("tbd") or rule.get("tbd"):
            kind, label = "tbd", "奖品待公布"
        elif ai.get("unknown") or rule.get("prize_words"):
            kind, label = "unknown", "有奖品（具体未写明）"
    return {"kind": kind, "label": label, "cash": cash, "pool": pool if cash else None, "cash_items": items}
