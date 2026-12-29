"""Configuration: defaults, JSONC loading (whole-line // comments), validation, paths."""

from __future__ import annotations

import copy
import json
import os
import platform
import re
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from .util import short_hash

DEFAULTS: Dict[str, Any] = {
    "region": {  # how the region is shown and where events without coordinates belong. London's: see load_config
        "display_name_zh": "伦敦",
        "city_names": ["london", "city of london"],
        "country_code": "GB",
    },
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
    if not is_london(cfg):
        # This section's defaults are London's and no other region's: there it holds just what the user wrote, which
        # counts as written ("GB" and null too). region_name and city_rule know how to do without the rest.
        cfg["region"] = user.get("region", {})
    cfg["_warnings"] = validate(cfg, user)
    cfg["_path"] = path
    return cfg


# ---------------------------------------------------------------- region

def city_slug(cfg: Dict[str, Any]) -> str:
    return str(cfg["sources"].get("city_slug") or "").strip().lower()


def is_london(cfg: Dict[str, Any]) -> bool:
    """Whether the region is London: sources.city_slug alone decides, because it is what gets fetched."""
    return city_slug(cfg) == DEFAULTS["sources"]["city_slug"]


def travel_enabled(cfg: Dict[str, Any]) -> bool:
    """Journey times come from TfL, which only knows London: in any other region none is looked up,
    estimated or shown, and no event is left out because of its journey."""
    return is_london(cfg)


def area_name(cfg: Dict[str, Any]) -> Optional[str]:
    """The area's name in venue lines: sources.area_name_zh (another region's own name if that is still 伦敦)."""
    name = cfg["sources"].get("area_name_zh")
    if is_london(cfg) or (name and name != DEFAULTS["sources"]["area_name_zh"]):
        return name
    return cfg["region"].get("display_name_zh") or city_slug(cfg)


def region_name(cfg: Dict[str, Any]) -> str:
    """The region's name in titles, notifications and the AI prompt: region.display_name_zh, else
    sources.area_name_zh (all that older configs have), else the slug."""
    return cfg["region"].get("display_name_zh") or area_name(cfg)


def country_code(cfg: Dict[str, Any]) -> Optional[str]:
    """region.country_code in capitals, or None: any country."""
    return (cfg["region"].get("country_code") or "").strip().upper() or None


def city_rule(cfg: Dict[str, Any]) -> Optional[Tuple[List[str], Optional[str]]]:
    """How an event without coordinates is placed: (city names in lower case, country code or None = any).
    None: another region without region.city_names, so such an event cannot be placed."""
    names = cfg["region"].get("city_names")
    if not names and not is_london(cfg):
        return None
    return [n.strip().lower() for n in names], country_code(cfg)


def region_key(cfg: Dict[str, Any]) -> Dict[str, str]:
    """What tells one region's listing from another's; kept with the listing in state/listing.json."""
    return {"city_slug": city_slug(cfg), "timezone": cfg["sources"]["timezone"]}


def recorded_region(digest: Dict[str, Any]) -> Tuple[str, bool]:
    """(region name, whether journeys are shown) of a saved digest.json, whatever the config says now. Without
    the fields it is London's, like every digest written before there were other regions."""
    return (digest.get("region_display_name") or DEFAULTS["region"]["display_name_zh"],
            digest.get("travel_enabled") is not False)


def region_warnings(cfg: Dict[str, Any]) -> List[str]:
    """Settings that point at two regions at once: only half of a change of region was made."""
    if is_london(cfg):
        name, zone = region_name(cfg), cfg["sources"]["timezone"]
        other = [] if "伦敦" in name or "london" in name.lower() else ["region.display_name_zh 是「%s」" % name]
        if zone != DEFAULTS["sources"]["timezone"]:
            other.append("sources.timezone 是 %s" % zone)
        if not other:
            return []
        return ["%s，但 sources.city_slug 还是 london，抓的仍是伦敦的活动；要换地区，请把 sources.city_slug 和其他城市参数"
                "一起改（见使用说明「切换地区」）" % "，".join(other)]

    def still_london(key: str) -> bool:
        mine, london = cfg["sources"].get(key), DEFAULTS["sources"][key]
        if isinstance(mine, dict) and isinstance(london, dict):  # one missing number is filled in with London's
            return any(mine.get(k) == v for k, v in london.items())
        return mine == london

    left = ["sources." + k for k in ("center", "timezone", "area_bbox", "area_name_zh")
            if still_london(k) and not (k == "timezone" and country_code(cfg) == "GB")]  # all of the UK has one time
    left += ["region." + k for k in ("display_name_zh", "city_names") if cfg["region"].get(k) == DEFAULTS["region"][k]]
    if not left:
        return []
    return ["地区已经不是伦敦（sources.city_slug 是 %s），但 %s 还是伦敦的值，请一起改（见使用说明「切换地区」）"
            % (city_slug(cfg), "、".join(left))]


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
    region = cfg.get("region")
    if not isinstance(region, dict):
        errors.append("region 应该是 { ... }")
    else:
        name, names, country = (region.get(k) for k in ("display_name_zh", "city_names", "country_code"))
        if "display_name_zh" in region and (not isinstance(name, str) or not name.strip()):
            errors.append("region.display_name_zh 应该是文字，例如 \"旧金山\"")
        if "city_names" in region and (not isinstance(names, list) or not all(isinstance(n, str) for n in names)):
            errors.append("region.city_names 应该是城市英文名的列表，例如 [\"san francisco\"]")
        if country is not None and not isinstance(country, str):
            errors.append("region.country_code 应该是两个字母的国家代码，例如 \"US\"，或 null")
    if not isinstance(cfg["sources"].get("city_slug"), str) or not cfg["sources"]["city_slug"].strip():
        errors.append("sources.city_slug 应该是 Luma 的城市 slug，例如 \"london\"、\"sf\"")
    try:
        ZoneInfo(cfg["sources"].get("timezone"))
    except (KeyError, ValueError, TypeError, OSError):  # ZoneInfoNotFoundError is a KeyError
        errors.append("sources.timezone 应该是时区名，例如 \"America/Los_Angeles\"，现在是 %r"
                      % (cfg["sources"].get("timezone"),))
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
    return warnings + region_warnings(cfg)


def prefs_hash(cfg: Dict[str, Any]) -> str:
    """Changes when anything that should change the judgement (stars/reasons) changes. In another region than
    London that is the region instead of the travel limit; London's hash stays what it always was."""
    judged_by = {
        "goals": cfg["goals"],
        "negative": cfg["negative_signals"],
        "audience": cfg["audience"],
        "times": cfg["picks"]["available_times"],
    }
    if travel_enabled(cfg):
        judged_by["travel"] = cfg["travel"]["max_minutes"]
    else:
        judged_by["region"] = [city_slug(cfg), region_name(cfg)]
    return short_hash(judged_by)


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
    journey = "从 %s 出发，公共交通不超过 %d 分钟；" % (
        cfg["travel"]["origin_short"], cfg["travel"]["max_minutes"]) if travel_enabled(cfg) else ""
    return "你的偏好：%s。%s%s%s；每晚精选 %d 场，时间互不重叠。" % (goals, who, journey, when, cfg["picks"]["count"])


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
