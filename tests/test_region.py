"""Another region than London, with San Francisco (Luma slug "sf") as the example: what is listed and shown,
no journeys at all (no TfL, no cached or estimated travel time, no 「交通」), what the AI is told, changing the
region back and forth, and the nightly job's clock. And that London stays exactly as it was.

Offline (fake HTTP, a stand-in for Claude), fixed dates, new temp folders, like the other tests."""

import contextlib
import datetime as dt
import io
import json
import os
import re
import tempfile
import time
import types
import unittest
from unittest import mock
from zoneinfo import ZoneInfo

from luma_digest import ai_fill, build, cli, enrichment, output, picks, pipeline, registration, render_html, transit
from luma_digest.config import (DEFAULTS, ConfigError, Paths, deep_merge, load_config, preferences_text, prefs_hash,
                                region_name, strip_comment_lines, travel_enabled)
from luma_digest.enrichment import EnrichmentStore
from luma_digest.http import Http
from luma_digest.util import iso, parse_iso, short_hash, write_json
from tests.test_ai import StandInClaude, items_in
from tests.test_pipeline import (NOW, TEMPLATE, FakeWeb, TflRefusingWeb, dataset, load_json, make_event, new_tmp_dir,
                                 read_text)

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UTC = dt.timezone.utc
LONDON, PACIFIC = ZoneInfo("Europe/London"), ZoneInfo("America/Los_Angeles")

SF_REGION = {"display_name_zh": "旧金山", "city_names": ["san francisco"], "country_code": "US"}
SF_SOURCES = {"city_slug": "sf", "center": {"lat": 37.7749, "lon": -122.4194}, "timezone": "America/Los_Angeles",
              "area_bbox": {"south": 37.70, "north": 37.84, "west": -122.53, "east": -122.35}, "area_name_zh": "旧金山"}
SF = {"region": SF_REGION, "sources": SF_SOURCES}
SF_POINT = (37.7793, -122.4193)
MANCHESTER = {"region": {"display_name_zh": "曼彻斯特", "city_names": ["manchester"], "country_code": "GB"},
              "sources": {"city_slug": "manchester", "center": {"lat": 53.4808, "lon": -2.2426}, "timezone": "Europe/London",
                          "area_bbox": {"south": 53.40, "north": 53.55, "west": -2.35, "east": -2.15},
                          "area_name_zh": "曼彻斯特"}}  # a city in the UK that is not London; the slug is made up
JOURNEY_WORDS = ("route", "transit", "TfL", "路程", "交通", "SW1A", "Central London")  # none of them for Claude


def config(over=None):
    """The config a user has who wrote `over`: from a file, because what was left out matters outside London."""
    return load_config(config_file(over or {}))


CONFIG_FILES = {}  # one for each content: the tests never delete a file, so no more of them than needed


def config_file(over):
    text = json.dumps(over, ensure_ascii=False)
    if text not in CONFIG_FILES:
        fd, CONFIG_FILES[text] = tempfile.mkstemp(prefix="luma-digest-test-", suffix=".jsonc")
        with open(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
    return CONFIG_FILES[text]


def http(web):
    return Http("test", opener=web, sleep=lambda s: None, log=lambda m: None)


def place(event, city, country, coords=True):
    """Move a made-up event to another city; coords=False: Luma gives no point for it."""
    ev = event["entry"]["event"]  # the detail has the same object
    ev["geo_address_info"].update({"city": city, "country_code": country, "address": "1 Market St",
                                   "full_address": "1 Market St, %s" % city})
    if not coords:
        ev["coordinate"] = ev["geo_address_info"]["place_coordinate"] = None
    return event


def sf_event(n, title, start, hours, desc, coords=SF_POINT, **kw):
    return place(make_event(n, title, start, hours, desc, coords=coords or SF_POINT, **kw), "San Francisco", "US",
                 coords is not None)


def sf_dataset():
    """NOW is 04:00 on 3 December in San Francisco; the start times here are UTC, 8 hours ahead of it."""
    return [
        sf_event(51, "SF AI Hackathon", "2026-12-05T17:30:00", 8.5,
                 ["A one-day hackathon. Prizes: $1,000 for the winner, judged by engineers."]),
        sf_event(52, "Co-founder Matching Night for AI startups", "2026-12-09T02:00:00", 3,
                 ["Meet founders and find a co-founder. AI startups pitch to investors."], lists=("city", "topic")),
        sf_event(53, "PyTorch Workshop: hands-on fine-tuning LLMs", "2026-12-09T02:30:00", 2,
                 ["Hands-on workshop for engineers and developers: fine-tuning, inference and evals. AI all evening."]),
        sf_event(54, "AI Meetup in San Jose", "2026-12-10T02:00:00", 2, ["AI talks by engineers."], coords=(37.33, -121.89)),
        sf_event(55, "Holiday Social", "2026-12-11T02:00:00", 3, ["Festive drinks. We may chat about AI."]),
        sf_event(56, "AI breakfast in twenty minutes", "2026-12-03T12:20:00", 2, ["AI talks by engineers. LLM inference."]),
        sf_event(57, "AI Expo (already on)", "2026-12-03T11:00:00", 4, ["AI expo with machine learning demos."]),
    ]


def page_parts(html):
    """(the page's own script, the data it shows). The word 「交通」 proves nothing by itself: an event's text can
    have it too, so the item's label is looked for in the script and its value in the data."""
    data = re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S).group(1)
    script = html[html.index('"use strict"'):html.rindex("</script>")]
    return script, json.loads(data)


class RegionCase(unittest.TestCase):
    def setUp(self):
        self.paths = Paths(new_tmp_dir("region"))
        self.logged = []

    def run_with(self, cfg, web=None, now=NOW, claude=None, **kw):
        """An online run with a FakeWeb, an offline one without."""
        ai = claude and (lambda events, store, at, prefs: ai_fill.fill_events(
            events, cfg, store, at, prefs, claude, log=lambda m: None, sleep=lambda s: None))
        return pipeline.run(self.paths, cfg, http(web) if web else None, now=now, offline=web is None,
                            log=self.logged.append, ai=ai, **kw)["digest"]

    def cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["--home", self.paths.home, *args])
        return code, out.getvalue()


def by_id(digest):
    return {e["api_id"]: e for e in digest["events"]}


def codes(event):
    return {x["code"] for x in event["exclusions"]}


# ---------------------------------------------------------------- no journeys outside London

class NoJourneysTest(RegionCase):
    def old_journeys(self, cfg, minutes=999):
        """What London runs could have left behind for the very events of this run: an unreadable TfL cache (so
        that merely reading it fails) and the AI's estimates."""
        os.makedirs(os.path.dirname(self.paths.transit))
        with open(self.paths.transit, "x", encoding="utf-8") as fh:
            fh.write("not JSON: must not be read")
        store = EnrichmentStore(self.paths.enrichment)
        for e in sf_dataset():
            ev = e["entry"]["event"]
            start = parse_iso(ev["start_at"]).astimezone(ZoneInfo(cfg["sources"]["timezone"]))
            key = transit.cache_key(cfg["travel"]["tfl_from"], SF_POINT[0], SF_POINT[1], start)
            store.set_route(ev["api_id"], key, minutes, "Central line", "Claude 自动", NOW)
        store.save()

    def check_no_journeys(self, d):
        self.assertEqual([d["counts"][k] for k in ("tfl_queries", "tfl_failed", "routes_estimated")], [0, 0, 0])
        self.assertEqual(len(d["events"]), 5)
        for e in d["events"]:
            self.assertEqual((e["transit"], e["tfl_minutes"], e["tfl_lines"], e["transit_estimated"]), ("", None, [], False))
            self.assertNotIn("over_travel_limit", codes(e))
            self.assertNotIn("分钟", e["rule_reason"])
        self.assertIs(d["travel_enabled"], False)
        self.assertFalse([w for w in d["warnings"] if "TfL" in w or "路程" in w], d["warnings"])

    def test_online_offline_and_no_transit_runs(self):
        cfg = config(SF)
        self.old_journeys(cfg)
        web = FakeWeb(sf_dataset(), "sf")
        claude = StandInClaude()
        d = self.run_with(cfg, web, claude=claude)
        self.assertEqual(web.calls["tfl"], 0)
        self.assertEqual(web.calls["listing"], 3, "the sf list is the city list (two pages), then the AI list")
        self.check_no_journeys(d)
        self.assertEqual((d["region_display_name"], d["timezone"]), ("旧金山", "America/Los_Angeles"))
        self.assertTrue(claude.prompts)
        self.assertFalse([it for p in claude.prompts for it in items_in(p) if "route" in it["need"]])
        self.check_no_journeys(self.run_with(cfg, web, NOW + dt.timedelta(minutes=5), no_transit=True))
        self.check_no_journeys(self.run_with(cfg, now=NOW + dt.timedelta(minutes=10)))
        self.check_no_journeys(self.run_with(cfg, now=NOW + dt.timedelta(minutes=10), no_transit=True))
        self.assertEqual(web.calls["tfl"], 0)
        self.assertEqual(read_text(self.paths.transit), "not JSON: must not be read")
        for path in (self.paths.needs, self.paths.page_data):
            self.assertNotIn("路程", read_text(path))
        page = load_json(self.paths.page_data)["EVENTS"]
        self.assertEqual({(e["tr"], e["tm"]) for e in page}, {("", -1)})
        notes = [a["note"] for p in d["picks"] for a in p["alternatives"]]
        self.assertTrue(notes and not [n for n in notes if "分钟" in n], notes)

    def test_the_same_leftovers_do_count_in_london(self):
        # the same events, places and leftovers with the London slug: read and used, so the test above means something
        cfg = config(deep_merge(SF, {"sources": {"city_slug": "london"}}))
        self.old_journeys(cfg)
        web = FakeWeb(sf_dataset())
        with self.assertRaises(json.JSONDecodeError):
            self.run_with(cfg, web, no_transit=True)
        self.paths.transit = os.path.join(self.paths.state, "empty-transit.json")
        d = self.run_with(cfg, web, no_transit=True)
        self.assertEqual(d["counts"]["routes_estimated"], 4)
        self.assertIn("over_travel_limit", codes(by_id(d)["evt-51"]))
        self.assertGreater(self.run_with(cfg, web)["counts"]["tfl_queries"] + web.calls["tfl"], 0)

    def test_exclusions(self):
        now = dt.datetime(2026, 12, 10, 18, 0, tzinfo=UTC)

        def excluded(cfg, minutes_ahead, minutes=None):
            ev = {"slug": "x", "state": registration.OPEN, "restrictions": [], "tfl_minutes": minutes, "ai_relevance": "high",
                  "start_iso": iso(now + dt.timedelta(minutes=minutes_ahead))}
            return [(x["code"], x["label"]) for x in picks.exclusions(ev, cfg, now, {"no": {}})]

        sf, london = config(SF), config()
        self.assertEqual(excluded(sf, 3000, minutes=999), [], "a made-up 999 minutes: still no travel limit")
        self.assertEqual([c for c, _ in excluded(london, 3000, minutes=999)], ["over_travel_limit"])
        # too late: only once it has started, no guess of 30 minutes on the way + 15 to spare
        self.assertEqual(excluded(sf, 1), [])
        self.assertEqual(excluded(sf, 0), [("too_late", "活动已经开始")])
        self.assertEqual(excluded(sf, -30), [("too_late", "活动已经开始")])
        self.assertEqual(excluded(london, 44), [("too_late", "距开始不到 45 分钟，来不及赶到")])
        self.assertEqual(excluded(london, 45), [])

    def test_the_slug_is_fetched_as_it_is_understood(self):
        web = FakeWeb(sf_dataset(), "sf")
        d = self.run_with(config(deep_merge(SF, {"sources": {"city_slug": " SF "}})), web)
        self.assertEqual((web.calls["listing"], web.calls["tfl"]), (3, 0))
        self.assertEqual(load_json(self.paths.listing)["region"]["city_slug"], "sf")
        self.check_no_journeys(d)

    def test_too_late_in_a_run(self):
        by = by_id(self.run_with(config(SF), FakeWeb(sf_dataset(), "sf")))
        self.assertEqual(codes(by["evt-56"]), set(), "starts in 20 minutes")
        self.assertEqual(codes(by["evt-57"]), {"too_late"}, "began an hour ago")


# ---------------------------------------------------------------- what the pages show

class PagesTest(RegionCase):
    def page(self, cfg, events, slug):
        store = EnrichmentStore(self.paths.enrichment)
        store.merge(events[0]["entry"]["event"]["api_id"], {"title_zh": "AI 与交通", "detailed_intro_zh": "讲城市交通。"},
                    "Test", None, "", NOW)
        store.save()
        d = self.run_with(cfg, FakeWeb(events, slug))
        return d, *page_parts(read_text(self.paths.html))

    def test_the_local_page_has_no_journey_item(self):
        d, script, data = self.page(config(SF), sf_dataset(), "sf")
        self.assertIn("交通", json.dumps(data, ensure_ascii=False), "an event about transport keeps its text")
        self.assertNotIn("交通", script, "but no card has the item")
        self.assertNotIn("V.transit", script)
        self.assertIn('kv("场地", V.venue || e.v), kv("餐饮", vlist(V.food || [e.fd])),', script)
        self.assertEqual({v["transit"] for v in data["meta"]["view"].values()}, {""}, "nor the value 「未知」")
        self.assertEqual({e["tr"] for e in data["page"]["EVENTS"]}, {""})
        self.assertEqual(data["meta"]["title"], "旧金山 AI 活动 · 未来两周（2026-12-03）")
        self.assertIn("（旧金山时间）", script)
        html = read_text(self.paths.html)
        self.assertIn("<title>旧金山 AI 活动 · 未来两周（2026-12-03）</title>", html)
        self.assertNotIn("伦敦", html)
        self.assertNotIn("__", re.sub(r"__proto__", "", script), "no placeholder left")
        self.assertEqual(d["generated_at"], "2026-12-03T04:00:00-08:00")
        self.assertEqual({e["recommendation_note"] for e in d["events"]}, {output.RULE_NOTE_NO_TRAVEL})
        self.assertNotIn("路程", output.RULE_NOTE_NO_TRAVEL)

    def test_london_keeps_it(self):
        d, script, data = self.page(config(), dataset(), "london")
        self.assertIn('kv("场地", V.venue || e.v), kv("交通", V.transit || e.tr), kv("餐饮"', script)
        self.assertIn("约 ", data["meta"]["view"]["slug01"]["transit"])
        self.assertIn('.slice(0, 16) + "（伦敦时间）　·　数据来自 luma.com 公开页面"', script)
        self.assertEqual(data["meta"]["title"], "伦敦 AI 活动 · 未来两周（2026-12-03）")
        self.assertFalse({"travel_enabled", "region_display_name"} & set(d), "London's digest.json has no new field")
        self.assertEqual({e["recommendation_note"] for e in d["events"]}, {output.RULE_NOTE})

    def test_a_name_with_quotes_stays_inside_its_string(self):
        name = 'A"b\\</script><b>&'
        d = self.run_with(config(deep_merge(SF, {"region": {"display_name_zh": name}})), FakeWeb(sf_dataset(), "sf"))
        html = read_text(self.paths.html)
        self.assertEqual(html.count("</script>"), 2)
        literal = re.search(r'\+ ("（.*?时间）)', page_parts(html)[0]).group(1)
        self.assertEqual(json.loads(literal + '"'), "（%s时间）" % name)
        tsx = output.fill_tsx(read_text(TEMPLATE), load_json(self.paths.page_data), "2026-12-03", "2026-12-03", 5,
                              d["preferences_text"], name, d["timezone"], False)
        self.assertIn('title="A&quot;b\\&lt;/script&gt;&lt;b&gt;&amp; AI 活动 · 未来两周（2026-12-03）"', tsx)


ITEM = "<span style={k}>%s</span>"


class CardTemplateTest(RegionCase):
    """luma page-tsx goes by what the saved digest says about its region, not by the config of the moment."""

    def tsx(self, cfg_path=None):
        code, text = self.cli(*(["--config", cfg_path] if cfg_path else []), "page-tsx")
        self.assertEqual(code, 0, text)
        return read_text(self.paths.tsx)

    def test_sf(self):
        self.run_with(config(SF), FakeWeb(sf_dataset(), "sf"))
        for cfg in (config_file(SF), config_file({})):  # the second: the config is London's again by now
            tsx = self.tsx(cfg)
            self.assertNotIn(ITEM % "交通", tsx)
            self.assertNotIn("{ev.tr}", tsx)
            self.assertRegex(tsx, r"场地</span>\s+\{ev\.v\}\s+</div>\n        <div>\n          <span style=\{k\}>餐饮</span>")
            self.assertIn('title="旧金山 AI 活动 · 未来两周（2026-12-03）"', tsx)
            self.assertIn("时间均为 America/Los_Angeles。", tsx)
            for word in ("伦敦", "Europe/London", "Central London", "路程", "公共交通"):
                self.assertNotIn(word, tsx)

    def test_london(self):
        self.run_with(config(), FakeWeb(dataset()))
        for cfg in (config_file({}), config_file(SF)):
            tsx = self.tsx(cfg)
            self.assertRegex(tsx, r"<div>\n          <span style=\{k\}>交通</span>\n          \{ev\.tr\}\n        </div>")
            self.assertIn('title="伦敦 AI 活动 · 未来两周（2026-12-03）"', tsx)
            self.assertIn("时间均为 Europe/London。不符合", tsx)
            self.assertIn("收费、需解锁码或路程过远", tsx)

    def test_only_the_journey_item_goes(self):
        template = read_text(TEMPLATE)
        data = {"EVENTS": [], "PICKS": [], "MORE": []}
        london = output.fill_tsx(template, data, "2026-12-03", "x", 0).splitlines()
        other = output.fill_tsx(template, data, "2026-12-03", "x", 0, travel=False).splitlines()
        at = next(i for i, line in enumerate(london) if ITEM % "交通" in line)
        self.assertEqual([line.strip() for line in london[at - 1:at + 3]],
                         ["<div>", ITEM % "交通", "{ev.tr}", "</div>"])
        rest = london[:at - 1] + london[at + 3:]
        self.assertEqual([(a, b) for a, b in zip(rest, other) if a != b and "收费或需解锁码" not in b], [])
        self.assertEqual(len(rest), len(other))

    def test_a_digest_without_the_fields_is_london(self):
        self.run_with(config(SF), FakeWeb(sf_dataset(), "sf"))
        old = Paths(new_tmp_dir("old-digest"))
        digest = load_json(self.paths.digest)
        del digest["travel_enabled"], digest["region_display_name"]
        write_json(old.digest, digest)
        write_json(old.page_data, load_json(self.paths.page_data))
        self.paths = old
        tsx = self.tsx()
        self.assertIn(ITEM % "交通", tsx)
        self.assertIn('title="伦敦 AI 活动 · 未来两周（2026-12-03）"', tsx)

    def test_london_under_another_name(self):
        d = self.run_with(config({"region": {"display_name_zh": "大伦敦"}}), FakeWeb(dataset()))
        self.assertEqual((d.get("region_display_name"), "travel_enabled" in d), ("大伦敦", False))
        self.assertIn('title="大伦敦 AI 活动 ', self.tsx())
        self.assertIn(ITEM % "交通", read_text(self.paths.tsx))

    def test_a_template_without_the_item_is_an_error(self):
        self.run_with(config(SF), FakeWeb(sf_dataset(), "sf"))
        path = os.path.join(new_tmp_dir("template"), "tpl.tsx")
        with open(path, "x", encoding="utf-8") as fh:
            fh.write(read_text(TEMPLATE).replace("交通</span>", "路线</span>"))
        code, text = self.cli("page-tsx", "--template", path)
        self.assertEqual((code, os.path.exists(self.paths.tsx)), (1, False))
        self.assertIn("交通", text)


# ---------------------------------------------------------------- what Claude is told

class PromptTest(RegionCase):
    def test_sf_prompts(self):
        claude = StandInClaude()
        self.run_with(config(SF), FakeWeb(sf_dataset(), "sf"), claude=claude)
        self.assertTrue(claude.prompts)
        for prompt, schema in zip(claude.prompts, claude.schemas):
            self.assertTrue(prompt.startswith("你在帮一位住在旧金山的用户整理 AI 活动。"))
            self.assertIn("结合偏好、报名状态（state_detail）和限制（restrictions）；", prompt)
            self.assertIn("结合偏好和报名状态；", prompt, "the field guide")
            for word in ("伦敦", "London") + JOURNEY_WORDS:
                self.assertNotIn(word, prompt)
            self.assertNotIn("route", json.dumps(schema))
            self.assertTrue(all("transit" not in it for it in items_in(prompt)))
        needs = load_json(self.paths.needs)  # the same for a fill by hand
        self.assertNotIn("路程", needs["field_guide"]["recommendation_reason"])
        self.assertNotIn("Central London", needs["preferences"])

    def test_london_prompt_is_as_before(self):
        claude = StandInClaude()
        self.run_with(config(), TflRefusingWeb(dataset()), claude=claude)
        prompt = claude.prompts[0]
        for text in ("你在帮一位住在伦敦的用户整理 AI 活动。下面 items 里每一项是一场活动，need 是要你补写的内容。\n",
                     "\n   - route：估算从邮编 SW1A 1AA 出发、坐公共交通、", "这是你凭对伦敦交通的了解给的估计，页面会标「AI 估计」。\n",
                     "结合偏好、报名状态（state_detail）、限制（restrictions）和路程；", ', "route": {"minutes": 35, "lines": "…"}}]}\n',
                     "；need 里没有 route 的不写 route。\n", "结合偏好、报名状态和路程；", "从 Central London 出发，公共交通不超过 60 分钟；"):
            self.assertIn(text, prompt)
        self.assertTrue(all("transit" in it for it in items_in(prompt)))
        self.assertIn("route", claude.schemas[0]["properties"]["items"]["items"]["properties"])
        self.assertEqual(load_json(self.paths.needs)["field_guide"], enrichment.FIELD_GUIDE)

    def test_preferences_text(self):
        self.assertEqual(preferences_text(config(SF)), "你的偏好：认识创始人和创业者；动手的 AI 技术内容；有奖金的黑客松。你不是学生；"
                                                       "任何时间都行；每晚精选 5 场，时间互不重叠。")

    def test_preference_hash(self):
        def as_it_always_was(cfg):
            return short_hash({"goals": cfg["goals"], "negative": cfg["negative_signals"],
                               "travel": cfg["travel"]["max_minutes"], "audience": cfg["audience"],
                               "times": cfg["picks"]["available_times"]})

        for over in ({}, {"travel": {"max_minutes": 45}}, {"region": {"display_name_zh": "大伦敦", "country_code": None}},
                     {"sources": {"city_slug": " London ", "area_name_zh": "x"}}):
            self.assertEqual(prefs_hash(config(over)), as_it_always_was(config(over)), over)
        nyc = deep_merge(SF, {"sources": {"city_slug": "nyc"}})
        renamed = deep_merge(SF, {"region": {"display_name_zh": "湾区"}})
        hashes = [prefs_hash(config(over)) for over in ({}, SF, nyc, renamed)]
        self.assertEqual(len(set(hashes)), 4)
        self.assertEqual(prefs_hash(config(deep_merge(SF, {"travel": {"max_minutes": 45}}))), hashes[1])


# ---------------------------------------------------------------- the config

class ConfigTest(unittest.TestCase):
    def load(self, over):
        return load_config(config_file(over))

    def test_london_by_default(self):
        spelled_out = {k: DEFAULTS[k] for k in ("region", "sources")}
        for over in ({}, {"sources": {"days_ahead": 7}}, {"region": {"country_code": None}}, spelled_out,
                     {"region": {"display_name_zh": "大伦敦"}}, {"region": {"display_name_zh": "London"}}):
            cfg = self.load(over)
            self.assertEqual((travel_enabled(cfg), cfg["_warnings"]), (True, []), over)
        self.assertEqual(region_name(self.load({})), "伦敦")
        self.assertTrue(travel_enabled(self.load({"sources": {"city_slug": " London "}})))

    def test_only_the_slug_decides(self):
        cfg = self.load({"region": SF_REGION})  # half a change: the region section alone
        self.assertTrue(travel_enabled(cfg))
        self.assertEqual(len(cfg["_warnings"]), 1)
        for part in ("「旧金山」", "sources.city_slug 还是 london", "抓的仍是伦敦的活动"):
            self.assertIn(part, cfg["_warnings"][0])
        cfg = self.load({"sources": {k: v for k, v in SF_SOURCES.items() if k != "city_slug"}})  # all but the slug
        self.assertTrue(travel_enabled(cfg))
        self.assertEqual(len(cfg["_warnings"]), 1)
        self.assertTrue(cfg["_warnings"][0].startswith(
            "sources.timezone 是 America/Los_Angeles，但 sources.city_slug 还是 london，"), cfg["_warnings"])

    def test_older_configs_with_only_sources(self):
        # with or without the empty region section that install.sh copies from config.example.jsonc
        for over in ({"sources": SF_SOURCES}, {"region": {}, "sources": SF_SOURCES}):
            cfg = self.load(over)
            self.assertEqual((travel_enabled(cfg), region_name(cfg), cfg["_warnings"]), (False, "旧金山", []))
            self.assertIsNone(build.city_rule(cfg), "London's city names do not count for another region")

    def test_what_is_written_counts_as_written(self):
        """Also if it is what London has by default: then it was meant (Manchester is in GB) or gets a hint."""
        for region, country in (({"country_code": "GB"}, "GB"), ({"country_code": " gb "}, "GB"),
                                ({"country_code": "US"}, "US"), ({"country_code": None}, None), ({}, None)):
            cfg = self.load({"region": dict(region, city_names=["manchester"]), "sources": SF_SOURCES})
            self.assertEqual(build.city_rule(cfg), (["manchester"], country), region)
        london = self.load({"region": {"country_code": None}})
        self.assertEqual(build.city_rule(london), (["london", "city of london"], None))
        cfg = self.load({"region": DEFAULTS["region"], "sources": SF_SOURCES})
        self.assertEqual((region_name(cfg), build.city_rule(cfg)), ("伦敦", (["london", "city of london"], "GB")))
        self.assertEqual(len(cfg["_warnings"]), 1)
        self.assertIn("但 region.display_name_zh、region.city_names 还是伦敦的值，", cfg["_warnings"][0])

    def test_the_example_config_has_no_region_values_to_carry_along(self):
        text = read_text(os.path.join(PROJECT, "config.example.jsonc"))
        example = json.loads(strip_comment_lines(text))
        self.assertEqual(example["region"], {})
        cfg = self.load(deep_merge(example, {"sources": SF_SOURCES}))  # a new install, then only sources changed
        self.assertEqual((region_name(cfg), build.city_rule(cfg), cfg["_warnings"]), ("旧金山", None, []))
        # the three settings are there as comments, for San Francisco: valid as soon as the // is taken away
        text = re.sub(r'(?m)^( +)// (?="(display_name_zh|city_names|country_code)":)', r"\1", text)
        self.assertEqual(json.loads(strip_comment_lines(text))["region"], SF_REGION)

    def test_what_still_has_londons_value_is_named(self):
        def named(sources):
            cfg = self.load({"sources": sources})
            return region_name(cfg), [re.findall(r"sources\.(\w+)", w)[1:] for w in cfg["_warnings"]]

        self.assertEqual(named({"city_slug": "sf"}), ("sf", [["center", "timezone", "area_bbox", "area_name_zh"]]),
                         "called sf, not 伦敦")
        self.assertEqual(named({k: v for k, v in SF_SOURCES.items() if k != "timezone"}), ("旧金山", [["timezone"]]))
        self.assertEqual(named(dict(SF_SOURCES, center={"lat": 37.7749})), ("旧金山", [["center"]]),
                         "the longitude left out is London's")

    def test_london_time_is_right_all_over_the_uk(self):
        def named(over):
            return [re.findall(r"(?:sources|region)\.(\w+)", w)[1:] for w in self.load(over)["_warnings"]]

        self.assertEqual(named(MANCHESTER), [])
        half = deep_merge(MANCHESTER, {"sources": {"center": DEFAULTS["sources"]["center"]}})
        self.assertEqual(named(half), [["center"]], "anything else is still named")
        for region in ({}, {"country_code": None}, {"country_code": "IE"}):  # nothing says that it is in the UK
            self.assertEqual(named(dict(MANCHESTER, region=region)), [["timezone"]], region)

    def test_part_of_a_region_section(self):
        cfg = self.load({"region": {"display_name_zh": "湾区"}, "sources": SF_SOURCES})
        self.assertEqual((region_name(cfg), build.city_rule(cfg)), ("湾区", None))
        cfg = self.load({"region": {"city_names": [" San Francisco "]}, "sources": SF_SOURCES})
        self.assertEqual((region_name(cfg), build.city_rule(cfg)), ("旧金山", (["san francisco"], None)), "no GB asked")
        cfg = self.load({"region": {"country_code": "US"}, "sources": SF_SOURCES})
        self.assertIsNone(build.city_rule(cfg))
        cfg = self.load({"region": {"display_name_zh": "湾区"}, "sources": {"city_slug": "sf"}})
        self.assertEqual((region_name(cfg), build.area_name(cfg)), ("湾区", "湾区"))

    def test_mistakes(self):
        for over, part in (({"region": "sf"}, "region 应该是"), ({"region": {"display_name_zh": " "}}, "region.display_name_zh"),
                           ({"region": {"city_names": "san francisco"}}, "region.city_names"),
                           ({"region": {"country_code": 1}}, "region.country_code"),
                           ({"region": None, "sources": SF_SOURCES}, "region 应该是"),
                           ({"region": {"city_names": None}, "sources": SF_SOURCES}, "region.city_names"),
                           ({"sources": {"city_slug": ""}}, "sources.city_slug"),
                           ({"sources": {"timezone": "America/San_Francisco"}}, "America/San_Francisco")):
            with self.assertRaisesRegex(ConfigError, re.escape(part)):
                self.load(over)

    def test_the_example_in_the_guides_works_as_written(self):
        for name in ("README.md", "使用说明.md"):
            blocks = re.findall(r"```jsonc\n(.*?)```", read_text(os.path.join(PROJECT, name)), re.S)
            sf = [b for b in blocks if '"sf"' in b]
            self.assertEqual(len(sf), 1, name)
            over = json.loads("{%s}" % sf[0].strip().rstrip(","))  # pasted in front of the other sections
            self.assertEqual(over, SF, name)
            self.assertEqual(self.load(over)["_warnings"], [])


# ---------------------------------------------------------------- which events belong to the region

class PlacesTest(RegionCase):
    def where(self, cfg, city, country="US"):
        e = place(make_event(1, "AI Night", "2026-12-05T18:00:00", 2, ["AI"]), city, country, coords=False)
        loc = build.location(e["entry"]["event"], cfg)
        return loc["in_area"], loc["unplaced"]

    def test_without_coordinates(self):
        london = config()
        self.assertEqual([self.where(london, *x) for x in (("London", "GB"), ("City of London", "GB"), ("London", "CA"),
                                                           ("Brighton", "GB"), (None, None))],
                         [(True, False), (True, False), (False, False), (False, False), (False, False)])
        old = config({"sources": SF_SOURCES})
        self.assertEqual([self.where(old, *x) for x in (("San Francisco", "US"), ("London", "GB"), (None, None))],
                         [(False, True)] * 3, "no city names to go by: left out, never judged by London's")
        names = config({"region": {"city_names": ["san francisco", "Daly City"]}, "sources": SF_SOURCES})
        self.assertEqual([self.where(names, *x)[0] for x in (("San Francisco", "US"), ("DALY CITY", "US"),
                                                             ("San Francisco", "CO"), ("London", "GB"), (None, "US"))],
                         [True, True, True, False, False])
        full = config(SF)
        self.assertEqual([self.where(full, *x)[0] for x in (("San Francisco", "US"), ("San Francisco", "CO"),
                                                            ("London", "GB"))], [True, False, False])
        anywhere = config({"region": {"city_names": ["san francisco"], "country_code": None}, "sources": SF_SOURCES})
        self.assertEqual([self.where(anywhere, "San Francisco", x) for x in ("US", "CO")], [(True, False)] * 2)

    def test_the_same_city_name_in_two_countries(self):
        # Manchester is in England and in New Hampshire
        def night(n, country):
            return place(make_event(n, "AI Night %d" % n, "2026-12-07T18:00:00", 2, ["AI talks, LLM agents."]),
                         "Manchester", country, coords=False)

        def listed(region):
            self.paths = Paths(new_tmp_dir("region"))
            web = FakeWeb([night(70, "GB"), night(71, "US")], "manchester")
            d = self.run_with(config(dict(MANCHESTER, region=region)), web)
            return sorted(by_id(d)), d["counts"]["outside_area"]

        self.assertEqual(listed({"city_names": ["manchester"], "country_code": "GB"}), (["evt-70"], 1))
        self.assertEqual(listed({"city_names": ["manchester"], "country_code": "US"}), (["evt-71"], 1))
        self.assertEqual(listed({"city_names": ["manchester"], "country_code": None}), (["evt-70", "evt-71"], 0))
        self.assertEqual(listed({"city_names": ["manchester"]}), (["evt-70", "evt-71"], 0), "no country, any country")
        self.assertEqual(listed({"country_code": "GB"}), ([], 2), "a country alone does not place an event")

    def test_a_run_says_how_many_could_not_be_placed(self):
        online = sf_event(62, "AI webinar", "2026-12-06T02:00:00", 2, ["AI webinar, LLM agents."], coords=None)
        online["entry"]["event"]["location_type"] = "online"
        events = sf_dataset() + [sf_event(n, "AI Night %d" % n, "2026-12-07T02:00:00", 2, ["AI talks, LLM agents."],
                                          coords=None) for n in (60, 61)] + [online]
        d = self.run_with(config({"sources": SF_SOURCES}), FakeWeb(events, "sf"))
        told = [w for w in d["warnings"] if "region.city_names" in w]
        self.assertEqual(len(told), 1)
        self.assertTrue(told[0].startswith("有 2 场活动没有坐标，又没配置 region.city_names，没法判断是不是在旧金山，"), told)
        self.assertIn("连同 region.country_code", told[0])
        self.assertTrue(any(told[0] in line for line in self.logged))
        self.assertFalse({"evt-60", "evt-61", "evt-62"} & set(by_id(d)))
        d = self.run_with(config(SF), FakeWeb(events, "sf"))
        self.assertTrue({"evt-60", "evt-61"} <= set(by_id(d)))
        self.assertEqual(d["warnings"], [])
        self.assertEqual(by_id(d)["evt-60"]["transit"], "")

    def test_no_such_hint_without_such_events_or_in_london(self):
        self.assertEqual(self.run_with(config({"sources": SF_SOURCES}), FakeWeb(sf_dataset(), "sf"))["warnings"], [])
        lost = place(make_event(60, "AI Night", "2026-12-07T18:00:00", 2, ["AI talks."]), "Brighton", "GB", coords=False)
        self.paths = Paths(new_tmp_dir("region"))
        self.assertEqual(self.run_with(config(), FakeWeb(dataset() + [lost]))["warnings"], [])

    def test_names_in_the_venue_line(self):
        def venue(cfg, city, country, sublocality=None):
            e = place(make_event(1, "AI Night", "2026-12-05T18:00:00", 2, ["AI"]), city, country)["entry"]["event"]
            e["geo_address_info"].update({"mode": "obfuscated", "sublocality": sublocality})
            return build.location(e, cfg)["venue"].replace("（私密场地，报名后公布）", "")

        london, sf = config(), config(SF)
        self.assertEqual([venue(london, "London", "GB"), venue(london, "London", "GB", "Soho"), venue(london, None, "GB")],
                         ["伦敦", "Soho，伦敦", "伦敦"])
        self.assertEqual(venue(london, "City of London", "GB"), "City of London", "not turned into 伦敦")
        self.assertEqual([venue(sf, "San Francisco", "US", "SoMa"), venue(sf, None, "US"), venue(sf, "London", "GB")],
                         ["SoMa，San Francisco", "旧金山", "London"])
        self.assertEqual(venue(config({"sources": {"city_slug": "sf"}}), None, "US"), "sf", "area_name_zh is still 伦敦")

    def test_a_minimum_of_zero_in_the_tickets_own_currency(self):
        def detail(currency):
            ticket = {"name": "Ticket", "type": "fiat-price", "cents": 1500, "currency": currency, "min_cents": 0,
                      "is_flexible": True}
            return {"ticket_types": [ticket], "ticket_info": {"is_free": False}}

        def note(currency, **kw):
            return registration.classify(detail(currency), None, **kw)["state_detail"]

        self.assertEqual(note("usd", pounds=False), "免费，无需审核（可自选付款金额，最低 $0）")
        self.assertEqual({note("gbp"), note("usd"), note("gbp", pounds=False)}, {"免费，无需审核（可自选付款金额，最低 £0）"})
        e = sf_event(1, "AI Night", "2026-12-05T18:00:00", 2, ["AI"], ti=detail("usd")["ticket_info"],
                     tickets=detail("usd")["ticket_types"])
        for cfg, zero in ((config(SF), "$0"), (config(), "£0")):
            rec = build.build_event(cfg, e["entry"], ["topic"], {"data": e["detail"]["data"]}, UTC)
            self.assertIn("最低 %s）" % zero, rec["state_detail"])


class DaysTest(RegionCase):
    """The window and an event's date go by the region's own days."""

    def test_the_same_moment_is_another_day(self):
        now = dt.datetime(2026, 12, 4, 5, 0, tzinfo=UTC)  # 21:00 on 3 December in San Francisco
        sf, london = build.time_window(config(SF), now), build.time_window(config(), now)
        self.assertEqual((sf["from"], sf["to"], sf["timezone"]), ("2026-12-03", "2026-12-17", "America/Los_Angeles"))
        self.assertEqual((london["from"], london["to"]), ("2026-12-04", "2026-12-18"))
        self.assertEqual(build.window_bounds(sf), (dt.datetime(2026, 12, 3, 8, tzinfo=UTC), dt.datetime(2026, 12, 18, 8, tzinfo=UTC)))

    def test_a_run_late_in_the_evening(self):
        now = dt.datetime(2026, 12, 4, 5, 0, tzinfo=UTC)
        desc = ["AI talks by engineers. LLM inference."]
        events = [sf_event(1, "AI Night, last evening of the window", "2026-12-18T07:30:00", 0.4, desc),  # 17 Dec 23:30
                  sf_event(2, "AI Night, the day after", "2026-12-18T08:00:00", 1, desc),  # 18 Dec 00:00
                  sf_event(3, "AI Evening", "2026-12-06T02:00:00", 7, desc)]  # Saturday 5 Dec 18:00–01:00
        d = self.run_with(config(SF), FakeWeb(events, "sf"), now=now)
        by = by_id(d)
        self.assertEqual((sorted(by), d["counts"]["outside_window"]), (["evt-01", "evt-03"], 1))
        e = by["evt-03"]
        self.assertEqual((e["date"], e["weekday"], e["start"], e["end"], e["end_date"], e["ends_next_day"], e["start_iso"]),
                         ("2026-12-05", "周六", "18:00", "01:00", "2026-12-06", True, "2026-12-05T18:00:00-08:00"))
        self.assertEqual((d["window"]["to"], d["generated_at"]), ("2026-12-17", "2026-12-03T21:00:00-08:00"))
        self.assertEqual(os.listdir(self.paths.history), ["2026-12-03.json"])


# ---------------------------------------------------------------- changing the region

MIXED = "上次联网抓取的是 %s（%s）地区，现在配置是 %s（%s）地区"
LONDON_TO_SF = MIXED % ("london", "Europe/London", "sf", "America/Los_Angeles")
SF_TO_LONDON = MIXED % ("sf", "America/Los_Angeles", "london", "Europe/London")


class ChangeTest(RegionCase):
    def check_told(self, d, text):
        told = [w for w in d["warnings"] if w.startswith("上次联网抓取的是")]
        self.assertEqual(len(told), 1, d["warnings"])
        self.assertTrue(told[0].startswith(text) and "luma run" in told[0], told)
        self.assertTrue(any(told[0] in line for line in self.logged), "in the log")
        self.assertIn(told[0], page_parts(read_text(self.paths.html))[1]["meta"]["warnings"], "on the page")

    def check_quiet(self, d):
        self.assertEqual(d["warnings"], [])

    def test_there_and_back(self):
        london, sf = config(), config(SF)
        web, sf_web = FakeWeb(dataset()), FakeWeb(sf_dataset(), "sf")
        hour = dt.timedelta(hours=1)
        self.check_quiet(self.run_with(london, web, claude=StandInClaude()))
        self.assertEqual(load_json(self.paths.listing)["region"], {"city_slug": "london", "timezone": "Europe/London"})
        self.check_quiet(self.run_with(london, now=NOW + hour))
        journeys = read_text(self.paths.transit)

        self.check_told(self.run_with(sf, now=NOW + hour), LONDON_TO_SF)
        d = self.run_with(sf, sf_web, now=NOW + 2 * hour, claude=StandInClaude())
        self.check_quiet(d)
        self.assertEqual(sorted(by_id(d)), ["evt-51", "evt-52", "evt-53", "evt-56", "evt-57"], "no London event left")
        self.assertEqual(load_json(self.paths.listing)["region"], {"city_slug": "sf", "timezone": "America/Los_Angeles"})
        self.check_quiet(self.run_with(sf, now=NOW + 2 * hour))
        self.assertEqual((sf_web.calls["tfl"], read_text(self.paths.transit)), (0, journeys), "London's journeys are kept")

        self.check_told(self.run_with(london, now=NOW + 3 * hour), SF_TO_LONDON)
        again = StandInClaude()
        back = self.run_with(london, web, now=NOW + 4 * hour, claude=again)
        self.assertEqual((again.prompts, back["counts"]["tfl_queries"]), ([], 0), "stars and journeys still hold")

        self.paths = Paths(new_tmp_dir("stayed"))  # the same runs without San Francisco in between
        self.run_with(london, web, claude=StandInClaude())
        stayed = self.run_with(london, web, now=NOW + 4 * hour, claude=StandInClaude())
        self.assertEqual(json.dumps(back), json.dumps(stayed))

    def test_stars_given_for_one_region_are_not_used_in_another(self):
        # the same event in both lists (an online one, say)
        both = [make_event(1, "AI Agents webinar", "2026-12-08T18:00:00", 1, ["AI webinar about LLM agents."])]
        both[0]["entry"]["event"]["location_type"] = "online"
        london, sf = (config(deep_merge(c, {"sources": {"include_online": True}})) for c in ({}, SF))
        d = self.run_with(london, FakeWeb(both), claude=StandInClaude())
        self.assertEqual(by_id(d)["evt-01"]["recommendation_source"], "ai")
        d = self.run_with(sf, FakeWeb(both, "sf"))
        e = by_id(d)["evt-01"]
        self.assertEqual((e["recommendation_source"], e["needs_enrichment"], e["needs_enrichment_why"]),
                         ("rule", ["judgement"], ["偏好已更新，需要重新评分"]))
        self.assertTrue(e["title_zh"], "the Chinese text does not depend on the region")
        self.assertEqual(e["transit"], "", "not even 「线上活动，无需出行」")
        self.assertEqual(by_id(self.run_with(london, FakeWeb(both)))["evt-01"]["recommendation_source"], "ai")

    def test_only_the_timezone_changed(self):
        self.run_with(config(deep_merge(SF, {"sources": {"timezone": "America/New_York"}})), FakeWeb(sf_dataset(), "sf"))
        self.check_told(self.run_with(config(SF)), MIXED % ("sf", "America/New_York", "sf", "America/Los_Angeles"))

    def test_a_listing_from_before_regions_is_londons(self):
        self.run_with(config(), FakeWeb(dataset()))
        old = load_json(self.paths.listing)
        del old["region"]
        self.paths = Paths(new_tmp_dir("old-listing"))
        write_json(self.paths.listing, old)
        self.check_quiet(self.run_with(config()))
        self.check_told(self.run_with(config(SF)), LONDON_TO_SF)

    def test_merging_and_feedback_say_so_too(self):
        # both rebuild the page offline by themselves
        self.run_with(config(), FakeWeb(dataset()))
        folder, sf = new_tmp_dir("change"), config_file(SF)
        for name, text, args in (("marks.txt", "想去（1）\nhttps://luma.com/slug02\n", ["feedback"]),
                                 ("fill.json", json.dumps({"evt-03": {"title_zh": "工作坊"}}), ["merge-enrichment"])):
            path = os.path.join(folder, name)
            with open(path, "x", encoding="utf-8") as fh:
                fh.write(text)
            code, said = self.cli("--config", sf, *args, path)
            self.assertEqual(code, 0)
            self.assertIn("  提示：" + LONDON_TO_SF, said)
            self.assertIn(LONDON_TO_SF, read_text(self.paths.html))

    def test_a_marked_event_is_shown_in_the_regions_time(self):
        self.run_with(config(), FakeWeb(dataset()))
        write_json(self.paths.feedback, {"want": {"slug02": by_id(load_json(self.paths.digest))["evt-02"]}, "no": {}})
        times = [self.run_with(cfg, FakeWeb(events, slug))["committed"][0]["start_iso"]
                 for cfg, events, slug in ((config(), dataset(), "london"), (config(SF), sf_dataset(), "sf"))]
        self.assertEqual(times, ["2026-12-08T18:00:00+00:00", "2026-12-08T10:00:00-08:00"], "one moment, two clocks")


# ---------------------------------------------------------------- the nightly job

SLOTS = [(17, 50), (18, 30), (19, 30), (20, 30), (21, 30), (22, 30)]  # install.sh: the Mac's own time


class FrozenDatetime(dt.datetime):
    """now() is the moment `stamp`: by this computer's clock, or in the timezone asked for."""
    stamp = 0.0

    @classmethod
    def now(cls, tz=None):
        return dt.datetime.fromtimestamp(cls.stamp, tz)


@unittest.skipUnless(hasattr(time, "tzset"), "needs time.tzset")
class NightlyTest(unittest.TestCase):
    """launchd starts `nightly` by the Mac's clock. For London run_after is London's time wherever the Mac is, as it
    always was; for any other region it is the Mac's time. The Mac's timezone here is really set (TZ), not mocked."""

    def setUp(self):
        self.home = new_tmp_dir("nightly")
        self.titles, self.said = [], []
        self.addCleanup(time.tzset)  # after the next line's cleanup has put TZ back
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)

    def record(self, day):
        return os.path.join(self.home, "state", "history", "%s.json" % day)

    def nightly(self, over, now, fails=()):
        """Start the job at `now` on a Mac in now's timezone; returns whether it really ran, self.said is its log."""
        os.environ["TZ"] = now.tzinfo.key
        time.tzset()
        FrozenDatetime.stamp = now.timestamp()
        ran = []

        def run(paths, cfg, _http, log=None, ai=None):  # what pipeline.run leaves behind for the next slot
            ran.append(now)
            if now in fails:
                raise RuntimeError("no network")
            at = now.astimezone(ZoneInfo(cfg["sources"]["timezone"]))
            write_json(os.path.join(paths.history, at.strftime("%Y-%m-%d.json")), {"status": "ok", "run_at": iso(at)})
            return {"counts": {"picks": 1, "new": 1, "events": 1}}

        out = io.StringIO()
        with mock.patch.object(cli, "dt", types.SimpleNamespace(**dict(vars(dt), datetime=FrozenDatetime))), \
                mock.patch.object(cli.pipeline, "run", run), mock.patch.object(cli, "summary_lines", lambda res: []), \
                mock.patch.object(cli, "_notify", lambda cfg, title, message: self.titles.append(title)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            cli.main(["--home", self.home, "--config", over, "nightly"])
        self.said = [line.split("] ", 1)[1] for line in out.getvalue().splitlines()]
        return bool(ran)

    def slots(self, over, mac, day, fails=()):
        """The slots of one evening on which the job really ran."""
        times = [dt.datetime(2026, 12, day, h, m, tzinfo=ZoneInfo(mac)) for h, m in SLOTS]
        return [(t.hour, t.minute) for t in times if self.nightly(over, t, [times[i] for i in fails])]

    # -- London

    def test_london_on_a_mac_in_london(self):
        london = config_file({})
        write_json(self.record("2026-12-03"), {"status": "ok", "run_at": "2026-12-03T10:00:00+00:00"})
        with open(self.record("2026-12-02"), "x", encoding="utf-8") as fh:
            fh.write("not JSON: only the day's own record is read")
        self.assertEqual(self.slots(london, "Europe/London", 3), [(17, 50)], "a run in the morning does not count")
        self.assertEqual(self.slots(london, "Europe/London", 4, fails=(0,)), [(17, 50), (18, 30)])
        self.assertEqual(set(self.titles), {"伦敦 AI 活动"})

    def test_london_goes_by_london_time_wherever_the_mac_is(self):
        london = config_file({})
        for mac, evening in (("America/Los_Angeles", []),  # the slots are 01:50–06:30 in London: before 17:45, never run
                             ("Asia/Shanghai", []),  # 09:50–14:30
                             ("America/New_York", [(17, 50)])):  # 22:50, 23:30, then 00:30–03:30 of the next day
            self.home = new_tmp_dir("nightly")
            for day in (3, 4, 5):
                self.assertEqual(self.slots(london, mac, day), evening, (mac, day))
                self.assertEqual(self.said, ["还没到 17:45，这次不运行。"], "the last slot")

    def test_london_is_exactly_as_it_was_before_other_regions(self):
        def as_it_always_was(now):
            """(whether it runs, the first line of its log), as cmd_nightly decided it in commit 16c074f."""
            now = now.astimezone(LONDON)
            if (now.hour, now.minute) < (17, 45):
                return False, "还没到 17:45，这次不运行。"
            path = self.record(now.strftime("%Y-%m-%d"))
            if not os.path.exists(path):
                return True, "开始每日运行（luma_digest %s，配置 %s）" % (cli.__version__, london)
            at = parse_iso(load_json(path)["run_at"]).astimezone(LONDON)
            if at.date() == now.date() and (at.hour, at.minute) >= (17, 45):
                return False, "今天 %02d:%02d 已经成功运行过，这次跳过。" % (at.hour, at.minute)
            return True, "今天 %02d:%02d 手动运行过，那是 17:45 之前，傍晚这次照常运行。" % (at.hour, at.minute)

        london, cases = config_file({}), set()
        for mac in ("America/Los_Angeles", "Asia/Shanghai"):
            for first in (dt.datetime(2026, 12, 3, 0, 10, tzinfo=UTC),
                          dt.datetime(2026, 10, 24, 0, 10, tzinfo=UTC)):  # the clocks go back in London on the 25th
                self.home = new_tmp_dir("nightly")
                by_hand = first + dt.timedelta(days=1, hours=9)
                write_json(self.record(by_hand.strftime("%Y-%m-%d")), {"status": "ok", "run_at": iso(by_hand)})
                for minutes in range(0, 3 * 24 * 60, 50):  # started every 50 minutes for three days
                    now = (first + dt.timedelta(minutes=minutes)).astimezone(ZoneInfo(mac))
                    expected = as_it_always_was(now)
                    self.assertEqual((self.nightly(london, now), self.said[0]), expected, now)
                    cases.add((expected[0], expected[1][:2]))
        self.assertEqual(cases, {(False, "还没"), (False, "今天"), (True, "今天"), (True, "开始")}, "all came up")

    # -- other regions

    def test_a_mac_in_london_with_a_region_eight_hours_behind(self):
        sf = config_file(SF)
        self.assertFalse(self.nightly(sf, dt.datetime(2026, 12, 3, 9, 0, tzinfo=LONDON)), "at login in the morning")
        for day in (3, 4, 5):  # 17:50 in London is 09:50 in San Francisco: it used to be skipped every time
            self.assertEqual(self.slots(sf, "Europe/London", day), [(17, 50)])
            self.assertEqual(self.said, ["今天 17:50 已经成功运行过，这次跳过。"], "the Mac's time")
        self.assertEqual(set(self.titles), {"旧金山 AI 活动"})

    def test_a_failed_slot_is_tried_again(self):
        self.assertEqual(self.slots(config_file(SF), "Europe/London", 3, fails=(0, 1)), [(17, 50), (18, 30), (19, 30)])

    def test_the_regions_midnight_in_the_middle_of_the_evening(self):
        def region(slug, zone):
            return config_file({"sources": {"city_slug": slug, "timezone": zone}})

        tokyo = region("tokyo", "Asia/Tokyo")
        for over, mac in ((region("paris", "Europe/Paris"), "America/New_York"),  # 18:00 there is midnight in Paris
                          (region("sydney", "Australia/Sydney"), "Asia/Shanghai"),  # 21:00 there is midnight in Sydney
                          (tokyo, "Europe/London"), (tokyo, "Europe/Athens")):
            self.home = new_tmp_dir("nightly")
            for day in (3, 4, 5):
                self.assertEqual(self.slots(over, mac, day), [(17, 50)], (mac, day))

    def test_the_macs_clock_changes_between_two_starts(self):
        """An earlier run was at the time the Mac's clock showed then, not at the one today's offset makes of it."""
        sf = config_file(dict(SF, schedule={"run_after": "00:00"}))

        def ran(*starts):
            self.home = new_tmp_dir("nightly")
            return [self.nightly(sf, dt.datetime(2026, *start, tzinfo=LONDON)) for start in starts]

        # back on 25 October: with the evening's offset, the run at 00:10 would have been at 23:10 the day before
        self.assertEqual(ran((10, 25, 0, 10), (10, 25, 0, 50), (10, 25, 17, 50)), [True, False, False])
        self.assertEqual(self.said, ["今天 00:10 已经成功运行过，这次跳过。"])
        self.assertEqual(ran((10, 25, 0, 10), (10, 25, 22, 30), (10, 26, 0, 10), (10, 26, 17, 50)),
                         [True, False, True, False])
        # forward on 29 March: with that day's offset, the run at 23:30 would have been at 00:30 the day after
        self.assertEqual(ran((3, 28, 23, 30), (3, 29, 17, 50), (3, 29, 22, 30)), [True, True, False])

    def test_records_without_a_time(self):
        # old records have no run_at: today's counts as this evening's run (as before), yesterday's does not
        for over in ({}, SF):
            for day, runs in (("2026-12-04", False), ("2026-12-03", True)):
                self.home = new_tmp_dir("nightly")
                write_json(self.record(day), {"status": "ok"})
                now = dt.datetime(2026, 12, 4, 17, 50, tzinfo=LONDON)
                self.assertEqual(self.nightly(config_file(over), now), runs, day)


class RenderTest(unittest.TestCase):
    def test_a_digest_from_before_regions_renders_as_londons(self):
        digest = {"generated_at": "2026-12-03T12:00:00+00:00", "counts": {}, "warnings": [], "low_relevance": [],
                  "committed": [], "events": []}
        script, data = page_parts(render_html.render(digest, {"EVENTS": [], "PICKS": [], "MORE": []}))
        self.assertIn('kv("交通"', script)
        self.assertEqual(data["meta"]["title"], "伦敦 AI 活动 · 未来两周（2026-12-03）")


if __name__ == "__main__":
    unittest.main()
