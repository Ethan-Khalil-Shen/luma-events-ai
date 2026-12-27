"""AI relevance: how much an event is actually about AI.

Being in Luma's "ai" category alone is a weak signal (about a third of events got in that way
before, some only mentioning AI once). We score the title, the hosts/calendar and how often
the description uses AI terms, then sort events into high / medium / low; events outside the
category with few mentions are not AI events at all ("none").

Short acronyms are matched case-sensitively so that "MAIN", "SAID", "Thai", "500 ml" or
"HTML" do not count, while "AI", "OpenAI", "GenAI", "PyAI", "AIs" and "AI/ML" do.
"""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Pattern, Tuple

CS = 0
CI = re.IGNORECASE

# (label, pattern, flags). Case-sensitive acronyms use custom boundaries.
STRONG_TERMS: List[Tuple[str, str, int]] = [
    ("AI", r"(?<![A-Z0-9])AI(?![A-Z0-9])", CS),
    ("A.I.", r"(?<![A-Za-z0-9])A\.I\.", CS),
    ("AGI", r"(?<![A-Za-z0-9])AGI(?![A-Za-z0-9])", CS),
    ("LLM", r"(?<![A-Z0-9])LLM", CS),
    ("ML", r"(?<![A-Za-z0-9])ML(?:Ops)?(?![A-Za-z0-9])", CS),
    ("GPT", r"(?<![A-Z0-9])GPT", CS),
    ("NLP", r"(?<![A-Za-z0-9])NLP(?![A-Za-z0-9])", CS),
    ("RAG", r"(?<![A-Za-z0-9])RAG(?![A-Za-z0-9])", CS),
    ("MCP", r"(?<![A-Za-z0-9])MCP(?![A-Za-z0-9])", CS),
    ("VLA/VLM", r"(?<![A-Za-z0-9])VL[AM]s?(?![A-Za-z0-9])", CS),
    ("Claude", r"(?<![A-Za-z])Claude(?![a-z])", CS),
    ("artificial intelligence", r"artificial intelligence", CI),
    ("machine learning", r"machine[- ]learning", CI),
    ("deep learning", r"deep[- ]learning", CI),
    ("reinforcement learning", r"reinforcement[- ]learning", CI),
    ("robot learning", r"robot(ic)?[- ]learning", CI),
    ("neural network", r"neural[- ]net(work)?s?", CI),
    ("computer vision", r"computer[- ]vision", CI),
    ("language model", r"(large |small |foundation )?language models?", CI),
    ("foundation model", r"foundation models?", CI),
    ("generative", r"generative (ai|models?|media|video|design)", CI),
    ("diffusion model", r"diffusion models?", CI),
    ("agentic", r"agentic|multi-agent|ai agents?", CI),
    ("data science", r"data scien(ce|tists?)", CI),
    ("prompt", r"prompt(ing| engineering)", CI),
    ("vibe coding", r"vibe[- ]?cod(e|ing|ers?)", CI),
    ("fine-tuning", r"fine[- ]?tun(e|ed|ing)", CI),
    ("embeddings", r"embeddings|vector (database|db|search)|semantic search", CI),
    ("speech AI", r"speech recognition|text[- ]to[- ](speech|image|video)|voice agents?", CI),
    ("chatbot", r"chat ?bots?|ChatGPT|copilots?", CI),
    ("interpretability", r"interpretability|superintelligen(ce|t)|ai safety|ai alignment", CI),
    ("AI company", r"OpenAI|Anthropic|DeepMind|Hugging ?Face|PyTorch|TensorFlow|Mistral AI|ElevenLabs", CI),
]

WEAK_TERMS: List[Tuple[str, str, int]] = [
    ("agents", r"(?<![A-Za-z0-9])agents?(?![A-Za-z0-9])", CI),
    ("robots", r"(?<![A-Za-z0-9])robot(s|ics)?(?![A-Za-z0-9])", CI),
    ("automation", r"(?<![A-Za-z0-9])automat(ion|e|ed|ing)(?![A-Za-z0-9])", CI),
    ("inference", r"(?<![A-Za-z0-9])inference(?![A-Za-z0-9])", CI),
    ("GPU", r"(?<![A-Za-z0-9])GPUs?(?![A-Za-z0-9])", CS),
    ("models", r"(?<![A-Za-z0-9])(transformers?|models?)(?![A-Za-z0-9])", CI),
    # product names in any case ("gemini", "LLAMA"), whole words only ("Llama 3" yes, "llamas" no)
    ("Gemini/Llama", r"(?<![A-Za-z0-9])(Gemini|Llama|Grok|Copilot)(?![A-Za-z0-9])", CI),
    ("algorithms", r"(?<![A-Za-z0-9])algorithm(s|ic)?(?![A-Za-z0-9])", CI),
    ("autonomous", r"(?<![A-Za-z0-9])autonomous(?![A-Za-z0-9])", CI),
]


def _compile(terms: Iterable[Tuple[str, str, int]]) -> List[Tuple[str, Pattern[str]]]:
    return [(label, re.compile(p, flags)) for label, p, flags in terms]


_STRONG = _compile(STRONG_TERMS)
_WEAK = _compile(WEAK_TERMS)


def _extra(cfg: Dict) -> List[Tuple[str, Pattern[str]]]:
    out = []
    for p in (cfg.get("ai_relevance") or {}).get("extra_strong_terms") or []:
        out.append((p, re.compile(r"(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])" % p, re.IGNORECASE)))
    return out


def find_terms(text: str, patterns: List[Tuple[str, Pattern[str]]]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    if not text:
        return counts
    for label, rx in patterns:
        n = len(rx.findall(text))
        if n:
            counts[label] = counts.get(label, 0) + n
    return counts


def org_match(names: Iterable[str], orgs: Iterable[str]) -> List[str]:
    hits = []
    low_orgs = [(o, o.lower()) for o in orgs if o]
    for name in names:
        n = (name or "").strip().lower()
        if not n:
            continue
        for o, lo in low_orgs:
            if n == lo or n.startswith(lo + " ") or n.endswith(" " + lo) or (" %s " % lo) in (" %s " % n):
                hits.append(o)
    return sorted(set(hits))


def assess(cfg: Dict, title: str, hosts: List[str], calendar: str, description: str,
           in_ai_category: bool, have_description: bool) -> Dict:
    strong = _STRONG + _extra(cfg)
    title_hits = find_terms(title, strong)
    meta_text = " | ".join([calendar or ""] + list(hosts or []))
    meta_hits = find_terms(meta_text, strong)
    orgs = org_match([calendar] + list(hosts or []), (cfg.get("ai_relevance") or {}).get("ai_orgs") or [])
    desc_hits = find_terms(description, strong)
    weak_hits = find_terms(title + "\n" + description, _WEAK)
    desc_strong = sum(desc_hits.values())
    desc_weak = sum(weak_hits.values())

    score = 0.0
    score += 4.0 if title_hits else 0.0
    score += 2.0 if (meta_hits or orgs) else 0.0
    score += min(desc_strong, 6)
    score += 0.5 * min(desc_weak, 4)
    score += 1.5 if in_ai_category else 0.0

    if title_hits or meta_hits or orgs or desc_strong >= 4:
        tier = "high"
    elif score >= 3.0:
        tier = "medium"
    elif in_ai_category:
        tier = "low"
    else:
        tier = "none"
    provisional = False
    if not have_description and tier in ("low", "none") and in_ai_category:
        # No detail yet: give the category the benefit of the doubt until the detail arrives.
        tier, provisional = "medium", True

    evidence: List[str] = []
    if title_hits:
        evidence.append("标题：" + "、".join(sorted(title_hits)))
    if meta_hits or orgs:
        evidence.append("主办/日历：" + "、".join(sorted(set(list(meta_hits) + orgs))))
    if desc_strong:
        top = sorted(desc_hits.items(), key=lambda kv: -kv[1])[:4]
        evidence.append("描述提到 %d 次（%s）" % (desc_strong, "、".join("%s×%d" % kv for kv in top)))
    if in_ai_category:
        evidence.append("在 Luma 的 AI 分类里")
    if provisional:
        evidence.append("暂无详情，先按分类收录")
    return {
        "tier": tier,
        "score": round(score, 2),
        "provisional": provisional,
        "title_hits": sorted(title_hits),
        "meta_hits": sorted(set(list(meta_hits) + orgs)),
        "desc_strong": desc_strong,
        "desc_weak": desc_weak,
        "in_ai_category": in_ai_category,
        "evidence": evidence,
    }


TIER_ZH = {"high": "高", "medium": "中", "low": "低", "none": "无"}
