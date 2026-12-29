"""The automatic AI step (added on 2026-12-05).

Before, someone had to hand needs_enrichment.json to Kimi or Claude after each run. Now every online run
asks Claude itself, for each event, only what is missing:
  facts      the Chinese title, intro, agenda... (a new event, or its description changed)
  judgement  stars 1–5 and a reason for the current preferences
  route      a rough public-transport time when TfL gave none. The page marks it 「AI 估计」, and TfL's
             answer replaces it as soon as TfL gives one.

How it asks: the Claude Code command line (`claude -p`), signed in with the user's own Claude account, so
there is no API key to keep. Claude gets no tools (`--tools ""`): it only reads the text sent to it and
answers with JSON. Its answer goes through the same checks as a fill made by hand
(enrichment.validate_fill) before anything is stored, and only the groups that were missing are taken.
The user's own Claude Code hooks stay on, so his monitoring sees these calls too; to keep that quiet the
events go in as few calls as possible (usually one a day).

If Claude cannot be reached (not installed, signed out, usage limit, no network), the run goes on: the
page shows what there is, the run's warnings say what happened, and the next run asks again.

Retry (2026-12-06): on 12-05 at 17:51 one call hung for the whole 480 s, although the same call took 15 s
an hour later, and nothing showed where it stopped. Now a call that fails is tried once more after a
short pause, and that second try writes Claude Code's debug log into logs/. How long a call may take
also depends on the batch: a base for starting Claude Code plus time per event (see batch_timeout), so a
call for one or two events gives up after about two minutes instead of eight.

JSON (2026-12-06 22:05): at 21:58 that day both tries of one batch failed because Claude's answer was not
valid JSON ("Expecting ',' delimiter" around character 3,400–3,500: the sign of an English " left
unescaped inside a Chinese sentence). Each call now passes the answer's shape as `--json-schema`
(reply_schema): Claude Code checks the answer against it, has Claude fix an answer that does not fit,
and hands it back already parsed ("structured_output"), with every quote escaped. The shape is made for
each batch: every event answered, with the fields of the groups asked for it, under their own names and
types (the 22:08 check run left the stars out for one event that asked for Chinese text and stars; a probe
the same evening showed Claude Code enforcing such a per-event rule). A Claude Code too old to know the
option is asked again without it.
In that mode Claude wrote half-width punctuation in Chinese text (22:08: 69 「,」「:」「(」 next to Chinese
characters in 3 events, none in the 133 events before), so half-width , : ; ? ! and brackets next to Chinese
are turned full-width before an answer is stored (cjk_punctuation).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from .config import preferences_text, region_name, travel_enabled
from .enrichment import (ENGLISH_LEFT, FACT_FIELDS, FIELD_GUIDE, FIELD_GUIDE_NO_TRAVEL, JUDGEMENT_FIELDS,
                         PRODUCT_NAMES_ZH, REQUIRED_FACTS, EnrichmentStore, validate_fill)
from .extract import FORMS
from .registration import capacity_text

SOURCE = "Claude 自动"
CLAUDE_PLACES = ("~/.local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude",
                 "~/.claude/local/claude")
FACTS_DESC_LIMIT = 9000  # characters of the description sent when Chinese text is wanted
SHORT_DESC_LIMIT = 2500  # ... when only stars are wanted
ROUTE_MINUTES = (3, 240)
STOP_AFTER_FAILURES = 2  # batches failing one after another (each after its retry): stop asking for this run
RETRY_WAIT_SECONDS = 30  # pause before a failed call is tried once more
# How long one call may take: a base for starting Claude Code, plus time per event, never more than
# ai.timeout_seconds. Answers normally take 15–60 s per call (2026-12-05: 3 calls for 84 events, 106 s).
TIMEOUT_BASE_SECONDS = 90
TIMEOUT_PER_FACTS_EVENT = 45  # an event that needs Chinese text: a long answer
TIMEOUT_PER_SHORT_EVENT = 4  # an event that needs only stars and a reason, or a route

# call(prompt, timeout_seconds, debug, schema) -> Claude's answer; debug: also write Claude Code's debug log;
# schema: the answer's shape for this batch (reply_schema)
Call = Callable[[str, float, bool, Optional[Dict[str, Any]]], str]

# The fields Claude may write, with the types validate_fill takes. No other names: a field put under another
# name would be dropped without a word.
_TEXT: Dict[str, Any] = {"type": "string"}
_TEXTS: Dict[str, Any] = {"type": "array", "items": _TEXT}
FILL_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "title_zh": _TEXT, "guests": _TEXT,
        "format": {"type": "array", "items": {"type": "string", "enum": list(FORMS)}},
        "food": _TEXT, "detailed_intro_zh": _TEXT, "agenda": _TEXT, "speaker_backgrounds": _TEXTS,
        "sponsors_partners": _TEXT, "audience_zh": _TEXT, "registration_questions_zh": _TEXTS,
        "competition": {"type": "boolean"},
        "competition_detail": {"type": ["object", "null"], "additionalProperties": False,
                               "properties": {k: _TEXT for k in ("c", "t", "p", "m", "o")}},
        "recommendation_stars": {"type": "integer", "minimum": 1, "maximum": 5},
        "recommendation_reason": _TEXT,
    },
}
ROUTE_SCHEMA: Dict[str, Any] = {"type": "object", "additionalProperties": False, "required": ["minutes", "lines"],
                                "properties": {"minutes": {"type": "integer"}, "lines": _TEXT}}


def reply_schema(batch: List[Tuple[Dict[str, Any], List[str]]], travel: bool = True) -> Dict[str, Any]:
    """The answer's shape for one batch, passed as `--json-schema` (see the module docstring): every event of
    the batch answered, and for each the fields of the groups asked: title and intro for facts, stars and
    reason for judgement, a route when one was asked. What the fields say is checked afterwards by
    validate_fill, as before. Without travel (another region than London) an answer has no route at all."""
    ids = [ev["api_id"] for ev, _need in batch]
    rules = []
    for ev, need in batch:
        must = (list(REQUIRED_FACTS) if "facts" in need else []) + (
            list(JUDGEMENT_FIELDS) if "judgement" in need else [])
        then: Dict[str, Any] = {}
        if must:
            then["properties"] = {"fill": {"required": must}}
        if "route" in need:
            then["required"] = ["route"]
        if then:
            rules.append({"if": {"properties": {"api_id": {"const": ev["api_id"]}}, "required": ["api_id"]},
                          "then": then})
    item: Dict[str, Any] = {
        "type": "object",
        "required": ["api_id", "fill"],
        "properties": {"api_id": {"type": "string", "enum": ids} if ids else _TEXT,
                       "fill": FILL_SCHEMA, "route": ROUTE_SCHEMA},
    }
    if not travel:
        del item["properties"]["route"]
    if rules:
        item["allOf"] = rules
    return {"type": "object", "required": ["items"],
            "properties": {"items": {"type": "array", "minItems": len(batch), "items": item}}}


REPLY_SCHEMA = reply_schema([])  # the shape with no per-event rules (a call made without a batch)


# Half-width punctuation next to Chinese characters, turned full-width (see the module docstring). Chinese
# here also covers the CJK punctuation block and full-width forms, so 「」、。（） count as Chinese neighbours.
_CJK = "　-〿㐀-䶿一-鿿豈-﫿＀-￯"
_FULL = {",": "，", ":": "：", ";": "；", "?": "？", "!": "！"}
_PUNCT_NEXT_TO_CJK = re.compile(r"(?<=[%s])([,:;?!])[ \t]*|([,:;?!])[ \t]*(?=[%s])" % (_CJK, _CJK))
_CJK_CHAR = re.compile("[%s]" % _CJK)


def _full_brackets(s: str) -> str:
    """( ) → （ ） for a pair with Chinese inside or right outside it; spaces between it and Chinese go."""
    out = list(s)
    stack: List[int] = []
    for i, ch in enumerate(s):
        if ch == "(":
            stack.append(i)
        elif ch == ")" and stack:
            j = stack.pop()
            before = s[j - 1] if j > 0 else ""
            after = s[i + 1] if i + 1 < len(s) else ""
            if _CJK_CHAR.match(before or " ") or _CJK_CHAR.match(after or " ") or _CJK_CHAR.search(s[j + 1:i]):
                out[j], out[i] = "（", "）"
    text = "".join(out)
    text = re.sub(r"(?<=[%s])[ \t]+（" % _CJK, "（", text)
    return re.sub(r"）[ \t]+(?=[%s])" % _CJK, "）", text)


def cjk_punctuation(value: Any) -> Any:
    """Half-width , : ; ? ! and ( ) next to Chinese turned full-width, in a string or anything nested in
    lists and dicts. Times (18:00), links (https://), numbers (1,000) and English sentences stay as they are."""
    if isinstance(value, str):
        return _PUNCT_NEXT_TO_CJK.sub(lambda m: _FULL[m.group(1) or m.group(2)], _full_brackets(value))
    if isinstance(value, list):
        return [cjk_punctuation(v) for v in value]
    if isinstance(value, dict):
        return {k: cjk_punctuation(v) for k, v in value.items()}
    return value


class AIError(Exception):
    pass


def _short(text: Any, n: int = 300) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[:n] + "…"


# ---------------------------------------------------------------- talking to Claude

def find_claude(configured: str = "") -> Optional[str]:
    """The claude command: the one named in the config, else on PATH, else in the usual install places
    (a launchd job has a short PATH, so PATH alone is not enough)."""
    def ok(p: str) -> bool:
        return os.path.isfile(p) and os.access(p, os.X_OK)

    if configured:
        path = os.path.expanduser(configured)
        return path if ok(path) else None
    found = shutil.which("claude")
    if found:
        return found
    for place in CLAUDE_PLACES:
        path = os.path.expanduser(place)
        if ok(path):
            return path
    return None


def _as_text(out: Any) -> str:
    if isinstance(out, bytes):
        return out.decode("utf-8", "replace")
    return out or ""


def call_claude(command: str, prompt: str, model: str, timeout: float, cwd: Optional[str] = None,
                debug_file: Optional[str] = None, schema: Optional[Dict[str, Any]] = REPLY_SCHEMA) -> str:
    """One `claude -p` call with no tools; returns Claude's answer as text. debug_file: also write
    Claude Code's debug log there (the retry of a failed call does, to show where a hung call stops).
    schema: the shape the answer must have (`--json-schema`); the answer then comes from "structured_output",
    already checked and parsed, and is returned as JSON text. A Claude Code that does not know the option is
    asked again without it."""
    args = [command, "-p", "--model", model, "--tools", "", "--strict-mcp-config",
            "--no-session-persistence", "--output-format", "json"]
    if schema is not None:
        args += ["--json-schema", json.dumps(schema, separators=(",", ":"))]
    if debug_file:
        args += ["--debug-file", debug_file]
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join([os.path.dirname(command), "/opt/homebrew/bin", "/usr/local/bin",
                                   env.get("PATH") or "/usr/bin:/bin:/usr/sbin:/sbin"])
    try:
        r = subprocess.run(args, input=prompt, capture_output=True, text=True, timeout=timeout, cwd=cwd,
                           env=env)
    except subprocess.TimeoutExpired as e:
        said = _short(_as_text(e.stderr), 160)
        raise AIError("Claude 超过 %d 秒没有回答%s" % (timeout, "（它最后输出：%s）" % said if said else ""))
    except OSError as e:
        raise AIError("没法运行 %s：%s" % (command, e))
    out = (r.stdout or "").strip()
    try:
        wrapper = json.loads(out)
    except ValueError:
        wrapper = None
    if r.returncode != 0 and schema is not None and _no_schema_option(r):
        return call_claude(command, prompt, model, timeout, cwd, debug_file, schema=None)
    if r.returncode != 0 or not isinstance(wrapper, dict):
        detail = wrapper.get("result") if isinstance(wrapper, dict) else ((r.stderr or "").strip() or out)
        raise AIError("Claude 没有正常回答（退出码 %d）：%s" % (r.returncode, _short(detail)))
    if wrapper.get("is_error"):
        raise AIError("Claude 报错：%s" % _short(wrapper.get("result")))
    structured = wrapper.get("structured_output")
    if isinstance(structured, dict):
        return json.dumps(structured, ensure_ascii=False)
    return str(wrapper.get("result") or "")


def _no_schema_option(r: "subprocess.CompletedProcess[str]") -> bool:
    """Claude Code said it does not know --json-schema (a version older than 2.1)."""
    said = ((r.stderr or "") + (r.stdout or "")).lower()
    return "json-schema" in said and any(w in said for w in ("unknown", "unrecognized", "invalid option"))


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def parse_reply(text: str) -> List[Dict[str, Any]]:
    """The items of Claude's JSON answer (a Markdown fence or a sentence around it is tolerated)."""
    m = _FENCE.search(text or "")
    body = m.group(1) if m else (text or "")
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end <= start:
        raise AIError("Claude 的回答里没有 JSON：%s" % _short(text))
    try:
        doc = json.loads(body[start:end + 1])
    except ValueError as e:
        raise AIError("Claude 回答的 JSON 读不出来（%s）" % e)
    items = doc.get("items") if isinstance(doc, dict) else None
    if not isinstance(items, list):
        raise AIError("Claude 的回答里没有 items 列表")
    return [it for it in items if isinstance(it, dict)]


# ---------------------------------------------------------------- what to ask

def needed(ev: Dict[str, Any], cfg: Dict[str, Any]) -> List[str]:
    """The groups to ask Claude for this event."""
    need = [g for g in ("facts", "judgement") if g in (ev.get("needs") or [])]
    if ev.get("_route_need") and cfg["ai"].get("estimate_routes", True):
        need.append("route")
    return need


def postcode(code: str) -> str:
    """「SW1A1AA」 -> 「SW1A 1AA」."""
    c = re.sub(r"\s+", "", code or "").upper()
    return (c[:-3] + " " + c[-3:]) if len(c) > 4 else c


def prompt_item(ev: Dict[str, Any], need: List[str], store: EnrichmentStore) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "api_id": ev["api_id"],
        "need": need,
        "why": ev.get("needs_why") or [],
        "title_en": ev["title_en"],
        "when": "%s %s %s–%s" % (ev["date"], ev["weekday"], ev["start"], ev["end"]),
        "hosts": ev.get("hosts"),
        "calendar": ev.get("calendar"),
        "venue": ev.get("venue"),
        "transit": ev.get("transit"),
        "state_detail": ev.get("state_detail"),
        "audience_capacity": capacity_text(ev),
        "restrictions": [r["label"] for r in ev.get("restrictions") or []],
    }
    if item["transit"] == "":  # a region without journeys: nothing about them goes to Claude
        del item["transit"]
    if "facts" in need:
        item["registration_questions_en"] = [q["en"] + ("（必填）" if q["required"] else "（选填）")
                                             for q in ev.get("registration_questions") or []]
        item["competition_rule"] = ev.get("competition_rule")
    if "judgement" in need:
        item["rule_stars"] = ev.get("rule_stars")
        item["rule_reason"] = ev.get("rule_reason")
        title_zh = (store.get(ev["api_id"]).get("facts") or {}).get("title_zh")
        if title_zh:
            item["title_zh"] = title_zh
    if "route" in need:
        item["coordinates"] = "%.5f,%.5f" % (ev["lat"], ev["lon"])
        if ev.get("coords_approx"):
            item["coordinates_note"] = "私密场地，坐标只是大致区域"
    if "facts" in need or "judgement" in need:
        desc = ev.get("_description") or ""
        limit = FACTS_DESC_LIMIT if "facts" in need else SHORT_DESC_LIMIT
        item["description_en"] = desc if len(desc) <= limit else desc[:limit] + "…（已截断）"
    return item


def build_prompt(items: List[Dict[str, Any]], cfg: Dict[str, Any]) -> str:
    travel = travel_enabled(cfg)  # another region than London: not a word about journeys
    route = ["   - route：估算从邮编 %s 出发、坐公共交通、在活动开始时到达活动地点的门到门时间，写成 "
             "route = {\"minutes\": 整数分钟, \"lines\": \"主要线路，例如 Central line → Victoria line\"}。"
             "这是你凭对伦敦交通的了解给的估计，页面会标「AI 估计」。" % postcode(cfg["travel"]["tfl_from"])] if travel else []
    return "\n".join([
        "你在帮一位住在%s的用户整理 AI 活动。下面 items 里每一项是一场活动，need 是要你补写的内容。" % region_name(cfg),
        "",
        "规则：",
        "1. 只写 need 里列出的组：",
        "   - facts：按 field_guide 写这些字段：" + "、".join(FACT_FIELDS) + "；",
        "   - judgement：按 preferences 写 recommendation_stars（整数 1–5）和 recommendation_reason"
        + ("；" if travel else "。"),
        *route,
        "2. facts 只根据 description_en 和给出的信息写，不编造；描述里没有的写「未注明」。",
        "3. 「产品名」规则：" + PRODUCT_NAMES_ZH,
        "4. 推荐理由是你的判断：结合偏好、报名状态（state_detail）"
        + ("、限制（restrictions）和路程；" if travel else "和限制（restrictions）；") +
        "rule_stars、rule_reason 是关键词规则的初评，只供参考。"
        "理由里不要写会变的数字，比如剩几个名额、已报名多少人（「剩 18 个名额」这类）：页面另外显示实时名额，"
        "写进理由的数字过几天就不对了。报名方面只写方式，如「需审核」「已满只能候补」。",
        "5. 只输出一个 JSON 对象，不要解释，不要 Markdown 代码块：",
        '   {"items": [{"api_id": "…", "fill": {…}%s}]}' % (', "route": {"minutes": 35, "lines": "…"}' if travel else ""),
        "   每一项都要回答。fill 里只放 need 要求的 facts / judgement 字段"
        + ("；need 里没有 route 的不写 route。" if travel else "。"),
        "   中文内容里的标点用全角（，：；？！（）），要用引号时用「」，不要用英文双引号。",
        "",
        "preferences: " + preferences_text(cfg),
        "field_guide: " + json.dumps(FIELD_GUIDE if travel else FIELD_GUIDE_NO_TRAVEL, ensure_ascii=False),
        "items: " + json.dumps(items, ensure_ascii=False),
    ])


def _chunks(seq: List[Any], size: int) -> List[List[Any]]:
    size = max(1, int(size))
    return [seq[i:i + size] for i in range(0, len(seq), size)]


def _int(v: Any) -> Optional[int]:
    if isinstance(v, bool):
        return None
    try:
        return int(round(float(v)))
    except (TypeError, ValueError):
        return None


def batch_timeout(batch: List[Tuple[Dict[str, Any], List[str]]], ai: Dict[str, Any]) -> int:
    """Seconds one call for this batch may take: TIMEOUT_BASE_SECONDS plus time per event, never more
    than ai.timeout_seconds (one event: 135 s; 8 events with Chinese text: 450 s; 40 star-only: 250 s)."""
    need = TIMEOUT_BASE_SECONDS + sum(TIMEOUT_PER_FACTS_EVENT if "facts" in nd else TIMEOUT_PER_SHORT_EVENT
                                      for _ev, nd in batch)
    return int(min(float(ai["timeout_seconds"]), need))


# ---------------------------------------------------------------- one run

def new_report() -> Dict[str, Any]:
    """calls: every time Claude was run, retries included; retries: of those, second tries;
    failed_calls: batches that failed even after their retry; left: events not asked this run;
    rejected: parts of an answer not taken; flagged: competition details kept but asked again (English left)."""
    return {"asked": 0, "calls": 0, "retries": 0, "failed_calls": 0, "events": 0, "facts": 0, "judgement": 0,
            "routes": 0, "left": 0, "rejected": 0, "flagged": 0, "seconds": 0.0, "warnings": [], "notes": []}


def merge_item(store: EnrichmentStore, ev: Dict[str, Any], need: List[str], item: Dict[str, Any], prefs: str,
               now: dt.datetime, report: Dict[str, Any]) -> None:
    """Store what Claude wrote for one event: only the groups that were asked, checked like a hand fill."""
    fill = item.get("fill") if isinstance(item.get("fill"), dict) else {}
    allowed = set(FACT_FIELDS if "facts" in need else []) | set(JUDGEMENT_FIELDS if "judgement" in need else [])
    dropped = sorted(k for k in fill if k not in allowed)
    if dropped:
        report["notes"].append("%s：没要求的字段 %s 没有采用" % (ev["slug"], "、".join(dropped)))
    fill = {k: cjk_punctuation(v) for k, v in fill.items() if k in allowed}
    did = False
    if fill:
        clean, _ = validate_fill(fill)  # what store.merge will keep
        for w in store.merge(ev["api_id"], fill, SOURCE, ev.get("description_hash"), prefs, now, ev.get("state")):
            report["notes"].append("%s：%s" % (ev["slug"], w))
            report["flagged" if w.startswith(ENGLISH_LEFT) else "rejected"] += 1
        if any(k in FACT_FIELDS for k in clean):
            report["facts"] += 1
            did = True
        if "recommendation_stars" in clean:
            report["judgement"] += 1
            did = True
    if "route" in need:
        r = item.get("route")
        minutes = _int(r.get("minutes")) if isinstance(r, dict) else None
        if minutes is not None and ROUTE_MINUTES[0] <= minutes <= ROUTE_MINUTES[1]:
            lines = _short(r.get("lines"), 100)
            store.set_route(ev["api_id"], ev["_route_need"], minutes, lines, SOURCE, now)
            report["routes"] += 1
            did = True
        else:
            report["notes"].append("%s：路程估计不合格（%s），没有采用" % (ev["slug"], _short(r, 80)))
            report["rejected"] += 1
    if did:
        report["events"] += 1


def _ask(call: Call, prompt: str, timeout: int, n: int, report: Dict[str, Any], log: Callable[[str], None],
         sleep: Callable[[float], None], schema: Optional[Dict[str, Any]] = None
         ) -> Tuple[Optional[List[Dict[str, Any]]], List[AIError]]:
    """One batch: a call, and if it fails, one more after RETRY_WAIT_SECONDS with the debug log on.
    Returns (Claude's items or None, the errors met)."""
    errors: List[AIError] = []
    for attempt in (1, 2):
        if attempt == 2:
            log("  AI 补写第 %d 批没成功：%s；%d 秒后重试一次" % (n, errors[0], RETRY_WAIT_SECONDS))
            sleep(RETRY_WAIT_SECONDS)
            report["retries"] += 1
        report["calls"] += 1
        try:
            return parse_reply(call(prompt, timeout, attempt == 2, schema)), errors
        except AIError as e:
            errors.append(e)
    return None, errors


def fill_events(events: List[Dict[str, Any]], cfg: Dict[str, Any], store: EnrichmentStore, now: dt.datetime,
                prefs: str, call: Call, log: Callable[[str], None] = print,
                sleep: Callable[[float], None] = time.sleep) -> Dict[str, Any]:
    """Ask Claude, in few calls, for what these events are missing, and store the answers."""
    ai = cfg["ai"]
    report = new_report()
    t0 = time.monotonic()
    plan: List[Tuple[Dict[str, Any], List[str]]] = [(ev, needed(ev, cfg)) for ev in events]
    plan = sorted([p for p in plan if p[1]], key=lambda p: p[0]["start_iso"])
    report["asked"] = len(plan)
    if not plan:
        return report
    heavy = [p for p in plan if "facts" in p[1]]  # Chinese text wanted: long answers, small batches
    light = [p for p in plan if "facts" not in p[1]]
    batches = _chunks(heavy, ai["facts_per_call"]) + _chunks(light, ai["judgement_per_call"])
    limit = int(ai["max_calls_per_run"])
    over_limit = stopped = 0  # events left for the next run: beyond the call limit / after failures
    if len(batches) > limit:
        over_limit = sum(len(b) for b in batches[limit:])
        batches = batches[:limit]
    failures_in_a_row = 0
    for n, batch in enumerate(batches, 1):
        by_id = {ev["api_id"]: (ev, need) for ev, need in batch}
        prompt = build_prompt([prompt_item(ev, need, store) for ev, need in batch], cfg)
        items, errors = _ask(call, prompt, batch_timeout(batch, ai), n, report, log, sleep,
                             reply_schema(batch, travel_enabled(cfg)))
        if items is None:
            report["failed_calls"] += 1
            failures_in_a_row += 1
            first, second = str(errors[0]), str(errors[-1])
            why = first if first == second else "第一次 %s；第二次 %s" % (first, second)
            msg = "AI 补写第 %d 批（%d 场）没成功（重试一次也不行）：%s" % (n, len(batch), why)
            report["warnings"].append(msg + "；这些场次下次运行再补")
            log("  " + msg)
            if failures_in_a_row >= STOP_AFTER_FAILURES:
                stopped = sum(len(b) for b in batches[n:])
                break
            continue
        if errors:
            report["notes"].append("第 %d 批第一次没成功（%s），重试成功" % (n, errors[0]))
        failures_in_a_row = 0
        answered = set()
        for it in items:
            aid = it.get("api_id")
            if aid in by_id and aid not in answered:
                answered.add(aid)
                merge_item(store, by_id[aid][0], by_id[aid][1], it, prefs, now, report)
        if len(answered) < len(by_id):
            report["notes"].append("第 %d 批有 %d 场 Claude 没有回答，下次运行再补" % (n, len(by_id) - len(answered)))
    report["seconds"] = round(time.monotonic() - t0, 1)
    report["left"] = over_limit + stopped
    if stopped:
        report["warnings"].append("AI 补写连续 %d 批没成功，这次不再问 Claude，还有 %d 场下次运行再补"
                                  % (failures_in_a_row, stopped))
    if over_limit:
        report["warnings"].append("AI 补写这次最多交给 Claude %d 批，还有 %d 场下次运行再补" % (limit, over_limit))
    if report["rejected"]:
        report["warnings"].append("AI 补写有 %d 处内容不合格，没有采用（详见日志）" % report["rejected"])
    if report["flagged"]:
        report["warnings"].append("AI 补写有 %d 场的比赛信息里还有英文原句：先保存了，下次运行再请 Claude 改成中文（详见日志）"
                                  % report["flagged"])
    for note in report["notes"]:
        log("  AI 补写：" + note)
    return report


def summary(report: Optional[Dict[str, Any]]) -> Optional[str]:
    if not report or not report.get("asked"):
        return None
    done = []
    for key, label in (("facts", "中文"), ("judgement", "星级"), ("routes", "路程估计")):
        if report.get(key):
            done.append("%s %d 场" % (label, report[key]))
    retried = ("（其中重试 %d 次）" % report["retries"]) if report.get("retries") else ""
    return "AI 补写（Claude）：%d 场要补，补好 %d 场（%s），调用 %d 次%s，用时 %d 秒" % (
        report["asked"], report["events"], "、".join(done) or "没有", report["calls"], retried,
        int(report["seconds"]))


def debug_file_path(logs_dir: str, now: Optional[dt.datetime] = None) -> str:
    """A new file in logs/ for Claude Code's debug log, named by the time (logs/claude_debug_20261206_175130.txt);
    never one that is already there, so a run never writes over an earlier log."""
    os.makedirs(logs_dir, exist_ok=True)
    stem = os.path.join(logs_dir, "claude_debug_" + (now or dt.datetime.now()).strftime("%Y%m%d_%H%M%S"))
    path, n = stem + ".txt", 2
    while os.path.exists(path):
        path, n = "%s_%d.txt" % (stem, n), n + 1
    return path


def make_runner(cfg: Dict[str, Any], log: Callable[[str], None] = print, cwd: Optional[str] = None,
                logs_dir: Optional[str] = None) -> Optional[Callable[..., Dict[str, Any]]]:
    """What pipeline.run calls in the AI step, or None when the step is switched off in the config.
    logs_dir: where a retried call writes Claude Code's debug log (none written when not given)."""
    ai = cfg.get("ai") or {}
    if not ai.get("enabled"):
        return None
    command = find_claude(ai.get("command") or "")

    def runner(events: List[Dict[str, Any]], store: EnrichmentStore, now: dt.datetime, prefs: str
               ) -> Dict[str, Any]:
        if not command:
            report = new_report()
            report["asked"] = sum(1 for ev in events if needed(ev, cfg))
            report["warnings"].append("AI 自动补写开着，但这台电脑上找不到 claude 命令（Claude Code），这次没补；"
                                      "可以在 config.jsonc 的 ai.command 写上它的完整路径")
            return report

        def call(prompt: str, timeout: float, debug: bool = False, schema: Optional[Dict[str, Any]] = None) -> str:
            debug_file = debug_file_path(logs_dir) if debug and logs_dir else None
            if debug_file:
                log("  这次重试记下 Claude Code 的调试日志：%s" % debug_file)
            return call_claude(command, prompt, ai["model"], timeout, cwd, debug_file,
                               REPLY_SCHEMA if schema is None else schema)

        return fill_events(events, cfg, store, now, prefs, call, log)

    return runner
