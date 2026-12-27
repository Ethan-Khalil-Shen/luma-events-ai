"""Configuration: defaults, JSONC loading (whole-line // comments), validation, paths."""

from __future__ import annotations

import copy
import json
import os
import platform
import re
from typing import Any, Dict, List, Optional

from .util import short_hash

DEFAULTS: Dict[str, Any] = {
    "sources": {
        "city_slug": "london",
        "topic_slug": "ai",
        "center": {"lat": 51.5074, "lon": -0.1278},
        "timezone": "Europe/London",
        "area_bbox": {"south": 51.28, "north": 51.70, "west": -0.52, "east": 0.34},
        "area_name_zh": "伦敦",
        "days_ahead": 14,
        "include_ongoing": True,
        "include_online": False,  # online-only events are left out by default
        "page_size": 50,
    },
    "travel": {
        "origin_label": "Central London, SW1A 1AA",
        "origin_short": "Central London",
        "tfl_from": "SW1A1AA",
        "max_minutes": 60,
        "too_late_buffer_minutes": 15,
        "tfl_app_key": "",
    },
    "picks": {
        "count": 5,
        "max_same_goal": 3,
        "also_worth": 10,
        "also_worth_min_stars": 3,
        "alternatives_per_pick": 2,
        "alternative_min_stars": 3,
        "available_times": [],
    },
    "audience": {
        "is_student": False,
        "schools": [],
        "women_events_ok": True,
    },
    "exclude_from_picks": {
        "paid": True,
        "unlock_code": True,
        "sold_out_no_waitlist": True,
        "waitlist": True,  # full, only the waitlist is open (2026-12-06)
        "women_only": True,
        "other_school_only": True,
        "students_only_if_not_student": True,
        "members_only": True,
        "executive_only": True,
        "invite_only": True,
        "over_travel_limit": True,
        "livestream_only": True,
        "low_ai_relevance": True,
        "too_late": True,
        "disliked": True,
        "outside_available_times": True,
    },
    "allow_in_also_worth": {
        "invite_only": True,
        "waitlist": True,
    },
    "goals": [
        {
            "key": "founders",
            "label": "认识创始人和创业者",
            "tag": "创业交流",
            "weight": 1.0,
            "strong": ["co-?founders?", "cofounders?", "founder matching", "find (a |your )?co-?founder",
                       "team formation", "demo day", "founders?"],
            "weak": ["start-?ups?", "entrepreneurs?", "pitch(es|ing)?", "accelerators?", "incubators?",
                     "investors?", "VCs?", "venture", "angels?", "builders?", "Y ?Combinator", "YC",
                     "Entrepreneurs First", "operators?", "scale-?ups?"],
        },
        {
            "key": "tech",
            "label": "动手的 AI 技术内容",
            "tag": "技术干货",
            "weight": 1.0,
            "strong": ["workshops?", "hands[- ]on", "deep[- ]dives?", "paper club", "paper reading",
                       "reading group", "technical", "engineers?", "engineering", "developers?", "devs",
                       "open[- ]source", "PyTorch", "in production", "evals?", "evaluations?",
                       "fine[- ]tun(e|ing)", "inference", "RAG", "MCP", "architectures?", "live coding",
                       "code[- ]along", "researchers?", "benchmarks?", "SDKs?"],
            "weak": ["build(ing|ers)?", "code", "coding", "Python", "demos?", "talks?", "meetups?", "agents?",
                     "LLMs?", "models?", "infra(structure)?", "GPUs?", "APIs?", "research"],
        },
        {
            "key": "hackathon",
            "label": "有奖金的黑客松",
            "tag": "黑客松",
            "weight": 1.0,
            "strong": ["hackathons?", "hack ?days?", "hack ?nights?", "game ?jam", "buildathon", "codeathon",
                       "datathon", "hack"],
            "weak": ["prizes?", "cash", "bount(y|ies)", "credits", "judg(es|ing)", "winners?", "awards?",
                     "compete", "competition", "challenge", "tracks?", "submissions?"],
        },
    ],
    "negative_signals": [
        {"label": "偏营销/销售", "patterns": ["marketing", "marketers?", "sales", "GTM", "go[- ]to[- ]market",
                                         "demand gen(eration)?", "SEO", "ABM", "brand(ing)?"]},
        {"label": "偏高管/企业采购", "patterns": ["executives?", "C-suite", "CFOs?", "CISOs?", "CIOs?", "procurement",
                                            "in-house legal", "general counsel"]},
        {"label": "偏政策/倡导", "patterns": ["policy", "policymakers?", "campaign(ing)?", "march", "protest",
                                         "canvass(ing)?", "advocacy", "PauseAI", "civil service"]},
        {"label": "偏派对/纯社交", "patterns": ["christmas party", "festive party", "party", "wine tasting",
                                          "book fair", "mixer", "happy hour"]},
        {"label": "偏招聘/求职", "patterns": ["recruit(ers|ing|ment)?", "hiring", "careers? fair", "job fair",
                                         "talent acquisition", "HR", "apprenticeships?"]},
        {"label": "偏身心健康", "patterns": ["yoga", "wellness", "run club", "meditation", "breathwork"]},
    ],
    "ai_relevance": {
        "extra_strong_terms": [],
        "ai_orgs": ["ElevenLabs", "Anthropic", "OpenAI", "DeepMind", "Google DeepMind", "Hugging Face",
                    "Mistral", "Cohere", "Synthesia", "Wayve", "PolyAI", "Speechmatics", "Stability AI",
                    "Encord", "LangChain", "LlamaIndex", "Weaviate", "Pinecone", "Pydantic", "Lovable",
                    "Replit", "Cognition", "Perplexity", "Robot Learning Collective"],
        "keep_low_relevance": True,
    },
    "http": {
        "user_agent": "Mozilla/5.0 (compatible; luma-digest/1.0)",
        "timeout_seconds": 40,
        "luma_listing_delay_seconds": 1.0,
        "luma_detail_delay_seconds": 2.0,
        "tfl_delay_seconds": 1.2,
        "max_rate_limit_wait_seconds": 300,
        "detail_max_age_hours": 72,
        "max_detail_fetches_per_run": 200,
    },
    "schedule": {
        "run_after": "17:45",
        "notify": True,
        "open_page_after_run": False,
    },
    "output": {
        "write_page_data": True,
        "write_html": True,
    },
    "ai": {  # the automatic AI step (ai_fill), added on 2026-12-05
        "enabled": True,
        "command": "",
        "model": "sonnet",
        "facts_per_call": 8,
        "judgement_per_call": 40,
        "max_calls_per_run": 6,
        "timeout_seconds": 480,
        "estimate_routes": True,
    },
}

KNOWN_TOP_KEYS = set(DEFAULTS.keys())


class ConfigError(Exception):
    pass


def strip_comment_lines(text: str) -> str:
    """Blank out whole-line // comments (keeping line numbers for error messages)."""
    out = []
    for line in text.splitlines():
        out.append("" if line.lstrip().startswith("//") else line)
    return "\n".join(out)


def deep_merge(base: Dict[str, Any], over: Dict[str, Any]) -> Dict[str, Any]:
    result = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = deep_merge(result[k], v)
        else:
            result[k] = copy.deepcopy(v)
    return result


def load_config(path: Optional[str]) -> Dict[str, Any]:
    user: Dict[str, Any] = {}
    if path:
        if not os.path.exists(path):
            raise ConfigError("找不到配置文件：%s" % path)
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
        try:
            user = json.loads(strip_comment_lines(raw))
        except json.JSONDecodeError as e:
            raise ConfigError("配置文件 %s 第 %d 行第 %d 列格式有误：%s（注意：注释只能单独占一行，以 // 开头；"
                              "最后一项后面不能有逗号）" % (path, e.lineno, e.colno, e.msg))
        if not isinstance(user, dict):
            raise ConfigError("配置文件顶层必须是 { ... } 对象")
    cfg = deep_merge(DEFAULTS, user)
    cfg["_warnings"] = validate(cfg, user)
    cfg["_path"] = path
    return cfg


def _num(cfg: Dict[str, Any], section: str, key: str, lo: float, hi: float, errors: List[str]) -> None:
    v = cfg.get(section, {}).get(key)
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not (lo <= v <= hi):
        errors.append("%s.%s 应该是 %g 到 %g 之间的数字，现在是 %r" % (section, key, lo, hi, v))


def validate(cfg: Dict[str, Any], user: Dict[str, Any]) -> List[str]:
    errors: List[str] = []
    warnings: List[str] = []
    for k in user:
        if k not in KNOWN_TOP_KEYS:
            warnings.append("配置里有不认识的项「%s」，已忽略（是不是拼错了？）" % k)
    _num(cfg, "sources", "days_ahead", 1, 60, errors)
    _num(cfg, "travel", "max_minutes", 5, 240, errors)
    _num(cfg, "picks", "count", 1, 20, errors)
    _num(cfg, "picks", "also_worth", 0, 50, errors)
    _num(cfg, "picks", "also_worth_min_stars", 1, 5, errors)
    _num(cfg, "http", "luma_detail_delay_seconds", 0.5, 30, errors)
    _num(cfg, "http", "max_detail_fetches_per_run", 0, 1000, errors)
    if not re.match(r"^\d{1,2}:\d{2}$", str(cfg["schedule"].get("run_after", ""))):
        errors.append("schedule.run_after 应写成 \"17:45\" 这样的格式")
    goals = cfg.get("goals")
    if not isinstance(goals, list) or not goals:
        errors.append("goals 至少要有一项")
    else:
        for g in goals:
            if not isinstance(g, dict) or not g.get("key") or not g.get("label"):
                errors.append("goals 里每一项都要有 key 和 label")
                continue
            for field in ("strong", "weak"):
                for p in g.get(field) or []:
                    try:
                        re.compile(p)
                    except re.error as e:
                        errors.append("goals[%s].%s 里的「%s」不是有效的匹配写法：%s" % (g["key"], field, p, e))
    for w in cfg["picks"].get("available_times") or []:
        if not isinstance(w, dict) or not re.match(r"^\d{1,2}:\d{2}$", str(w.get("from", ""))) \
                or not re.match(r"^\d{1,2}:\d{2}$", str(w.get("to", ""))):
            errors.append("picks.available_times 每项要写 days、from、to，例如 "
                          "{\"days\": [\"sat\", \"sun\"], \"from\": \"09:00\", \"to\": \"23:59\"}")
    s = cfg["audience"].get("is_student")
    if s not in (True, False, None):
        errors.append("audience.is_student 只能是 true、false 或 null")
    ai = cfg.get("ai")
    if not isinstance(ai, dict):
        errors.append("ai 应该是 { ... }")
    else:
        for key in ("enabled", "estimate_routes"):
            if not isinstance(ai.get(key), bool):
                errors.append("ai.%s 只能是 true 或 false" % key)
        for key in ("command", "model"):
            if not isinstance(ai.get(key), str):
                errors.append("ai.%s 应该是文字（加引号）" % key)
        if isinstance(ai.get("model"), str) and not ai["model"].strip():
            errors.append("ai.model 不能是空的，例如写 \"sonnet\"")
        _num(cfg, "ai", "facts_per_call", 1, 30, errors)
        _num(cfg, "ai", "judgement_per_call", 1, 100, errors)
        _num(cfg, "ai", "max_calls_per_run", 0, 30, errors)
        _num(cfg, "ai", "timeout_seconds", 30, 1800, errors)
    if errors:
        raise ConfigError("配置有误：\n- " + "\n- ".join(errors))
    return warnings


def prefs_hash(cfg: Dict[str, Any]) -> str:
    """Changes when anything that should change the judgement (stars/reasons) changes."""
    return short_hash({
        "goals": cfg["goals"],
        "negative": cfg["negative_signals"],
        "travel": cfg["travel"]["max_minutes"],
        "audience": cfg["audience"],
        "times": cfg["picks"]["available_times"],
    })


def preferences_text(cfg: Dict[str, Any]) -> str:
    goals = "；".join(g["label"] for g in cfg["goals"])
    times = cfg["picks"].get("available_times") or []
    when = "任何时间都行" if not times else "只看你设定的时段"
    # The audience is part of prefs_hash, so the AI that re-judges the stars has to see it too.
    aud = cfg.get("audience") or {}
    schools = [s for s in aud.get("schools") or [] if s]
    if aud.get("is_student") is True:
        who = ("你是 %s 的学生；" % schools[0]) if schools else "你是学生；"
    elif aud.get("is_student") is False:
        who = "你不是学生；"
    else:
        who = ""
    return "你的偏好：%s。%s从 %s 出发，公共交通不超过 %d 分钟；%s；每晚精选 %d 场，时间互不重叠。" % (
        goals, who, cfg["travel"]["origin_short"], cfg["travel"]["max_minutes"], when, cfg["picks"]["count"])


def default_home() -> str:
    env = os.environ.get("LUMA_DIGEST_HOME")
    if env:
        return os.path.abspath(os.path.expanduser(env))
    if platform.system() == "Darwin":
        return os.path.expanduser("~/Library/Application Support/LumaLondonAI")
    return os.path.expanduser("~/.luma-digest")


class Paths:
    """Where the program keeps its state and writes its outputs."""

    def __init__(self, home: str, config_path: Optional[str] = None):
        self.home = os.path.abspath(home)
        self.config = os.path.abspath(config_path) if config_path else os.path.join(self.home, "config.jsonc")
        self.state = os.path.join(self.home, "state")
        self.output = os.path.join(self.home, "output")
        self.logs = os.path.join(self.home, "logs")
        self.details = os.path.join(self.state, "cache", "details")
        self.transit = os.path.join(self.state, "cache", "transit.json")
        self.listing = os.path.join(self.state, "listing.json")
        self.enrichment = os.path.join(self.state, "enrichment.json")
        self.seen = os.path.join(self.state, "seen.json")
        self.feedback = os.path.join(self.state, "feedback.json")
        self.history = os.path.join(self.state, "history")
        self.lock = os.path.join(self.state, ".lock")
        self.digest = os.path.join(self.output, "digest.json")
        self.needs = os.path.join(self.output, "needs_enrichment.json")
        self.page_data = os.path.join(self.output, "page-data.json")
        self.html = os.path.join(self.output, "digest.html")
        self.tsx = os.path.join(self.output, "page.tsx")
