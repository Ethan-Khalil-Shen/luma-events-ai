"""Rule-based first score (★1–5) against the user's goals in the config.

This is a transparent starting point, labelled 规则初评 on the page. When an AI has written
a judgement for the current preferences (enrichment), its stars and reason are used instead.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Pattern, Tuple

from .prize import cash_phrase
from .util import word_regex

STAR_CUTS = [0.8, 1.7, 2.7, 3.9]  # total score -> stars 1..5 (calibrated on London data)


def _compile_list(patterns: List[str]) -> List[Pattern[str]]:
    return [word_regex(p) for p in patterns or []]


class Scorer:
    def __init__(self, cfg: Dict[str, Any]):
        self.cfg = cfg
        self.goals = []
        for g in cfg["goals"]:
            self.goals.append({
                "key": g["key"], "label": g["label"], "tag": g.get("tag") or g["label"],
                "weight": float(g.get("weight", 1.0)),
                "strong": _compile_list(g.get("strong")), "weak": _compile_list(g.get("weak")),
            })
        self.negatives = [{"label": n["label"], "rx": _compile_list(n.get("patterns"))}
                          for n in cfg.get("negative_signals") or []]

    @staticmethod
    def _hits(rxs: List[Pattern[str]], text: str) -> List[str]:
        out = []
        for rx in rxs:
            m = rx.search(text or "")
            if m:
                out.append(m.group(0).lower())
        return out

    def goal_scores(self, title: str, description: str) -> List[Dict[str, Any]]:
        res = []
        for g in self.goals:
            st, sd = self._hits(g["strong"], title), self._hits(g["strong"], description)
            wt, wd = self._hits(g["weak"], title), self._hits(g["weak"], description)
            raw = 1.5 * min(len(st), 2) + 0.6 * min(len(sd), 4) + 0.4 * min(len(wt), 2) + 0.15 * min(len(wd), 6)
            raw = min(raw, 3.0) * g["weight"]
            evidence = []
            for w in st + sd + wt + wd:
                if w not in evidence:
                    evidence.append(w)
            res.append({"key": g["key"], "label": g["label"], "tag": g["tag"], "score": round(raw, 2),
                        "evidence": evidence[:4], "strong": bool(st or sd)})
        return res

    def negative_scores(self, title: str, description: str) -> Tuple[float, List[str]]:
        total = 0.0
        labels = []
        for n in self.negatives:
            if self._hits(n["rx"], title):
                total += 0.6
                labels.append(n["label"])
            elif self._hits(n["rx"], description):
                total += 0.2
        return min(total, 1.5), labels

    def score(self, ev: Dict[str, Any], description: str, feedback_adj: float, feedback_notes: List[str]) -> Dict:
        title = ev["title_en"]
        goals = self.goal_scores(title, description)
        # The strongest goal counts fully, the others half: hackathon blurbs that also mention
        # "founders" and "engineers" should not outrank a focused co-founder matching night by default.
        ordered = sorted((g["score"] for g in goals), reverse=True)
        total = (ordered[0] if ordered else 0.0) + 0.5 * sum(ordered[1:])
        best = max(goals, key=lambda g: g["score"]) if goals else None
        prize = False
        hack = next((g for g in goals if g["key"] == "hackathon"), None)
        if hack and hack["strong"] and (ev.get("_money") or re.search(r"prizes?|bount", description, re.I)):
            total += 0.75
            prize = True
        neg, neg_labels = self.negative_scores(title, description)
        total -= neg
        tier = ev["ai_relevance"]
        total += {"high": 0.3, "medium": 0.0, "low": -1.0}.get(tier, 0.0)
        if ev["state"] == "已满可候补":
            total -= 0.5
        mins = ev.get("tfl_minutes")
        if isinstance(mins, int) and mins > 45:
            total -= 0.25
        if ev.get("_non_english"):
            total -= 1.0
        total += feedback_adj
        stars = 1 + sum(1 for c in STAR_CUTS if total >= c)
        tags = [g["tag"] for g in goals if g["score"] >= 1.0]
        # For the variety limit, a hackathon counts as a hackathon even if its blurb scores higher on "tech".
        if hack and hack["score"] >= 1.0 and "黑客松/比赛" in (ev.get("format_rule") or []):
            best = hack
        primary = best["key"] if best and best["score"] >= 1.0 else None
        return {
            "rule_score": round(total, 2),
            "rule_stars": int(stars),
            "primary_goal": primary,
            "goal_tags": tags,
            "goal_scores": {g["key"]: g["score"] for g in goals},
            "rule_reason": self.reason(ev, goals, prize, neg_labels, feedback_notes, primary),
        }

    def reason(self, ev: Dict[str, Any], goals: List[Dict], prize: bool, neg_labels: List[str],
               feedback_notes: List[str], primary: Optional[str] = None) -> str:
        parts: List[str] = []
        ranked = sorted([g for g in goals if g["score"] >= 0.6],
                        key=lambda g: (g["key"] != primary, -g["score"]))[:2]
        for g in ranked:
            ev_words = "、".join(g["evidence"][:3])
            if g["key"] == "hackathon":
                s = "黑客松/比赛"
                cash = (ev.get("prize_rule") or {}).get("cash") or []
                if cash:  # only real cash counts here; credits and subscription values do not
                    s += "，有" + cash_phrase(cash, (ev.get("prize_rule") or {}).get("pool"))
                elif prize:
                    s += "，有奖品"
                parts.append(s)
            elif g["key"] == "founders":
                parts.append("能接触创始人/创业者（%s）" % ev_words)
            elif g["key"] == "tech":
                parts.append("偏技术、可动手（%s）" % ev_words)
            else:
                parts.append("%s（%s）" % (g["label"], ev_words))
        if not parts:
            parts.append("和你的几个目标关联较弱")
        if neg_labels:
            parts.append("注意" + "、".join(neg_labels))
        parts.extend(feedback_notes)
        logistics = [ev["state_detail"].split("（")[0]]
        if isinstance(ev.get("tfl_minutes"), int):
            logistics.append("约 %d 分钟%s" % (ev["tfl_minutes"], "（AI 估计）" if ev.get("transit_estimated") else ""))
        return "；".join(parts) + "。" + "，".join(logistics) + "。"


def feedback_adjustment(ev: Dict[str, Any], feedback: Dict[str, Any], by_slug: Dict[str, Dict]) -> Tuple[float, List[str]]:
    """Lean towards calendars/hosts of liked events, away from disliked ones."""
    adj = 0.0
    notes: List[str] = []
    cal = (ev.get("calendar") or "").strip().lower()
    hosts = {h.lower() for h in ev.get("hosts") or []}

    def related(other: Dict) -> bool:
        if not other:
            return False
        ocal = (other.get("calendar") or "").strip().lower()
        ohosts = {h.lower() for h in other.get("hosts") or []}
        generic = {"", "personal"}
        return (cal and cal == ocal and cal not in generic) or bool(hosts & ohosts)

    liked = [by_slug.get(s) or v for s, v in (feedback.get("want") or {}).items() if s != ev["slug"]]
    disliked = [by_slug.get(s) or v for s, v in (feedback.get("no") or {}).items() if s != ev["slug"]]
    if any(related(o) for o in liked):
        adj += 0.5
        notes.append("和你标过「想去」的活动同一主办/系列")
    if any(related(o) for o in disliked):
        adj -= 0.5
        notes.append("和你标过「不感兴趣」的活动同一主办/系列")
    return adj, notes
