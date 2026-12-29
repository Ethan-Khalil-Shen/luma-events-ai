"""Command line: python3 -m luma_digest [--home DIR] [--config FILE] <command> ..."""

from __future__ import annotations

import argparse
import datetime as dt
import glob
import os
import platform
import subprocess
import sys
import traceback
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from . import __version__, ai_fill, feedback as feedback_mod, output, pipeline
from .config import (ConfigError, Paths, default_home, is_london, load_config, prefs_hash, recorded_region,
                     region_name)
from .enrichment import EnrichmentStore, description_hash, import_legacy_daily
from .http import Http
from .luma import description_text
from .util import iso, parse_iso, read_json, write_json, write_text

PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(PACKAGE_DIR)
LAUNCH_LABEL = "local.luma-london-ai"
LAUNCH_AGENT = os.path.join(os.path.expanduser(os.environ.get("LUMA_LAUNCH_AGENTS_DIR") or "~/Library/LaunchAgents"),
                            LAUNCH_LABEL + ".plist")


def log(msg: str) -> None:
    print("[%s] %s" % (dt.datetime.now().strftime("%H:%M:%S"), msg), flush=True)


def resolve(args: argparse.Namespace) -> Tuple[Paths, Dict[str, Any]]:
    home = os.path.abspath(os.path.expanduser(args.home)) if args.home else default_home()
    cfg_path = args.config
    if not cfg_path:
        candidates = [os.path.join(home, "config.jsonc"), os.path.join(PROJECT_DIR, "config.jsonc")]
        cfg_path = next((c for c in candidates if os.path.exists(c)), None)
    paths = Paths(home, cfg_path)
    cfg = load_config(cfg_path)
    return paths, cfg


def make_http(cfg: Dict[str, Any]) -> Http:
    h = cfg["http"]
    return Http(h["user_agent"], timeout=h["timeout_seconds"], max_rate_limit_wait=h["max_rate_limit_wait_seconds"],
                log=log)


def ai_todo_text(c: Dict[str, Any]) -> str:
    """What is left for the AI step, facts and judgement counted separately."""
    facts, judgement = c.get("needs_facts", 0), c.get("needs_judgement", 0)
    if not facts and not judgement:
        return "AI 内容都是最新的"
    bits = []
    if facts:
        bits.append("%d 场的中文内容要补写或更新" % facts)
    if judgement:
        bits.append("%d 场的星级还是规则初评" % judgement)
    return "待 AI 补充：" + "，".join(bits) + "（见 needs_enrichment.json）"


def summary_lines(res: Dict[str, Any]) -> List[str]:
    c = res["counts"]
    d = res["digest"]
    lines = ["完成：%d 场 AI 活动（新增 %d），精选 %d 场，其他值得考虑 %d 场。%s。" % (
        c["events"], c["new"], c["picks"], c["also_worth"], ai_todo_text(c))]
    by = {e["slug"]: e for e in d["events"]}
    for i, p in enumerate(d["picks"], 1):
        e = by[p["slug"]]
        lines.append("  精选%d ★%d %s %s %s｜%s｜%s" % (i, e["recommendation_stars"], e["date"][5:], e["weekday"],
                                                  e["start"], e["title_zh"] or e["title_en"], e["state"]))
    ai_line = ai_fill.summary(res.get("ai"))
    if ai_line:
        lines.append("  " + ai_line)
    for w in res["warnings"]:
        lines.append("  提示：" + w)
    paths: Paths = res["paths"]
    lines.append("  页面：%s" % paths.html)
    lines.append("  标准 JSON：%s" % paths.digest)
    return lines


# ---------------------------------------------------------------- commands

def cmd_run(args: argparse.Namespace, paths: Paths, cfg: Dict[str, Any]) -> int:
    http = None if args.offline else make_http(cfg)
    ai = None if args.offline or args.no_ai else ai_fill.make_runner(cfg, log, cwd=paths.home,
                                                                     logs_dir=paths.logs)
    res = pipeline.run(paths, cfg, http, offline=args.offline, no_transit=args.no_transit,
                       max_details=args.max_details, log=log, ai=ai)
    for line in summary_lines(res):
        print(line)
    return 0


def _notify(cfg: Dict[str, Any], title: str, message: str) -> None:
    if not cfg["schedule"].get("notify") or platform.system() != "Darwin":
        return

    def q(s: str) -> str:
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'

    try:
        subprocess.run(["osascript", "-e", "display notification %s with title %s" % (q(message), q(title))],
                       check=False, timeout=20, capture_output=True)
    except (OSError, subprocess.SubprocessError):
        pass


def ran_this_evening(hist: Dict[str, Any], now: dt.datetime, run_after: Tuple[int, int]) -> bool:
    """Whether today's digest already came: a successful run today at or after run_after. A manual run
    earlier in the day does not count, so the evening run still comes (2026-12-05)."""
    if hist.get("status") != "ok":
        return False
    at = parse_iso(hist.get("run_at"))
    if at is None:
        return True  # an old record without the time: as before
    at = at.astimezone(now.tzinfo)
    return at.date() == now.date() and (at.hour, at.minute) >= tuple(run_after)


def _local_hm(value: Any, tz: dt.tzinfo) -> str:
    at = parse_iso(value)
    return at.astimezone(tz).strftime("%H:%M") if at else ""


def last_run_today(history: str, now: dt.datetime, tz: dt.tzinfo) -> Dict[str, Any]:
    """For another region than London: the record of the last successful run on `now`'s date, or {}. pipeline.run
    names a record by the date in the region (tz), and that date can change in the middle of this computer's
    evening: look at two of them."""
    found: Dict[str, Any] = {}
    day = now.astimezone(tz).date()
    for d in (day - dt.timedelta(days=1), day):
        rec = read_json(os.path.join(history, "%s.json" % d.isoformat()), {}) or {}
        at = parse_iso(rec.get("run_at"))
        if rec.get("status") == "ok" and (at.astimezone(now.tzinfo).date() == now.date() if at else d == day):
            found = rec
    return found


def cmd_nightly(args: argparse.Namespace, paths: Paths, cfg: Dict[str, Any]) -> int:
    tz = ZoneInfo(cfg["sources"]["timezone"])
    london = is_london(cfg)
    # run_after is London's time for London, as it always was. Another region can be hours away from this computer:
    # there it is the computer's own time, like launchd's slots (install.sh). That `now` has no tzinfo on purpose:
    # astimezone(None) gives an earlier run the offset this computer had then, also if the clocks changed since.
    now = dt.datetime.now(tz) if london else dt.datetime.now()
    hh, mm = (int(x) for x in cfg["schedule"]["run_after"].split(":"))
    if (now.hour, now.minute) < (hh, mm) and not args.force:
        log("还没到 %s，这次不运行。" % cfg["schedule"]["run_after"])
        return 0
    hist_path = os.path.join(paths.history, "%s.json" % now.astimezone(tz).strftime("%Y-%m-%d"))
    hist = (read_json(hist_path, {}) or {}) if london else last_run_today(paths.history, now, tz)
    if ran_this_evening(hist, now, (hh, mm)) and not args.force:
        log("今天 %s 已经成功运行过，这次跳过。" % _local_hm(hist.get("run_at"), now.tzinfo))
        return 0
    if hist.get("status") == "ok" and not args.force:
        log("今天 %s 手动运行过，那是 %s 之前，傍晚这次照常运行。" % (_local_hm(hist.get("run_at"), now.tzinfo),
                                                          cfg["schedule"]["run_after"]))
    log("开始每日运行（luma_digest %s，配置 %s）" % (__version__, paths.config or "默认"))
    try:
        res = pipeline.run(paths, cfg, make_http(cfg), log=log,
                           ai=ai_fill.make_runner(cfg, log, cwd=paths.home, logs_dir=paths.logs))
    except pipeline.LockBusy as e:
        log(str(e))
        return 0
    except Exception as e:  # keep the error for `status`, retry at the next slot
        log("运行失败：%r" % (e,))
        traceback.print_exc()
        hist = read_json(hist_path, {}) or {}
        first_failure = not hist.get("error_notified")
        hist.update({"status": "error", "error": repr(e), "failed_at": iso(dt.datetime.now(tz)),
                     "error_notified": True})
        write_json(hist_path, hist, indent=1)
        if first_failure:
            _notify(cfg, region_name(cfg) + " AI 活动", "今晚抓取失败，会在下一个时段自动重试（详情见日志）")
        return 1
    for line in summary_lines(res):
        log(line)
    c = res["counts"]
    note = "今晚精选 %d 场 · 新增 %d 场 · 共 %d 场 AI 活动" % (c["picks"], c["new"], c["events"])
    if c.get("ai_failed_calls"):
        note += " · AI 补写没全部成功（见页面提示）"
    _notify(cfg, region_name(cfg) + " AI 活动", note)
    if cfg["schedule"].get("open_page_after_run") and platform.system() == "Darwin":
        subprocess.run(["open", paths.html], check=False)
    return 0


def cmd_import_legacy(args: argparse.Namespace, paths: Paths, cfg: Dict[str, Any]) -> int:
    msgs = []
    if args.daily:
        daily = read_json(args.daily, None)
        if not daily:
            print("读不到 %s" % args.daily)
            return 1
        label = "legacy-" + (os.path.splitext(os.path.basename(args.daily))[0])
        store = EnrichmentStore(paths.enrichment)
        added, skipped = import_legacy_daily(store, daily, label)
        store.save()
        msgs.append("从 %s 导入 %d 场的中文内容（%d 场已有新内容，未覆盖）。旧的星级和推荐理由没有导入，"
                    "会按现在的偏好重新评。" % (args.daily, added, skipped))
    if args.seen:
        old = read_json(args.seen, None)
        if old is None:
            print("读不到 %s" % args.seen)
            return 1
        ids = old if isinstance(old, list) else list(old)
        seen = read_json(paths.seen, {}) or {}
        before = len(seen)
        for aid in ids:
            seen.setdefault(aid, "legacy")
        write_json(paths.seen, seen)
        msgs.append("从 %s 导入 %d 个已展示过的活动 id（新增 %d 个）。" % (args.seen, len(ids), len(seen) - before))
    if not msgs:
        print("请用 --daily 和/或 --seen 指定旧文件")
        return 2
    for m in msgs:
        print(m)
    print("旧文件只读取，没有改动。")
    return 0


def _current_desc_hashes(paths: Paths) -> Dict[str, str]:
    out = {}
    for f in glob.glob(os.path.join(paths.details, "*.json")):
        rec = read_json(f, {}) or {}
        data = rec.get("data") or {}
        if data.get("api_id"):
            out[data["api_id"]] = description_hash(description_text(data.get("description_mirror")))
    return out


def _current_states(paths: Paths) -> Dict[str, str]:
    """The registration state of each event in the last digest: stars written by hand are tied to the state
    they were given for, like Claude's, and asked for again when it changes (2026-12-06)."""
    d = read_json(paths.digest, {}) or {}
    return {e["api_id"]: e["state"] for e in d.get("events") or [] if e.get("api_id") and e.get("state")}


def _parse_fill_doc(doc: Any) -> List[Tuple[str, Dict[str, Any]]]:
    if isinstance(doc, dict) and isinstance(doc.get("items"), list):
        return [(it.get("api_id"), it.get("fill") or {}) for it in doc["items"] if isinstance(it, dict)]
    if isinstance(doc, dict):
        return [(k, v) for k, v in doc.items() if isinstance(v, dict) and str(k).startswith("evt-")]
    if isinstance(doc, list):
        out = []
        for it in doc:
            if isinstance(it, dict) and it.get("api_id"):
                fill = it.get("fill") if isinstance(it.get("fill"), dict) else {k: v for k, v in it.items()
                                                                               if k != "api_id"}
                out.append((it["api_id"], fill))
        return out
    return []


NO_LISTING_YET = ("已保存。这个运行目录里还没有联网抓取的列表（state/listing.json），所以现在不重新生成页面；"
                  "下一次联网运行（run 或每晚的自动运行）会用上刚保存的内容。")


def _rerender(paths: Paths, cfg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not os.path.exists(paths.listing):
        log(NO_LISTING_YET)  # with the time, so a log read later shows it came before that run
        return None
    res = pipeline.run(paths, cfg, None, offline=True, log=log)
    for line in summary_lines(res):
        print(line)
    return res


def cmd_merge(args: argparse.Namespace, paths: Paths, cfg: Dict[str, Any]) -> int:
    doc = read_json(args.file, None)
    pairs = [(a, f) for a, f in _parse_fill_doc(doc) if a and any(v not in (None, "", []) for v in f.values())]
    if not pairs:
        print("文件里没有找到填好的内容（需要 items[].fill，或 {api_id: {...}}）")
        return 1
    hashes = _current_desc_hashes(paths)
    states = _current_states(paths)
    store = EnrichmentStore(paths.enrichment)
    tz = ZoneInfo(cfg["sources"]["timezone"])
    now = dt.datetime.now(tz)
    prefs = prefs_hash(cfg)
    warn_total = 0
    for api_id, fill in pairs:
        for w in store.merge(api_id, fill, args.source, hashes.get(api_id), prefs, now, states.get(api_id)):
            print("  %s：%s" % (api_id, w))
            warn_total += 1
    store.save()
    print("已合并 %d 场的 AI 内容（%d 条提示）。" % (len(pairs), warn_total))
    _rerender(paths, cfg)
    return 0


def cmd_feedback(args: argparse.Namespace, paths: Paths, cfg: Dict[str, Any]) -> int:
    tz = ZoneInfo(cfg["sources"]["timezone"])
    today = dt.datetime.now(tz).date()
    if args.remove:
        ok = feedback_mod.unmark(paths.feedback, args.remove)
        print("已去掉 %s 的标记" % args.remove if ok else "没有找到 %s 的标记" % args.remove)
    else:
        text = sys.stdin.read() if args.file in (None, "-") else open(args.file, encoding="utf-8").read()
        parsed = feedback_mod.parse(text)
        if not parsed["want"] and not parsed["no"]:
            print("没有在文本里找到「想去」/「不感兴趣」下面的 luma.com 链接")
            return 1
        digest = read_json(paths.digest, {}) or {}
        known = {e["slug"]: e for e in (digest.get("events") or []) + (digest.get("low_relevance") or [])}
        counts = feedback_mod.apply(paths.feedback, parsed, known, today)
        print("已记录：想去 %d 场，不感兴趣 %d 场%s。" % (
            counts["want"], counts["no"], ("（其中 %d 场不在最新结果里，只记了链接）" % counts["unknown"])
            if counts["unknown"] else ""))
    _rerender(paths, cfg)
    return 0


def cmd_page_tsx(args: argparse.Namespace, paths: Paths, cfg: Dict[str, Any]) -> int:
    template = args.template or os.path.join(PROJECT_DIR, "templates", "page-picks-tpl.tsx")
    if not os.path.exists(template):
        print("找不到页面模板 %s，请用 --template 指定" % template)
        return 1
    pdata = read_json(paths.page_data, None)
    digest = read_json(paths.digest, None)
    if not pdata or not digest:
        print("还没有生成结果，先运行 run")
        return 1
    with open(template, encoding="utf-8") as fh:
        text = fh.read()
    region, travel = recorded_region(digest)  # the region this digest was made for, whatever the config says now
    try:
        tsx = output.fill_tsx(text, pdata, digest["generated_at"][:10], digest["generated_at"][:10],
                              len(digest["events"]), digest.get("preferences_text") or "", region,
                              digest.get("timezone") or "Europe/London", travel)
    except output.TemplateError as e:
        print("模板和程序对不上：%s" % e)
        return 1
    out = args.out or paths.tsx
    write_text(out, tsx)
    print("已生成 %s（%d 字符）" % (out, len(tsx)))
    return 0


def cmd_status(args: argparse.Namespace, paths: Paths, cfg: Dict[str, Any]) -> int:
    print("运行目录：%s" % paths.home)
    print("配置文件：%s" % (paths.config or "（未找到，使用内置默认值）"))
    for w in cfg.get("_warnings") or []:
        print("  配置提示：%s" % w)
    snap = read_json(paths.listing, None)
    print("上次联网抓取：%s" % (snap["fetched_at"] if snap else "还没有"))
    digest = read_json(paths.digest, None)
    if digest:
        c = digest["counts"]
        print("最新结果（%s，%s）：%d 场 AI 活动，新增 %d，精选 %d；%s" % (
            digest["generated_at"][:16], digest["run_mode"], c["events"], c["new"], c["picks"],
            ai_todo_text(c)))
    hist = sorted(glob.glob(os.path.join(paths.history, "*.json")))[-7:]
    if hist:
        print("最近几天：")
        for h in hist:
            rec = read_json(h, {}) or {}
            print("  %s  %s%s" % (os.path.basename(h)[:10], rec.get("status"),
                                  ("  " + rec.get("error")) if rec.get("status") == "error" else ""))
    details = len(glob.glob(os.path.join(paths.details, "*.json")))
    enrich = read_json(paths.enrichment, {}) or {}
    fb = feedback_mod.load(paths.feedback)
    print("缓存：%d 场详情，%d 场有 AI 内容；反馈：想去 %d，不感兴趣 %d" % (details, len(enrich), len(fb["want"]),
                                                                   len(fb["no"])))
    print("每日定时任务：%s" % launchd_state())
    print("AI 自动补写：%s" % ai_state(cfg))
    return 0


def ai_state(cfg: Dict[str, Any]) -> str:
    ai = cfg["ai"]
    if not ai.get("enabled"):
        return "关闭（config.jsonc 里 ai.enabled 是 false）"
    command = ai_fill.find_claude(ai.get("command") or "")
    if not command:
        return "开着，但找不到 claude 命令（Claude Code）；可以在 ai.command 写上完整路径"
    return "开着（%s，模型 %s）" % (command, ai["model"])


def launchd_state() -> str:
    if not os.path.exists(LAUNCH_AGENT):
        return "未安装（运行项目里的 install.sh 安装）"
    if platform.system() == "Darwin":
        try:
            r = subprocess.run(["launchctl", "print", "gui/%d/%s" % (os.getuid(), LAUNCH_LABEL)],
                               capture_output=True, timeout=10, check=False)
        except (OSError, subprocess.SubprocessError):
            return "已安装（%s）" % LAUNCH_AGENT
        if r.returncode == 0:
            return "已启用（%s）" % LAUNCH_AGENT
        return "文件在但没有启用（%s）；重新运行 install.sh 可以启用" % LAUNCH_AGENT
    return "已安装（%s）" % LAUNCH_AGENT


def cmd_open(args: argparse.Namespace, paths: Paths, cfg: Dict[str, Any]) -> int:
    if not os.path.exists(paths.html):
        print("还没有页面，先运行 run")
        return 1
    if platform.system() == "Darwin":
        subprocess.run(["open", paths.html], check=False)
    else:
        print(paths.html)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python3 -m luma_digest",
                                description="Luma Events AI 活动整理（只读：不登录、不报名、不付款）")
    p.add_argument("--home", help="运行目录（状态、缓存、输出），默认 %s" % default_home())
    p.add_argument("--config", help="配置文件，默认 <运行目录>/config.jsonc")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="联网抓取并生成结果")
    r.add_argument("--offline", action="store_true", help="不联网，用缓存重新生成")
    r.add_argument("--no-transit", action="store_true", help="不查 TfL（已缓存的路程照用；伦敦以外本来就不算路程）")
    r.add_argument("--max-details", type=int, help="这次最多更新多少场详情")
    r.add_argument("--no-ai", action="store_true", help="这次不调用 Claude 补写")
    r.set_defaults(func=cmd_run)

    n = sub.add_parser("nightly", help="给定时任务用：到点后每天只成功运行一次，完成后发通知")
    n.add_argument("--force", action="store_true", help="不管时间和今天是否跑过，直接运行")
    n.set_defaults(func=cmd_nightly)

    i = sub.add_parser("import-legacy", help="导入旧数据（只读旧文件）")
    i.add_argument("--daily", help="旧的每日 JSON 文件")
    i.add_argument("--seen", help="旧的 seen.json")
    i.set_defaults(func=cmd_import_legacy)

    m = sub.add_parser("merge-enrichment", help="合并 AI 填好的中文内容/星级，然后重新生成")
    m.add_argument("file")
    m.add_argument("--source", default="AI", help="写这批内容的是谁，例如 Kimi、Claude")
    m.set_defaults(func=cmd_merge)

    f = sub.add_parser("feedback", help="录入页面上「复制我的反馈」的文本，然后重新生成")
    f.add_argument("file", nargs="?", help="文本文件；省略或 - 表示从标准输入读")
    f.add_argument("--remove", metavar="SLUG", help="去掉某场活动的标记")
    f.set_defaults(func=cmd_feedback)

    t = sub.add_parser("page-tsx", help="把结果套进 templates/page-picks-tpl.tsx（Kimi 的卡片页面）")
    t.add_argument("--template")
    t.add_argument("--out")
    t.set_defaults(func=cmd_page_tsx)

    s = sub.add_parser("status", help="查看上次运行情况")
    s.set_defaults(func=cmd_status)

    o = sub.add_parser("open", help="打开最新页面")
    o.set_defaults(func=cmd_open)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        paths, cfg = resolve(args)
    except ConfigError as e:
        print(str(e), file=sys.stderr)
        return 2
    try:
        return int(args.func(args, paths, cfg) or 0)
    except pipeline.LockBusy as e:
        print(str(e), file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        print("已中断", file=sys.stderr)
        return 130
