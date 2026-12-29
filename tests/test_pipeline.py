"""End-to-end test with synthetic Luma/TfL data behind a fake HTTP layer (no network)."""

import contextlib
import copy
import datetime as dt
import io
import json
import math
import os
import re
import tempfile
import unittest
import urllib.error
import urllib.parse

from luma_digest import cli, feedback, output, pipeline, transit
from luma_digest.config import DEFAULTS, Paths, deep_merge, prefs_hash
from luma_digest.enrichment import EnrichmentStore
from luma_digest.http import Http

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(os.path.dirname(HERE), "templates", "page-picks-tpl.tsx")
NOW = dt.datetime(2026, 12, 3, 12, 0, tzinfo=dt.timezone.utc)  # Thursday
CENTER = (51.515, -0.12)


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def read_text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def new_tmp_dir(tag):
    # The tests never delete their own temp folders (the project's rule: nothing is deleted without
    # asking). The folders sit in the system temp folder, which macOS clears by itself.
    return tempfile.mkdtemp(prefix="luma-digest-test-%s-" % tag)


def doc(*paras):
    return {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": p}]} for p in paras]}


def make_event(n, title, start, hours, desc, lists=("topic",), cats=("ai",), tickets=None, ti=None, coords=CENTER,
               questions=None):
    s = dt.datetime.fromisoformat(start).replace(tzinfo=dt.timezone.utc)
    e = s + dt.timedelta(hours=hours)
    ev = {"api_id": "evt-%02d" % n, "url": "slug%02d" % n, "name": title,
          "start_at": s.strftime("%Y-%m-%dT%H:%M:%S.000Z"), "end_at": e.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
          "location_type": "offline", "geo_address_visibility": "public", "timezone": "Europe/London",
          "coordinate": {"latitude": coords[0], "longitude": coords[1]},
          "geo_address_info": {"mode": "shown", "city": "London", "country_code": "GB", "address": "Venue %d" % n,
                               "full_address": "Venue %d, 1 Test St, London" % n,
                               "place_coordinate": {"latitude": coords[0], "longitude": coords[1]}}}
    ti = ti or {"is_free": True, "is_sold_out": False, "require_approval": True, "spots_remaining": None,
                "is_near_capacity": False}
    entry = {"event": ev, "hosts": [{"name": "Host %d" % n}], "calendar": {"name": "Cal %d" % n}, "ticket_info": ti,
             "registration_availability": "open", "waitlist_active": False, "guest_count": 10 * n}
    detail = {"kind": "event", "data": {
        "api_id": ev["api_id"], "event": ev, "description_mirror": doc(*desc), "ticket_info": ti,
        "ticket_types": tickets or [{"name": "Standard", "type": "free", "require_approval": ti["require_approval"]}],
        "registration_questions": questions or [{"label": "What is your LinkedIn?", "required": True,
                                                 "question_type": "linkedin"}],
        "categories": [{"slug": c} for c in cats], "show_unlock_code_option": False,
        "has_available_ticket_types": True, "phone_number_requirement": None, "guest_count": 10 * n,
        "sold_out": False, "waitlist_active": False}}
    return {"lists": lists, "entry": entry, "detail": detail}


def dataset():
    paid = {"is_free": False, "is_sold_out": False, "require_approval": False, "spots_remaining": 3,
            "price": {"cents": 2000, "currency": "gbp"}}
    return [
        make_event(1, "London AI Hackathon", "2026-12-05T09:30:00", 8.5,
                   ["A one-day hackathon. Prizes: $1,000 for the winner, judged by engineers.",
                    "Teams of up to 4. Pizza and drinks."]),
        make_event(2, "Co-founder Matching Night for AI startups", "2026-12-08T18:00:00", 3,
                   ["Meet founders and find a co-founder. AI startups pitch to investors. Drinks."],
                   lists=("city", "topic"),
                   ti={"is_free": True, "is_sold_out": False, "require_approval": False, "spots_remaining": 20}),
        make_event(3, "PyTorch Workshop: hands-on fine-tuning LLMs", "2026-12-08T18:30:00", 2,
                   ["Hands-on workshop for engineers and developers: fine-tuning, inference and evals in production.",
                    "Bring a laptop. AI all evening."]),
        make_event(4, "Women in AI breakfast", "2026-12-09T08:00:00", 1.5, ["AI breakfast for women building careers."]),
        make_event(5, "Wine Tasting Social", "2026-12-04T19:00:00", 2, ["Lovely wines."], lists=("city",),
                   cats=("food",)),
        make_event(6, "AI Leaders Dinner (invite only)", "2026-12-10T19:00:00", 3,
                   ["A private dinner for senior AI leaders. AI strategy and governance."]),
        make_event(7, "Christmas Social", "2026-12-11T18:00:00", 3, ["Festive drinks. We may chat about AI."]),
        make_event(8, "AI Agents Workshop", "2026-12-12T10:00:00", 3,
                   ["Hands-on AI agents workshop for developers. LLM tooling."], ti=paid,
                   tickets=[{"name": "Standard", "type": "fiat-price", "cents": 2000, "currency": "gbp"}]),
        make_event(9, "AI Meetup East", "2026-12-13T14:00:00", 3,
                   ["AI talks by engineers. Machine learning and LLM inference."], coords=(51.69, 0.30)),
        make_event(10, "AI </script><script>alert(1)</script> Night", "2026-12-14T18:00:00", 2,
                   ["<!-- AI --> talk about AI and LLMs with engineers"]),
        make_event(11, "AI Christmas Conference", "2026-12-25T09:00:00", 8, ["AI AI AI"]),
        make_event(12, "AI Expo (already on)", "2026-12-03T11:00:00", 4, ["AI expo with machine learning demos."]),
    ]


class FakeWeb:
    def __init__(self, events, city_slug="london"):
        self.events = events
        self.city_slug = city_slug  # the configured city: its slug gives the city list, any other one a topic's
        self.calls = {"listing": 0, "detail": 0, "tfl": 0}

    def __call__(self, req, timeout):
        u = urllib.parse.urlparse(req.full_url)
        q = dict(urllib.parse.parse_qsl(u.query))
        if u.path.endswith("get-paginated-events"):
            self.calls["listing"] += 1
            tag = "city" if q["slug"] == self.city_slug else "topic"
            entries = [copy.deepcopy(e["entry"]) for e in self.events if tag in e["lists"]]
            if tag == "city":  # two pages, to exercise the cursor
                if q.get("pagination_cursor") == "p2":
                    return {"entries": entries[1:], "has_more": False, "next_cursor": None}
                return {"entries": entries[:1], "has_more": True, "next_cursor": "p2"}
            return {"entries": entries, "has_more": False, "next_cursor": None}
        if u.path == "/url":
            self.calls["detail"] += 1
            for e in self.events:
                if e["entry"]["event"]["url"] == q["url"]:
                    return copy.deepcopy(e["detail"])
            raise urllib.error.HTTPError(req.full_url, 404, "not found", {}, io.BytesIO(b""))
        if "tfl.gov.uk" in u.netloc:
            self.calls["tfl"] += 1
            lat, lon = map(float, u.path.split("/to/")[1].split(","))
            mins = int(15 + math.hypot((lat - 51.5155) * 111, (lon + 0.2247) * 69) * 2.5)
            return {"journeys": [{"duration": mins, "legs": [{"mode": {"id": "walking"}},
                                                             {"mode": {"id": "tube"}, "routeOptions": [{"name": "Central"}]}]}]}
        raise AssertionError("unexpected url %s" % req.full_url)


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.paths = Paths(new_tmp_dir("pipeline"))
        self.cfg = deep_merge(DEFAULTS, {})
        self.cfg["_warnings"] = []
        self.web = FakeWeb(dataset())
        self.http = Http("test", opener=self.web, sleep=lambda s: None, log=lambda m: None)

    def run_online(self, now=NOW):
        return pipeline.run(self.paths, self.cfg, self.http, now=now, log=lambda m: None)

    def run_offline(self, now=NOW):
        return pipeline.run(self.paths, self.cfg, None, now=now, offline=True, log=lambda m: None)

    def test_full_run(self):
        res = self.run_online()
        d = res["digest"]
        c = d["counts"]
        self.assertEqual(self.web.calls["listing"], 3)
        self.assertEqual((c["not_ai"], c["ai_low"], c["outside_window"]), (1, 1, 1))
        by = {e["api_id"]: e for e in d["events"]}
        self.assertNotIn("evt-05", by)
        self.assertNotIn("evt-11", by)
        self.assertEqual([x["api_id"] for x in d["low_relevance"]], ["evt-07"])

        codes = {k: {x["code"] for x in by[k]["exclusions"]} for k in by}
        # women_events_ok is on by default (Kimi's review, item 3): noted on the card, not excluded
        self.assertNotIn("women_only", codes["evt-04"])
        self.assertEqual([(r["kind"], r["applies"]) for r in by["evt-04"]["restrictions"]], [("women", False)])
        self.assertTrue({"executive_only", "invite_only"} <= codes["evt-06"])
        self.assertIn("paid", codes["evt-08"])
        self.assertIn("over_travel_limit", codes["evt-09"])
        self.assertIn("too_late", codes["evt-12"])

        picks = [p["api_id"] for p in d["picks"]]
        self.assertIn("evt-01", picks)
        self.assertEqual(len({"evt-02", "evt-03"} & set(picks)), 1, "two overlapping events must not both be picked")
        pair = next(p for p in d["picks"] if p["api_id"] in ("evt-02", "evt-03"))
        other = ({"evt-02", "evt-03"} - {pair["api_id"]}).pop()
        self.assertIn(other, [a["api_id"] for a in pair["alternatives"]], "the clashing event becomes an alternative")
        for p in d["picks"]:
            self.assertFalse(by[p["api_id"]]["exclusions"] and any(
                x["code"] != "waitlist" for x in by[p["api_id"]]["exclusions"]))
        hack = by["evt-01"]
        self.assertTrue(hack["competition"])
        self.assertIn("现金奖 $1,000", hack["recommendation_reason"])
        self.assertEqual((hack["prize"]["kind"], hack["prize"]["label"]), ("cash", "现金奖 $1,000"))
        self.assertIsNone(by["evt-08"]["prize"]["kind"], "a ticket price is not a prize")
        self.assertEqual(hack["recommendation_source"], "rule")
        self.assertTrue(hack["transit"].startswith("约 "))
        for key in ("title_en", "title_zh", "state", "state_detail", "transit", "tfl_minutes",
                    "registration_questions_full", "recommendation_stars", "recommendation_reason",
                    "hosts_and_sponsors", "audience_and_capacity", "new", "competition_detail", "guests", "food"):
            self.assertIn(key, hack)
        self.assertEqual(by["evt-02"]["state"], "免费直接报")
        self.assertEqual(by["evt-08"]["state"], "收费")

        needs = load_json(self.paths.needs)
        self.assertEqual(needs["count"], len(d["events"]))
        self.assertIn("title_zh", needs["items"][0]["fill"])

        html = read_text(self.paths.html)
        self.assertEqual(html.count("</script>"), 2, "event text must not be able to close the data block")
        self.assertNotIn("<!-- AI", html)
        for removed in ("口径：", "只读，不会报名", "时间互不重叠", "可以报"):  # texts the user asked to drop
            self.assertNotIn(removed, html)
        self.assertIn("现金奖 $1,000", html)

        page = load_json(self.paths.page_data)
        if os.path.exists(TEMPLATE):
            tpl = read_text(TEMPLATE)
            body = re.search(r"type Ev = \{(.*?)\};", tpl, re.S).group(1)
            req = {n for n, q in re.findall(r"(\w+)(\??):", body) if not q}
            opt = {n for n, q in re.findall(r"(\w+)(\??):", body) if q}
            for ev in page["EVENTS"]:
                self.assertTrue(req <= set(ev) <= req | opt, set(ev) ^ req)
            tsx = output.fill_tsx(tpl, page, "2026-12-03", "2026-12-03", len(page["EVENTS"]))
            self.assertNotIn("__EVENTS__", tsx)
            self.assertIn('const TODAY = "2026-12-03";', tsx)
            filled = output.fill_tsx(tpl, page, "2026-12-03", "2026-12-03", len(page["EVENTS"]), "你的偏好：{测试}。")
            self.assertIn('{"你的偏好：{测试}。"}下面的精选和匹配度', filled)
            self.assertNotIn("线上活动可以", filled)

    def test_incremental_second_run_and_offline(self):
        self.run_online()
        first_details = self.web.calls["detail"]
        seen_before = load_json(self.paths.seen)
        res = self.run_online(NOW + dt.timedelta(hours=1))
        self.assertEqual(self.web.calls["detail"], first_details, "unchanged events must come from the cache")
        self.assertEqual(res["counts"]["tfl_queries"], 0)
        self.assertEqual(res["counts"]["new"], 0)
        # a change in the listing (sold out) triggers a refresh of that one detail
        self.web.events[0]["entry"]["ticket_info"]["is_sold_out"] = True
        self.web.events[0]["entry"]["registration_availability"] = "waitlist"
        self.web.events[0]["entry"]["waitlist_active"] = True
        res = self.run_online(NOW + dt.timedelta(hours=2))
        self.assertEqual(self.web.calls["detail"], first_details + 1)
        by = {e["api_id"]: e for e in res["digest"]["events"]}
        self.assertEqual(by["evt-01"]["state"], "已满可候补")
        seen_mid = load_json(self.paths.seen)
        self.run_offline(NOW + dt.timedelta(hours=3))
        self.assertEqual(load_json(self.paths.seen), seen_mid)
        self.assertEqual(set(seen_before), set(seen_mid))

    def test_feedback_and_enrichment(self):
        self.run_online()
        d = load_json(self.paths.digest)
        known = {e["slug"]: e for e in d["events"]}
        text = "想去（1）\nX（Y）\n12月8日\nhttps://luma.com/slug02\n\n不感兴趣（1）\nA（B）\nhttps://luma.com/slug01\n"
        parsed = feedback.parse(text)
        self.assertEqual(parsed, {"want": ["slug02"], "no": ["slug01"]})
        feedback.apply(self.paths.feedback, parsed, known, NOW.date())
        res = self.run_offline()
        by = {e["api_id"]: e for e in res["digest"]["events"]}
        picks = [p["api_id"] for p in res["digest"]["picks"]]
        self.assertIn("disliked", {x["code"] for x in by["evt-01"]["exclusions"]})
        self.assertNotIn("evt-01", picks)
        self.assertNotIn("evt-02", picks, "a liked event is a commitment, not a pick")
        self.assertNotIn("evt-03", picks, "picks must avoid the time of a liked event")
        self.assertEqual([c["slug"] for c in res["digest"]["committed"]], ["slug02"])

        store = EnrichmentStore(self.paths.enrichment)
        desc_hash = None  # unknown here; the next run adopts the current one (baseline_desc_hash)
        warnings = store.merge("evt-03", {"title_zh": "PyTorch 动手工作坊", "detailed_intro_zh": "介绍",
                                          "recommendation_stars": 5, "recommendation_reason": "AI 写的理由",
                                          "format": ["工作坊", "瞎写"]}, "TestAI", desc_hash, prefs_hash(self.cfg), NOW,
                               by["evt-03"]["state"])
        self.assertTrue(warnings)
        store.save()
        res = self.run_offline()
        e3 = {e["api_id"]: e for e in res["digest"]["events"]}["evt-03"]
        self.assertEqual((e3["title_zh"], e3["recommendation_source"], e3["recommendation_stars"]),
                         ("PyTorch 动手工作坊", "ai", 5))
        self.assertEqual(e3["format"], ["工作坊"])
        # changing preferences makes the AI judgement stale -> rule score again, facts kept
        self.cfg["goals"][0]["weight"] = 0.5
        res = self.run_offline()
        e3 = {e["api_id"]: e for e in res["digest"]["events"]}["evt-03"]
        self.assertEqual((e3["title_zh"], e3["recommendation_source"]), ("PyTorch 动手工作坊", "rule"))
        self.assertIn("偏好已更新，需要重新评分", e3["needs_enrichment_why"])

    def test_tfl_refusals_are_retried_reported_and_not_cached(self):
        # Kimi's review, item 7: TfL answering 403 (as in trial_11)
        web = TflRefusingWeb(dataset())
        http = Http("test", opener=web, sleep=lambda s: None, log=lambda m: None)
        d = pipeline.run(self.paths, self.cfg, http, now=NOW, log=lambda m: None)["digest"]
        tries = 1 + len(transit.RETRY_WAITS)
        self.assertEqual((d["counts"]["tfl_queries"], web.calls["tfl"]),
                         (transit.GIVE_UP_AFTER, transit.GIVE_UP_AFTER * tries), "3 events asked 3 times, then it stops")
        unknown = [e for e in d["events"] if e["transit"].startswith("路程未知（TfL")]
        self.assertEqual(len(unknown), 8)
        self.assertEqual(d["counts"]["tfl_failed"], 8)
        self.assertEqual(sum("已重试 2 次" in e["transit"] for e in unknown), 3)
        self.assertEqual(sum("这次没再查" in e["transit"] for e in unknown), 5)
        tfl_warnings = [w for w in d["warnings"] if w.startswith("TfL")]
        self.assertEqual(tfl_warnings, [transit.failure_warning([{"status": 403, "retries": 2}] * 3, 5, False)])
        self.assertFalse(os.path.exists(self.paths.transit), "failures are not cached")
        # TfL answers again: the next run asks for the same events and keeps the answers
        web.refuse = False
        res = pipeline.run(self.paths, self.cfg, http, now=NOW + dt.timedelta(hours=1), log=lambda m: None)
        self.assertEqual((res["counts"]["tfl_queries"], res["counts"]["tfl_failed"]), (8, 0))
        self.assertFalse([w for w in res["warnings"] if w.startswith("TfL")])
        self.assertEqual(len(load_json(self.paths.transit)), 8)


class TflRefusingWeb(FakeWeb):
    def __init__(self, events):
        super().__init__(events)
        self.refuse = True

    def __call__(self, req, timeout):
        if self.refuse and "tfl.gov.uk" in req.full_url:
            self.calls["tfl"] += 1
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, io.BytesIO(b""))
        return super().__call__(req, timeout)


class MergeMessageTest(unittest.TestCase):
    """Kimi's review, item 8: merging before the first fetch says what happened, without the old
    「还没有联网运行过」 that read as stale in trial_11/merge.log; after a fetch the page is rebuilt."""

    def merge(self, home):
        fill = os.path.join(new_tmp_dir("fill"), "fill.json")
        with open(fill, "x", encoding="utf-8") as fh:
            json.dump({"items": [{"api_id": "evt-03", "fill": {"title_zh": "PyTorch 动手工作坊",
                                                               "detailed_intro_zh": "介绍"}}]}, fh)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["--home", home, "merge-enrichment", fill, "--source", "Test"])
        return code, out.getvalue()

    def test_before_and_after_the_first_fetch(self):
        home = new_tmp_dir("merge")
        code, text = self.merge(home)
        self.assertEqual(code, 0)
        self.assertIn(cli.NO_LISTING_YET, text)
        self.assertNotIn("还没有联网运行过", text)
        cfg = deep_merge(DEFAULTS, {})
        cfg["_warnings"] = []
        pipeline.run(Paths(home), cfg, Http("test", opener=FakeWeb(dataset()), sleep=lambda s: None, log=lambda m: None),
                     now=NOW, log=lambda m: None)
        code, text = self.merge(home)
        self.assertEqual(code, 0)
        self.assertNotIn(cli.NO_LISTING_YET, text)
        self.assertIn("离线重新生成", text)


if __name__ == "__main__":
    unittest.main()
