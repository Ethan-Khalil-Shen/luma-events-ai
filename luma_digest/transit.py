"""TfL Journey Planner: fastest public-transport time to an event.

Free. It works without a key, but in December 2026 TfL refused many anonymous requests (HTTP 403);
a free app key (travel.tfl_app_key) is the way round that. Failed queries are retried, never cached,
and reported in the run's warnings."""

from __future__ import annotations

import datetime as dt
import urllib.parse
from typing import Any, Dict, List, Optional

from .http import Http, HttpError
from .util import iso

TFL_URL = "https://api.tfl.gov.uk/Journey/JourneyResults/%s/to/%s"


def cache_key(origin: str, lat: float, lon: float, arrive: dt.datetime) -> str:
    return "%s|%.4f,%.4f|%s" % (origin, lat, lon, arrive.strftime("%Y%m%d%H%M"))


def leg_label(mode: str, route: str) -> Optional[str]:
    mode = (mode or "").lower()
    route = (route or "").strip()
    if mode in ("walking", "cycle", "cycle-hire", ""):
        return None
    if mode == "tube":
        return ("%s line" % route) if route else "地铁"
    if mode == "bus":
        return ("巴士 %s" % route).strip()
    if mode == "elizabeth-line":
        return "Elizabeth line"
    if mode == "overground":
        if route and "overground" not in route.lower():
            return "%s line（Overground）" % route
        return "Overground"
    if mode == "dlr":
        return "DLR"
    if mode == "national-rail":
        return ("火车（%s）" % route) if route else "火车"
    if mode == "tram":
        return "电车"
    if mode == "river-bus":
        return ("游船 %s" % route).strip()
    if mode == "cable-car":
        return "缆车"
    if mode == "coach":
        return "长途巴士"
    return route or mode


def summarize(data: Dict[str, Any]) -> Dict[str, Any]:
    journeys = [j for j in (data or {}).get("journeys") or [] if isinstance(j.get("duration"), int)]
    if not journeys:
        return {"ok": False, "error": "TfL 没有给出路线"}
    best = min(journeys, key=lambda j: (j["duration"], len(j.get("legs") or [])))
    lines: List[str] = []
    for leg in best.get("legs") or []:
        mode = (leg.get("mode") or {}).get("id") or (leg.get("mode") or {}).get("name") or ""
        route = ((leg.get("routeOptions") or [{}])[0] or {}).get("name") or ""
        label = leg_label(mode, route)
        if label and (not lines or lines[-1] != label):
            lines.append(label)
    return {"ok": True, "minutes": best["duration"], "lines": lines,
            "depart": best.get("startDateTime"), "arrive": best.get("arrivalDateTime")}


# TfL sometimes refuses anonymous requests (403) or asks us to slow down (429; the Http layer has
# already waited for those). Wait a little and ask again, twice; a failure is never cached, so the
# next run asks again anyway.
RETRY_STATUSES = (403, 429)
RETRY_WAITS = (5.0, 15.0)  # seconds before the second and the third try
GIVE_UP_AFTER = 3  # events refused one after another (after retrying) before a run stops asking TfL


def plan(http: Http, origin: str, lat: float, lon: float, arrive: dt.datetime, app_key: str = "",
         delay: float = 1.2, retry_waits=RETRY_WAITS) -> Dict[str, Any]:
    """{"ok": True, "minutes", "lines", ...} or {"ok": False, "error", "status", "retries"}."""
    params = {"date": arrive.strftime("%Y%m%d"), "time": arrive.strftime("%H%M"), "timeIs": "Arriving"}
    if app_key:
        params["app_key"] = app_key
    url = TFL_URL % (urllib.parse.quote(origin), "%.6f,%.6f" % (lat, lon)) + "?" + urllib.parse.urlencode(params)
    retries = 0
    while True:
        try:
            data = http.get_json(url, min_interval=delay)
            break
        except HttpError as e:
            if e.status in RETRY_STATUSES and retries < len(retry_waits):
                http.sleep(retry_waits[retries])
                retries += 1
                continue
            why = str(e.status or "网络错误") + ("，已重试 %d 次" % retries if retries else "")
            return {"ok": False, "error": "TfL 查询失败（%s）" % why, "status": e.status, "retries": retries}
    out = summarize(data)
    out["fetched_at"] = iso(dt.datetime.now(dt.timezone.utc))
    if retries:
        out["retries"] = retries
    return out


def skipped_result() -> Dict[str, Any]:
    return {"ok": False, "error": "TfL 连续 %d 场拒绝查询，这次没再查，下次运行再查" % GIVE_UP_AFTER}


def failure_warning(failed: List[Dict[str, Any]], skipped: int, have_key: bool) -> str:
    """The run warning for the TfL queries that failed this run (failed: their plan() results)."""
    codes = sorted({str(r.get("status") or "网络错误") for r in failed})
    retried = max([r.get("retries") or 0 for r in failed] or [0])
    msg = "TfL 路程有 %d 场没查到（%s%s），这些场次显示「路程未知」，下次运行会再查" % (
        len(failed) + skipped, "、".join(codes) or "拒绝查询", "，每场已重试 %d 次" % retried if retried else "")
    if skipped:
        msg += "；连续 %d 场被拒后，其余 %d 场这次没再查" % (GIVE_UP_AFTER, skipped)
    if "403" in codes and not have_key:
        msg += "。一直 403 的话，可以申请 TfL 免费 app key，填进 config.jsonc 的 travel.tfl_app_key"
    return msg


def estimate_text(minutes: int, lines: str, approx: bool) -> str:
    """The AI's estimate (ai_fill), shown while TfL gives no answer for this event."""
    s = "约 %d 分钟（%s）" % (minutes, lines or "公共交通")
    return s + ("〔AI 估计，路线至区域中心，仅供参考〕" if approx else "〔AI 估计，仅供参考〕")


def estimates_note(n: int) -> str:
    """Added to the TfL warning when the AI's estimates stand in for some of the missing answers."""
    return "；其中 %d 场先用 AI 估计的路程（页面标「AI 估计」），TfL 查到后会换成 TfL 的结果" % n


def text(minutes: Optional[int], lines: List[str], approx: bool, error: Optional[str] = None) -> str:
    if minutes is None:
        return "路程未知（%s）" % (error or "没有坐标")
    route = " → ".join(lines) if lines else "步行"
    s = "约 %d 分钟（%s）" % (minutes, route)
    if approx:
        s += "〔路线至区域中心，仅供参考〕"
    return s
