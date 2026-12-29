"""AI-written fields (Chinese translation, speakers, reasons...) cached by api_id across runs.

Two groups:
  facts     — do not depend on the user's preferences (translation, speakers, food...).
              Stale when the event description changes.
  judgement — stars and reason. Stale when the preferences in the config change, or (since
              2026-12-06) when the registration state changes, e.g. 免费需审核 -> 已满可候补: a reason
              written for an open event read 「剩 18 个名额，建议尽早报名」 on a card that said 已满.
Plus, since 2026-12-05, "route": the AI's travel-time estimate for an event TfL gave no answer for
(see ai_fill). It is tied to the event's place and time, and TfL's own answer always wins.

Old data from 2026-12-02 is imported as facts only: its stars/reasons were written for
earlier preferences (a career app), so they are re-done for the current goals.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any, Dict, List, Optional, Tuple

from .extract import FORMS
from .util import iso, read_json, short_hash, write_json, normalize_space

FACT_FIELDS = ["title_zh", "guests", "format", "food", "detailed_intro_zh", "agenda", "speaker_backgrounds",
               "sponsors_partners", "audience_zh", "registration_questions_zh", "competition",
               "competition_detail"]
JUDGEMENT_FIELDS = ["recommendation_stars", "recommendation_reason"]
REQUIRED_FACTS = ["title_zh", "detailed_intro_zh"]
# competition_detail written as a plain word for an event that is not a competition: the same as leaving it out
NO_COMPETITION_DETAIL = {"未注明", "无", "不适用", "否", "null", "none", "None", "N/A"}

# How product names are written (2026-12-06): both languages kept, English first then Chinese; in
# Chinese text the Chinese leads and the English original follows in brackets. All AI fields here are
# Chinese text, so in practice 「中文名（English Name）」.
PRODUCT_NAMES_ZH = ("产品名中英文都保留：在中文句子里以中文为主体，英文原名放在后面的括号里，"
                    "如「一个月的 VASA 灵感 MCP 专业版（Inspiration MCP Pro）」；单独列出、前后没有中文时，先写英文再写中文。"
                    "公司、品牌名本身没有中文名的（如 Modal、fal、PolyAI）照写英文。")

_REASON_GUIDE = ("推荐理由（中文 1–2 句，结合%s；不写剩余名额、报名人数这类会变的数字；"
                 "这是你的判断，不代表主办方）")
FIELD_GUIDE = {
    "title_zh": "中文标题（意译；公司、品牌名保留英文，产品名中英文都保留，写法见「产品名」规则）",
    "guests": "嘉宾：每人写成「姓名（职位/公司）」，多人用「、」分隔，主办方写「姓名（主办）」，"
              "可以加分组前缀如「评委：」；没写就填「未注明」",
    "format": "活动形式，从这些里选 1–3 个：" + "、".join(FORMS),
    "food": "餐饮，照描述写；几样并列用「、」分隔（如「披萨、饮品」），没写就填「未注明」",
    "detailed_intro_zh": "详细介绍（中文，3–6 句，只写描述里有的内容）",
    "agenda": "议程（中文），每项写成「时间 内容」（如「18:00 签到」），按时间先后用「；」分隔；没有就填「未注明」",
    "speaker_backgrounds": "嘉宾背景列表，每项「姓名｜职位、公司｜背景」三段，用「｜」分隔；"
                           "只根据描述或标明（网络查询）的资料，不猜同名人",
    "sponsors_partners": "赞助与合作方，多个用「、」分隔，没写就填「未注明」",
    "audience_zh": "适合人群（中文），几类人用「、」分隔",
    "registration_questions_zh": "报名问卷的中文翻译列表，顺序与 registration_questions_en 一一对应",
    "competition": "是否比赛类（黑客松、挑战赛、有奖金/奖品）：true/false",
    "competition_detail": "比赛类才填：{c: 比赛内容, t: 主题/赛道, p: 奖品, m: 奖金, o: 其他福利}。"
                          "m 只写现金（现金、稳定币、悬赏、资助金），写清名次和金额，如「第一名 $500 现金」；"
                          "m 只写比赛的奖金，填问卷、做调研或注册就给的现金不是奖金，写在 o；"
                          "额度、订阅、实物等非现金奖品写在 p，写明价值，如「每人 6 个月 Devin Max（价值 $1,200）」。"
                          "全部用中文描述，不要直接引用英文原句；公司、品牌名可以只写英文，产品名中英文都保留，"
                          "写法见「产品名」规则；同一项里几条并列内容"
                          "（几条赛道、几个名次的奖品）用「；」分隔；没写就填「未注明」。不是比赛类的活动写 null",
    "recommendation_stars": "按当前偏好打分，整数 1–5",
    "recommendation_reason": _REASON_GUIDE % "偏好、报名状态和路程",
}
FIELD_GUIDE_NO_TRAVEL = dict(FIELD_GUIDE, recommendation_reason=_REASON_GUIDE % "偏好和报名状态")  # no journeys there

INSTRUCTIONS_ZH = (
    "下面每一项是还缺 AI 内容的活动。请按 field_guide 填好每项的 fill（只填 need 里列出的组："
    "facts = 翻译和事实字段，judgement = 星级和推荐理由），不要改其他字段。"
    "只根据 description_en 和页面信息写，不编造；没有的写「未注明」。星级和理由按 preferences 判断。"
    "「产品名」规则：" + PRODUCT_NAMES_ZH +
    "填好后保存为 JSON，运行：python3 -m luma_digest merge-enrichment <文件> --source <你的名字>。"
)


def description_hash(text: str) -> str:
    return short_hash(normalize_space(text or ""))


# Four or more English words in a row. Short names such as 「Devin Max」 or 「Alfrd x Cognition」 pass.
_EN_RUN = re.compile(r"[A-Za-z][A-Za-z'’\-]*(?:[ \t,.:;!?/&+]+[A-Za-z][A-Za-z'’\-]*){3,}")
# An English original in brackets after the Chinese, 「灵感 MCP 专业版（VASA Inspiration MCP Pro）」, is how
# product names are written (PRODUCT_NAMES_ZH), not an English sentence; more than 8 words in brackets still is.
_BRACKETED = re.compile(r"（([^（）]*)）|\(([^()]*)\)")
_EN_WORD = re.compile(r"[A-Za-z][A-Za-z'’\-]*")
BRACKETED_MAX_WORDS = 8
ENGLISH_LEFT = "competition_detail 里还有英文原句"  # start of the warning: kept, and asked again next run


def _without_bracketed_names(text: str) -> str:
    def drop(m: Any) -> str:
        inner = m.group(1) if m.group(1) is not None else m.group(2)
        return " " if len(_EN_WORD.findall(inner)) <= BRACKETED_MAX_WORDS else m.group(0)

    return _BRACKETED.sub(drop, text)


def english_phrases(detail: Any) -> List[str]:
    """English phrases left in a competition_detail; the page shows competition info in Chinese only."""
    if not isinstance(detail, dict):
        return []
    found: List[str] = []
    for v in detail.values():
        found.extend(_EN_RUN.findall(_without_bracketed_names(str(v or ""))))
    return found


class EnrichmentStore:
    def __init__(self, path: str):
        self.path = path
        self.data: Dict[str, Dict[str, Any]] = read_json(path, {}) or {}

    def save(self) -> None:
        write_json(self.path, self.data, indent=1)

    def get(self, api_id: str) -> Dict[str, Any]:
        return self.data.get(api_id) or {}

    def status(self, api_id: str, desc_hash: str, prefs: str, state: Optional[str] = None
               ) -> Tuple[List[str], List[str]]:
        """(groups needed, reasons in Chinese). state: the event's registration state now (registration.py),
        compared with the one the stars were given for; None = not checked."""
        rec = self.get(api_id)
        need: List[str] = []
        why: List[str] = []
        facts = rec.get("facts") or {}
        meta = rec.get("facts_meta") or {}
        if not facts:
            need.append("facts")
            why.append("新活动，还没有中文内容")
        else:
            missing = [f for f in REQUIRED_FACTS if not facts.get(f)]
            if missing:
                need.append("facts")
                why.append("缺少：" + "、".join(missing))
            elif meta.get("desc_hash") and desc_hash and meta["desc_hash"] != desc_hash:
                need.append("facts")
                why.append("活动描述有更新")
            elif english_phrases(facts.get("competition_detail")):
                need.append("facts")
                why.append("比赛信息里还有英文原句，需要改成中文描述")
        judgement = rec.get("judgement") or {}
        jmeta = rec.get("judgement_meta") or {}
        if not judgement.get("recommendation_stars"):
            need.append("judgement")
            why.append("还没有按当前偏好的星级和理由")
        elif jmeta.get("prefs_hash") != prefs:
            need.append("judgement")
            why.append("偏好已更新，需要重新评分")
        elif state and jmeta.get("state") != state:
            need.append("judgement")
            if jmeta.get("state"):
                why.append("报名状态变了（%s → %s），需要重新评分" % (jmeta["state"], state))
            else:  # stars given before 2026-12-06 have no state with them: re-done once
                why.append("评分时没有记下报名状态，按现在的状态（%s）重新评分" % state)
        return need, why

    def route_estimate(self, api_id: str, key: Optional[str]) -> Optional[Dict[str, Any]]:
        """The AI's travel-time estimate for this event, if it was made for the same place and time
        (key = transit.cache_key); a moved or rescheduled event needs a new one."""
        r = self.get(api_id).get("route") or {}
        if key and r.get("key") == key and isinstance(r.get("minutes"), int):
            return r
        return None

    def set_route(self, api_id: str, key: str, minutes: int, lines: str, source: str, now: dt.datetime) -> None:
        self.data.setdefault(api_id, {})["route"] = {"key": key, "minutes": int(minutes), "lines": lines,
                                                     "source": source, "updated_at": iso(now)}

    def baseline_desc_hash(self, api_id: str, desc_hash: str) -> None:
        """Legacy facts have no description hash; adopt the first one we see."""
        rec = self.data.get(api_id)
        if rec and rec.get("facts") and not (rec.get("facts_meta") or {}).get("desc_hash") and desc_hash:
            rec.setdefault("facts_meta", {})["desc_hash"] = desc_hash

    def merge(self, api_id: str, fill: Dict[str, Any], source: str, desc_hash: Optional[str], prefs: str,
              now: dt.datetime, state: Optional[str] = None) -> List[str]:
        """Validate and store one event's fill. Returns warnings. state: the registration state the stars
        were given for (without it, the next run asks for new stars)."""
        warnings: List[str] = []
        clean, w = validate_fill(fill)
        warnings.extend(w)
        rec = self.data.setdefault(api_id, {})
        facts = {k: v for k, v in clean.items() if k in FACT_FIELDS}
        judgement = {k: v for k, v in clean.items() if k in JUDGEMENT_FIELDS}
        if facts:
            merged = dict(rec.get("facts") or {})
            merged.update(facts)
            rec["facts"] = merged
            rec["facts_meta"] = {"source": source, "updated_at": iso(now), "desc_hash": desc_hash}
        if judgement:
            merged = dict(rec.get("judgement") or {})
            merged.update(judgement)
            rec["judgement"] = merged
            rec["judgement_meta"] = {"source": source, "updated_at": iso(now), "prefs_hash": prefs, "state": state}
        return warnings


def validate_fill(fill: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    clean: Dict[str, Any] = {}
    warnings: List[str] = []
    for k, v in (fill or {}).items():
        if v is None or v == "" or v == []:
            continue
        if k not in FACT_FIELDS and k not in JUDGEMENT_FIELDS:
            warnings.append("忽略不认识的字段 %s" % k)
            continue
        if k == "recommendation_stars":
            try:
                v = int(v)
            except (TypeError, ValueError):
                warnings.append("recommendation_stars 不是整数，已忽略")
                continue
            if not 1 <= v <= 5:
                warnings.append("recommendation_stars 应在 1–5，已忽略")
                continue
        elif k == "format":
            items = v if isinstance(v, list) else [x.strip() for x in str(v).replace("、", ",").split(",")]
            bad = [x for x in items if x not in FORMS]
            if bad:
                warnings.append("format 里有不在列表中的值 %s，已去掉" % bad)
            v = [x for x in items if x in FORMS]
            if not v:
                continue
        elif k in ("speaker_backgrounds", "registration_questions_zh"):
            if isinstance(v, str):
                v = [v]
            if not isinstance(v, list):
                warnings.append("%s 应该是列表，已忽略" % k)
                continue
            v = [str(x) for x in v]
        elif k == "competition":
            v = bool(v)
        elif k == "competition_detail":
            # 不是比赛类时写的「未注明」「无」：等于没写，不算不合格（2026-12-06 以前每次都被记成 1 处不合格）
            if isinstance(v, str) and v.strip() in NO_COMPETITION_DETAIL:
                continue
            if not isinstance(v, dict):
                warnings.append("competition_detail 应该是 {c,t,p,m,o}，已忽略")
                continue
            v = {kk: str(v.get(kk) or "未注明") for kk in ("c", "t", "p", "m", "o")}
            if english_phrases(v):
                warnings.append(ENGLISH_LEFT + "（页面上的比赛信息要全中文）；先保存，这场会继续列在待补清单里")
        else:
            v = str(v)
        clean[k] = v
    return clean, warnings


def import_legacy_daily(store: EnrichmentStore, legacy: Dict[str, Any], label: str) -> Tuple[int, int]:
    """Import facts from the old daily JSON (e.g. data/2026-12-02.json). Never overwrites newer facts."""
    added = skipped = 0
    for e in legacy.get("events") or []:
        api_id = e.get("api_id")
        if not api_id:
            continue
        rec = store.data.get(api_id) or {}
        if rec.get("facts"):
            skipped += 1
            continue
        facts: Dict[str, Any] = {}
        for k in ("title_zh", "guests", "food", "detailed_intro_zh", "agenda", "sponsors_partners", "audience_zh"):
            if e.get(k):
                facts[k] = e[k]
        if e.get("format"):
            facts["format"] = [x for x in e["format"] if x in FORMS] or None
        if e.get("speaker_backgrounds"):
            facts["speaker_backgrounds"] = list(e["speaker_backgrounds"])
        q = e.get("registration_questions_full") or []
        if q:
            facts["registration_questions_zh_by_en"] = {(x.get("en") or "").rstrip("…"): x.get("zh") for x in q
                                                        if x.get("zh")}
        if "competition" in e:
            facts["competition"] = bool(e.get("competition"))
        if e.get("competition_detail"):
            facts["competition_detail"] = e["competition_detail"]
        facts = {k: v for k, v in facts.items() if v not in (None, "", [])}
        if not facts:
            continue
        rec["facts"] = facts
        rec["facts_meta"] = {"source": label, "updated_at": legacy.get("generated_at"), "desc_hash": None}
        store.data[api_id] = rec
        added += 1
    return added, skipped


def questions_zh(facts: Dict[str, Any], questions: List[Dict[str, Any]]) -> List[Optional[str]]:
    """Chinese labels aligned with the current questions (list from AI, or legacy en->zh map)."""
    out: List[Optional[str]] = [None] * len(questions)
    lst = facts.get("registration_questions_zh")
    if isinstance(lst, list) and len(lst) == len(questions):
        return [str(x) if x else None for x in lst]
    by_en = facts.get("registration_questions_zh_by_en") or {}
    if by_en:
        for i, q in enumerate(questions):
            en = q["en"]
            for k, zh in by_en.items():
                if k and (en == k or en.startswith(k) or k.startswith(en)):
                    out[i] = zh
                    break
    return out
