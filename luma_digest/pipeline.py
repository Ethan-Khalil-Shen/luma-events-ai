"""One run: listings -> details -> events -> transit -> enrichment -> scoring -> picks -> outputs."""

from __future__ import annotations

import datetime as dt
import fcntl
import os
from typing import Any, Callable, Dict, List, Optional
from zoneinfo import ZoneInfo

from . import SCHEMA, __version__, ai_fill, luma, output, picks as picks_mod, transit
from . import feedback as feedback_mod
from .build import build_event, location, time_window, window_ok
from .config import (DEFAULTS, Paths, city_slug, preferences_text, prefs_hash, region_key, region_name,
                     travel_enabled)
from .enrichment import EnrichmentStore
from .http import Http, HttpError, NotFound, RateLimited
from .scoring import Scorer, feedback_adjustment
from .util import iso, parse_iso, read_json, write_json, write_text


class LockBusy(Exception):
    pass


class RunLock:
    """Only one run at a time (manual run vs. the nightly job)."""

    def __init__(self, path: str):
        self.path = path
        self.fh = None

    def __enter__(self) -> "RunLock":
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.fh = open(self.path, "a+")
        try:
            fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.fh.close()
            raise LockBusy("另一次运行正在进行，稍后再试")
        return self

    def __exit__(self, *exc: Any) -> None:
        if self.fh:
            fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
            self.fh.close()


class DetailCache:
    def __init__(self, folder: str):
        self.folder = folder

    def _path(self, api_id: str) -> str:
        return os.path.join(self.folder, "%s.json" % api_id)

    def get(self, api_id: str) -> Optional[dict]:
        return read_json(self._path(api_id), None)

    def put(self, api_id: str, record: dict) -> None:
        write_json(self._path(api_id), record)


def _detail_reason(entry: dict, cached: Optional[dict], now: dt.datetime, max_age_h: float) -> Optional[str]:
    if not cached:
        return "new"
    if cached.get("sig") != luma.listing_signature(entry):
        return "changed"
    fetched = parse_iso(cached.get("fetched_at"))
    if cached.get("tier") == "none":
        return None  # not an AI event; only re-check when the listing changes
    if fetched is None or now - fetched > dt.timedelta(hours=max_age_h):
        return "stale"
    return None


LIST_NAMES = {"city": "城市列表", "topic": "AI 分类列表"}


def combine_listings(results: List[Any]) -> Dict[str, Dict[str, Any]]:
    """One record per event from [(tag, entries), ...], keyed by api_id; a copy without api_id joins
    the event with the same url. Copies of one event are merged field by field (luma.merge_entries)."""
    entries: Dict[str, Dict[str, Any]] = {}
    by_url: Dict[str, str] = {}
    for tag, lst in results:
        for en in lst:
            ev = en.get("event") or {}
            url = ev.get("url")
            aid = ev.get("api_id") or by_url.get(url)
            if not aid:
                continue
            rec = entries.get(aid)
            if rec is None:
                rec = entries[aid] = {"entry": en, "sources": []}
            else:
                rec["entry"] = luma.merge_entries(rec["entry"], en)
            if url:
                by_url.setdefault(url, aid)
            if tag not in rec["sources"]:
                rec["sources"].append(tag)
    return entries


def collect(cfg: Dict[str, Any], http: Http, now: dt.datetime, log: Callable[[str], None],
            warnings: List[str]) -> Dict[str, Any]:
    src = cfg["sources"]
    plan = [("city", city_slug(cfg), None, None),
            ("topic", src["topic_slug"], src["center"]["lat"], src["center"]["lon"])]
    results = []
    for tag, slug, lat, lon in plan:
        lst, info = luma.fetch_listing(http, slug, lat, lon, page_size=src["page_size"],
                                       delay=cfg["http"]["luma_listing_delay_seconds"])
        log("  列表 %s：%d 场（%d 页）" % (slug, len(lst), info["pages"]))
        if info["truncated"]:
            warnings.append("列表 %s 翻页到上限还没完，可能漏了一些场次" % slug)
        if info["no_cursor"]:
            msg = ("%s %s：第 %d 页显示后面还有（has_more），但没有给出下一页的 cursor，翻页只能停下；"
                   "这个列表只取到 %d 条，可能漏了一些场次" % (LIST_NAMES.get(tag, "列表"), slug, info["pages"], len(lst)))
            warnings.append(msg)
            log("  " + msg)
        results.append((tag, lst))
    return {"fetched_at": iso(now), "window": time_window(cfg, now), "region": region_key(cfg),
            "entries": combine_listings(results), "new_ids": None}


def listing_window(snapshot: Dict[str, Any], cfg: Dict[str, Any]) -> Dict[str, Any]:
    """The window recorded with a saved listing. A listing saved before windows were recorded gets the
    window of the time it was fetched."""
    win = snapshot.get("window")
    if isinstance(win, dict) and win.get("from") and win.get("to"):
        days = (dt.date.fromisoformat(win["to"]) - dt.date.fromisoformat(win["from"])).days
        return dict(win, days=win.get("days", days), timezone=win.get("timezone") or cfg["sources"]["timezone"])
    return time_window(cfg, parse_iso(snapshot["fetched_at"]))


def region_mismatch(snapshot: Dict[str, Any], cfg: Dict[str, Any]) -> Optional[str]:
    """The warning for an offline rerun after the region was changed: the saved listing is still the other
    region's. A listing saved before regions were recorded counts as London's."""
    was, now = snapshot.get("region") or region_key(DEFAULTS), region_key(cfg)
    if was == now:
        return None
    return ("上次联网抓取的是 %s（%s）地区，现在配置是 %s（%s）地区：这次离线生成的结果混着两边的数据，请先联网运行一次 luma run"
            % (was.get("city_slug"), was.get("timezone"), now["city_slug"], now["timezone"]))


def listing_time(snapshot: Dict[str, Any], now: dt.datetime) -> dt.datetime:
    """When a saved listing was fetched: what 「已结束」 is judged against in an offline rerun, so a rerun
    the next day keeps the events of that listing (Kimi's review, item 5)."""
    fetched = parse_iso(snapshot.get("fetched_at"))
    return fetched.astimezone(now.tzinfo) if fetched else now


AIRunner = Callable[..., Dict[str, Any]]  # ai_fill.make_runner(...): (events, store, now, prefs) -> report


def run(paths: Paths, cfg: Dict[str, Any], http: Optional[Http], now: Optional[dt.datetime] = None,
        offline: bool = False, no_transit: bool = False, max_details: Optional[int] = None,
        log: Callable[[str], None] = print, ai: Optional[AIRunner] = None) -> Dict[str, Any]:
    """ai: the automatic AI step (ai_fill). It only runs in online runs; None = no AI step."""
    tz = ZoneInfo(cfg["sources"]["timezone"])
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(tz)
    with RunLock(paths.lock):
        return _run(paths, cfg, http, now, tz, offline, no_transit, max_details, log, None if offline else ai)


def _use_estimate(ev: Dict[str, Any], est: Dict[str, Any]) -> None:
    """Show the AI's travel-time estimate for an event TfL gave no answer for."""
    ev["tfl_minutes"] = est["minutes"]
    ev["tfl_lines"] = [est["lines"]] if est.get("lines") else []
    ev["transit_estimated"] = True
    ev["transit"] = transit.estimate_text(est["minutes"], est.get("lines") or "", ev["coords_approx"])
    ev.pop("_route_need", None)


def _run(paths: Paths, cfg: Dict[str, Any], http: Optional[Http], now: dt.datetime, tz: dt.tzinfo,
         offline: bool, no_transit: bool, max_details: Optional[int], log: Callable[[str], None],
         ai: Optional[AIRunner]) -> Dict[str, Any]:
    warnings: List[str] = list(cfg.get("_warnings") or [])
    prefs = prefs_hash(cfg)
    travel = travel_enabled(cfg)  # journeys: London only

    # 1. listings
    if offline:
        snapshot = read_json(paths.listing, None)
        if not snapshot:
            raise RuntimeError("还没有联网抓取过，无法离线重新生成；先运行一次 run")
        win = listing_window(snapshot, cfg)
        as_of = listing_time(snapshot, now)
        log("离线重新生成（列表抓取于 %s，沿用当时的时间窗 %s 至 %s；「已结束」也按抓取时刻判断）"
            % (snapshot["fetched_at"], win["from"], win["to"]))
        mismatch = region_mismatch(snapshot, cfg)
        if mismatch:
            warnings.append(mismatch)
            log("  " + mismatch)
    else:
        log("1/5 抓取 Luma 列表……")
        snapshot = collect(cfg, http, now, log, warnings)
        win = snapshot["window"]
        as_of = now
    entries = snapshot["entries"]

    # 2. time window (whole days, frozen with the listing) + area. 「已结束」 is judged as of the fetch, so
    # an offline rerun the next day lists the same events; whether there is still time to get there
    # (picks: 来不及赶到) uses the real time.
    cands: List[str] = []
    outside = {"time": 0, "area": 0}
    unplaced = 0
    for aid, rec in entries.items():
        ok, _ = window_ok(rec["entry"], cfg, as_of, win)
        if not ok:
            outside["time"] += 1
            continue
        loc = location(rec["entry"].get("event") or {}, cfg)
        if not loc["in_area"]:
            outside["area"] += 1
            unplaced += loc["unplaced"]
            continue
        cands.append(aid)
    log("  去重后 %d 场，时间窗（%s 至 %s）和范围内 %d 场" % (len(entries), win["from"], win["to"], len(cands)))
    if unplaced:
        msg = ("有 %d 场活动没有坐标，又没配置 region.city_names，没法判断是不是在%s，所以没有列出；"
               "在 region.city_names 里写上城市的英文名（连同 region.country_code，免得混进别国的同名城市），就会按城市名判断"
               % (unplaced, region_name(cfg)))
        warnings.append(msg)
        log("  " + msg)

    # 3. details (incremental, throttled)
    cache = DetailCache(paths.details)
    fetched = failed = 0
    if not offline:
        todo = []
        for aid in cands:
            why = _detail_reason(entries[aid]["entry"], cache.get(aid), now, cfg["http"]["detail_max_age_hours"])
            if why:
                todo.append((why, aid))
        order = {"new": 0, "changed": 1, "stale": 2}
        todo.sort(key=lambda x: (order[x[0]], (cache.get(x[1]) or {}).get("fetched_at") or ""))
        budget = cfg["http"]["max_detail_fetches_per_run"] if max_details is None else max_details
        if len(todo) > budget:
            warnings.append("这次只更新了 %d/%d 场的详情（单次上限），其余下次再更新" % (budget, len(todo)))
            todo = todo[:budget]
        log("2/5 更新活动详情：%d 场（新 %d / 变化 %d / 过期 %d）" % (
            len(todo), sum(1 for w, _ in todo if w == "new"), sum(1 for w, _ in todo if w == "changed"),
            sum(1 for w, _ in todo if w == "stale")))
        for n, (why, aid) in enumerate(todo, 1):
            entry = entries[aid]["entry"]
            slug = (entry.get("event") or {}).get("url")
            try:
                data = luma.fetch_detail(http, slug, delay=cfg["http"]["luma_detail_delay_seconds"])
                old = cache.get(aid) or {}
                cache.put(aid, {"fetched_at": iso(now), "sig": luma.listing_signature(entry), "data": data,
                                "tier": old.get("tier")})
                fetched += 1
            except RateLimited:
                left = len(todo) - n + 1
                warnings.append("Luma 限流，%d 场详情这次没更新（用了缓存或只用列表信息）" % left)
                log("  Luma 限流，停止更新详情，剩 %d 场下次再更新" % left)
                break
            except (NotFound, luma.NotAnEvent):
                failed += 1
                warnings.append("活动 %s 的详情打不开（可能已删除或改名）" % slug)
            except HttpError as e:
                failed += 1
                warnings.append("活动 %s 的详情获取失败：%s" % (slug, e.status or "网络错误"))
            if n % 20 == 0:
                log("  ……已完成 %d/%d" % (n, len(todo)))

    # 4. build events
    built = []
    for aid in cands:
        cached = cache.get(aid)
        ev = build_event(cfg, entries[aid]["entry"], entries[aid]["sources"], cached, tz)
        built.append(ev)
        if cached is not None and cached.get("tier") != ev["ai_relevance"] and not offline:
            cached["tier"] = ev["ai_relevance"]
            cache.put(aid, cached)
    tiers = {t: [e for e in built if e["ai_relevance"] == t] for t in ("high", "medium", "low", "none")}
    events = tiers["high"] + tiers["medium"]
    low = tiers["low"] if cfg["ai_relevance"].get("keep_low_relevance", True) else []
    log("3/5 AI 相关度：高 %d / 中 %d / 低 %d / 不相关 %d" % tuple(len(tiers[t]) for t in ("high", "medium", "low", "none")))

    # 5. transit (TfL; where TfL gives no answer, the AI's estimate from an earlier run, if any)
    store = EnrichmentStore(paths.enrichment)
    tcache: Dict[str, Any] = (read_json(paths.transit, {}) or {}) if travel else {}
    tr_cfg = cfg["travel"]
    queried = 0
    tfl_failed: List[Dict[str, Any]] = []  # plan() results that failed this run (never cached: asked again next run)
    refused_in_a_row = skipped = 0  # TfL refusing (403/429) event after event: stop asking for this run
    if not travel:
        log("4/5 不算路程（只有伦敦用 TfL 查）")
    elif not offline and not no_transit:
        log("4/5 查询 TfL 路程……")
    for ev in events:
        ev["tfl_minutes"], ev["tfl_lines"], err = None, [], None
        ev["transit_estimated"] = False
        if not travel:  # empty, not 「未知」; and no _route_need, so the AI is not asked for an estimate either
            ev["transit"] = ""
            continue
        start = parse_iso(ev["start_iso"])
        if ev["location_type"] == "online":
            ev["transit"] = "线上活动，无需出行"
            continue
        if ev["lat"] is None:
            ev["transit"] = transit.text(None, [], False, "没有地点坐标")
            continue
        key = transit.cache_key(tr_cfg["tfl_from"], ev["lat"], ev["lon"], start)
        res = tcache.get(key)
        if res is None and start > now and not offline and not no_transit:
            if refused_in_a_row >= transit.GIVE_UP_AFTER:
                res = transit.skipped_result()
                skipped += 1
            else:
                res = transit.plan(http, tr_cfg["tfl_from"], ev["lat"], ev["lon"], start,
                                   tr_cfg.get("tfl_app_key") or "", cfg["http"]["tfl_delay_seconds"])
                queried += 1
                if res.get("ok"):
                    tcache[key] = res
                    refused_in_a_row = 0
                else:
                    tfl_failed.append(res)
                    refused_in_a_row = refused_in_a_row + 1 if res.get("status") in transit.RETRY_STATUSES else 0
        if res and res.get("ok"):
            ev["tfl_minutes"], ev["tfl_lines"] = res["minutes"], res["lines"]
        else:
            if start > now:
                est = store.route_estimate(ev["api_id"], key)
                if est:
                    _use_estimate(ev, est)
                    continue
                ev["_route_need"] = key  # the AI step may estimate it
            if res:
                err = res.get("error")
            elif start <= now:
                err = "活动已开始，未查询"
            else:
                err = "还没查询"
        ev["transit"] = transit.text(ev["tfl_minutes"], ev["tfl_lines"], ev["coords_approx"], err)
    if queried:
        if len(tfl_failed) < queried:  # something new to keep
            write_json(paths.transit, tcache)
        log("  TfL 查询 %d 次（其余用缓存）" % queried)
    tfl_msg = None
    if tfl_failed or skipped:
        tfl_msg = transit.failure_warning(tfl_failed, skipped, bool(tr_cfg.get("tfl_app_key")))
        log("  " + tfl_msg)
    for ev in low:
        ev["tfl_minutes"], ev["tfl_lines"], ev["transit"] = None, [], "未查询（AI 相关度低）"
        ev["transit_estimated"] = False

    # 6. enrichment, feedback, scoring, exclusions
    fb = feedback_mod.load(paths.feedback)
    scorer = Scorer(cfg)
    all_by_slug = {e["slug"]: e for e in events + low}

    def judge(ev: Dict[str, Any]) -> None:  # what the AI still has to write, and the rule score
        store.baseline_desc_hash(ev["api_id"], ev["description_hash"])
        ev["needs"], ev["needs_why"] = store.status(ev["api_id"], ev["description_hash"], prefs, ev["state"])
        if ev["detail_missing"]:
            ev["needs"], ev["needs_why"] = [], ["还没有详情，下次运行再补"]
        adj, notes = feedback_adjustment(ev, fb, all_by_slug)
        ev.update(scorer.score(ev, ev["_description"], adj, notes))

    for ev in events:
        judge(ev)

    # 6b. the automatic AI step (online runs): Claude writes what is missing, then look again
    ai_report: Optional[Dict[str, Any]] = None
    todo = [ev for ev in events if ev["needs"] or ev.get("_route_need")]
    if ai is not None and todo:
        log("AI 补写：把缺的内容交给 Claude……")
        ai_report = ai(todo, store, now, prefs)
        warnings.extend(ai_report.get("warnings") or [])
        for ev in todo:
            est = store.route_estimate(ev["api_id"], ev.get("_route_need"))
            if est:
                _use_estimate(ev, est)
            judge(ev)
        log("  " + (ai_fill.summary(ai_report) or "AI 补写：没有要补的"))
    if tfl_msg:
        estimated = sum(1 for ev in events if ev.get("transit_estimated"))
        warnings.append(tfl_msg + (transit.estimates_note(estimated) if estimated else ""))

    for ev in events:
        rec = store.get(ev["api_id"])
        fresh = "judgement" not in ev["needs"] and bool((rec.get("judgement") or {}).get("recommendation_stars"))
        ev["_fresh_judgement"] = fresh
        ev["recommendation_stars"] = int((rec.get("judgement") or {}).get("recommendation_stars") if fresh
                                         else ev["rule_stars"])
        ev["exclusions"] = picks_mod.exclusions(ev, cfg, now, fb)
        ev["liked"] = ev["slug"] in fb["want"]
    if not offline:
        store.save()

    # 7. new flags
    seen: Dict[str, str] = read_json(paths.seen, {}) or {}
    if isinstance(seen, list):
        seen = {k: "" for k in seen}
    if offline:
        new_ids = set(snapshot.get("new_ids") or [])
    else:
        new_ids = {e["api_id"] for e in events + low if e["api_id"] not in seen}
        snapshot["new_ids"] = sorted(new_ids)
    for e in events + low:
        e["new"] = e["api_id"] in new_ids

    # 8. picks
    def here(value: str) -> str:  # an event marked while another region was set is shown in this region's time
        return iso(parse_iso(value).astimezone(tz))

    committed = []
    for slug, info in fb["want"].items():
        src = all_by_slug.get(slug) or info
        if src.get("start_iso") and parse_iso(src.get("end_iso") or src["start_iso"]) >= now:
            committed.append({"slug": slug, "title": src.get("title_zh") or src.get("title") or src.get("title_en"),
                              "start_iso": here(src["start_iso"]), "end_iso": here(src.get("end_iso") or src["start_iso"]),
                              "title_en": src.get("title_en") or ""})
    choice = picks_mod.choose(events, cfg, committed)
    log("5/5 精选 %d 场，其他值得考虑 %d 场" % (len(choice["picks"]), len(choice["also_worth"])))

    # 9. outputs
    events.sort(key=lambda e: (e["start_iso"], e["title_en"]))
    for i, e in enumerate(events):
        e["i"] = i
    pubs = [output.public_event(e, store.get(e["api_id"]), e["_fresh_judgement"], travel) for e in events]
    by_slug = {p["slug"]: p for p in pubs}
    needs = [output.needs_item(e, by_slug[e["slug"]]) for e in events if e["needs"]]
    generated = iso(now)
    counts = {
        "listing_entries": len(entries),
        "outside_window": outside["time"],
        "outside_area": outside["area"],
        "in_window_area": len(cands),
        "ai_high": len(tiers["high"]),
        "ai_medium": len(tiers["medium"]),
        "ai_low": len(tiers["low"]),
        "not_ai": len(tiers["none"]),
        "events": len(pubs),
        "new": sum(1 for p in pubs if p["new"]),
        "picks": len(choice["picks"]),
        "also_worth": len(choice["also_worth"]),
        "needs_enrichment": len(needs),
        "needs_facts": sum(1 for e in events if "facts" in e["needs"]),
        "needs_judgement": sum(1 for e in events if "judgement" in e["needs"]),
        "details_fetched": fetched,
        "details_failed": failed,
        "tfl_queries": queried,
        "tfl_failed": len(tfl_failed) + skipped,
        "routes_estimated": sum(1 for e in events if e.get("transit_estimated")),
        "ai_calls": (ai_report or {}).get("calls", 0),  # retries included
        "ai_retries": (ai_report or {}).get("retries", 0),
        "ai_failed_calls": (ai_report or {}).get("failed_calls", 0),  # batches that failed even after a retry
        "ai_filled": (ai_report or {}).get("events", 0),
    }
    digest = {
        "schema": SCHEMA,
        "version": __version__,
        "generated_at": generated,
        "run_mode": "offline" if offline else "online",
        "listing_fetched_at": snapshot["fetched_at"],
        "timezone": cfg["sources"]["timezone"],
        "window": dict(win),
        "preferences_text": preferences_text(cfg),
        "prefs_hash": prefs,
        "counts": counts,
        "picks": [{"slug": p["slug"], "api_id": p["api_id"], "why": by_slug[p["slug"]]["recommendation_reason"],
                   "why_source": by_slug[p["slug"]]["recommendation_source"], "tags": by_slug[p["slug"]]["goal_tags"],
                   "alternatives": [{"slug": a["slug"], "api_id": a["api_id"],
                                     "note": picks_mod.alt_note(a, output.cash_label(by_slug[a["slug"]]))}
                                    for a in choice["alternatives"].get(p["slug"], [])]}
                  for p in choice["picks"]],
        "also_worth": [e["slug"] for e in choice["also_worth"]],
        "committed": committed,
        "events": pubs,
        "low_relevance": [output.low_event(e) for e in sorted(low, key=lambda e: e["start_iso"])],
        "warnings": warnings,
    }
    # What luma page-tsx needs to know about the region (config.recorded_region). A missing field means 伦敦 and
    # journeys shown, so with the default London settings digest.json is exactly what it was before.
    if not travel:
        digest["travel_enabled"] = False
    if region_name(cfg) != DEFAULTS["region"]["display_name_zh"]:
        digest["region_display_name"] = region_name(cfg)
    write_json(paths.digest, digest, indent=1)
    write_json(paths.needs, output.needs_document(needs, preferences_text(cfg), generated, travel), indent=1)
    pdata = output.page_data(pubs, choice, by_slug)
    if cfg["output"].get("write_page_data", True):
        write_json(paths.page_data, pdata)
    if cfg["output"].get("write_html", True):
        from .render_html import render
        write_text(paths.html, render(digest, pdata))

    # 10. state (online runs only)
    if not offline:
        write_json(paths.listing, snapshot)
        today = now.strftime("%Y-%m-%d")
        for e in events + low:
            seen.setdefault(e["api_id"], today)
        write_json(paths.seen, seen)
    hist_path = os.path.join(paths.history, "%s.json" % now.strftime("%Y-%m-%d"))
    hist = read_json(hist_path, {}) or {}
    if offline:
        hist["rerendered_at"] = generated
        hist.setdefault("status", "rerender-only")
    else:
        hist.update({"status": "ok", "run_at": generated, "error": None})
    hist.update({"counts": counts, "picks": [p["slug"] for p in choice["picks"]],
                 "also_worth": [e["slug"] for e in choice["also_worth"]], "warnings": warnings})
    write_json(hist_path, hist, indent=1)
    return {"digest": digest, "counts": counts, "warnings": warnings, "paths": paths, "ai": ai_report}
