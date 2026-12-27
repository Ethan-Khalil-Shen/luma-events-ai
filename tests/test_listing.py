"""The listing step: the time window in whole London days (kept for offline reruns, 「已结束」 as of the
fetch), the room in the venue, merging the city and AI lists (registration status on the cautious
side), the warning when paging stops early, and overnight events.

Offline (fake HTTP), fixed dates. Like the other tests, nothing is deleted or overwritten: each test
gets a new temp folder and writes its own files with mode "x"."""

import copy
import datetime as dt
import json
import os
import unittest
import urllib.parse

from luma_digest import build, luma, pipeline, registration
from luma_digest.config import DEFAULTS, Paths, deep_merge
from luma_digest.http import Http
from tests.test_pipeline import FakeWeb, make_event, new_tmp_dir

UTC = dt.timezone.utc
RUN_AT = dt.datetime(2026, 12, 3, 11, 45, tzinfo=UTC)  # the trial the review checked (London = UTC in December)


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def fake_http(opener):
    return Http("test", opener=opener, sleep=lambda s: None, log=lambda m: None)


def timed(start, end=None):
    end = end or start + dt.timedelta(hours=2)
    fmt = "%Y-%m-%dT%H:%M:%S.000Z"
    return {"event": {"api_id": "evt-1", "url": "slug1", "start_at": start.strftime(fmt), "end_at": end.strftime(fmt)}}


# ---------------------------------------------------------------- time window

class WindowTest(unittest.TestCase):
    def setUp(self):
        self.cfg = deep_merge(DEFAULTS, {})

    def ok(self, start, now=RUN_AT, end=None):
        return build.window_ok(timed(start, end), self.cfg, now)

    def test_afternoon_of_the_last_day_is_in(self):
        win = build.time_window(self.cfg, RUN_AT)
        self.assertEqual(win, {"from": "2026-12-03", "to": "2026-12-17", "days": 14, "timezone": "Europe/London"})
        # kickoff() at Craven Cottage, 17 December 13:00: the old "run time + 14 days" cut it off at 11:45
        self.assertEqual(self.ok(dt.datetime(2026, 12, 17, 13, 0, tzinfo=UTC)), (True, ""))
        self.assertEqual(self.ok(dt.datetime(2026, 12, 17, 23, 30, tzinfo=UTC)), (True, ""))
        self.assertEqual(self.ok(dt.datetime(2026, 12, 18, 0, 0, tzinfo=UTC)), (False, "超出时间窗"))
        # only the date of the run matters, not its time
        for hour, minute in ((0, 5), (23, 30)):
            now = dt.datetime(2026, 12, 3, hour, minute, tzinfo=UTC)
            self.assertEqual(build.time_window(self.cfg, now), win)
            self.assertTrue(self.ok(dt.datetime(2026, 12, 17, 13, 0, tzinfo=UTC), now=now)[0])

    def test_days_are_london_days(self):
        # British Summer Time starts on 28 March 2027, so this window's last day ends at 23:00 UTC
        now = dt.datetime(2027, 3, 20, 9, 0, tzinfo=UTC)
        win = build.time_window(self.cfg, now)
        self.assertEqual((win["from"], win["to"]), ("2027-03-20", "2027-04-03"))
        self.assertEqual(build.window_bounds(win), (dt.datetime(2027, 3, 20, 0, 0, tzinfo=UTC),
                                                    dt.datetime(2027, 4, 3, 23, 0, tzinfo=UTC)))
        self.assertTrue(self.ok(dt.datetime(2027, 4, 3, 22, 30, tzinfo=UTC), now=now)[0])   # 23:30 BST, 3 April
        self.assertFalse(self.ok(dt.datetime(2027, 4, 3, 23, 30, tzinfo=UTC), now=now)[0])  # 00:30 BST, 4 April
        # 23:30 UTC on 2 April is already 3 April in London
        self.assertEqual(build.time_window(self.cfg, dt.datetime(2027, 4, 2, 23, 30, tzinfo=UTC))["from"], "2027-04-03")

    def test_ended_and_ongoing_events_as_before(self):
        start = dt.datetime(2026, 12, 3, 8, 0, tzinfo=UTC)
        self.assertEqual(self.ok(start, end=start + dt.timedelta(hours=1)), (False, "已结束"))  # breakfast, over by 11:45
        self.assertEqual(self.ok(start, end=start + dt.timedelta(hours=6)), (True, ""))  # still on at 11:45
        self.cfg["sources"]["include_ongoing"] = False
        self.assertEqual(self.ok(start, end=start + dt.timedelta(hours=6)), (False, "已开始"))


AI_TEXT = ["Hands-on AI agents workshop for developers. LLM tooling, inference and evals."]


def window_dataset():
    first = make_event(1, "AI Agents Workshop", "2026-12-05T18:00:00", 2, AI_TEXT)
    for ev in (first["entry"]["event"], first["detail"]["data"]["event"]):
        ev["geo_address_info"].update({"address": "26 Bedford Way", "full_address": "26 Bedford Way, London WC1H 0AP, UK",
                                       "description": "LG04, 26 Bedford Way"})
    return [
        first,
        make_event(2, "kickoff(): AI hack and demo day", "2026-12-17T13:00:00", 5, AI_TEXT),  # last day, afternoon
        make_event(3, "AI Agents Night", "2026-12-18T10:00:00", 2, AI_TEXT),  # the day after the window
    ]


class NoCursorWeb(FakeWeb):
    """The city list's first page says has_more but gives no next_cursor."""

    def __call__(self, req, timeout):
        res = super().__call__(req, timeout)
        if isinstance(res, dict) and res.get("next_cursor") == "p2":
            res = dict(res, next_cursor=None)
        return res


class PipelineWindowTest(unittest.TestCase):
    def setUp(self):
        self.paths = Paths(new_tmp_dir("listing"))
        self.cfg = deep_merge(DEFAULTS, {})
        self.cfg["_warnings"] = []
        self.web = FakeWeb(window_dataset())

    def run_at(self, now, offline=False, web=None):
        http = None if offline else fake_http(web or self.web)
        return pipeline.run(self.paths, self.cfg, http, now=now, offline=offline, log=lambda m: None)["digest"]

    def test_last_afternoon_is_listed_and_the_window_is_saved(self):
        d = self.run_at(RUN_AT)
        ids = {e["api_id"] for e in d["events"]}
        self.assertIn("evt-02", ids)
        self.assertNotIn("evt-03", ids)
        self.assertEqual(d["counts"]["outside_window"], 1)
        expect = {"from": "2026-12-03", "to": "2026-12-17", "days": 14, "timezone": "Europe/London"}
        self.assertEqual(d["window"], expect)
        self.assertEqual(load_json(self.paths.listing)["window"], expect, "the fetch records its window")

    def test_offline_rerun_keeps_the_window_of_its_listing(self):
        self.run_at(RUN_AT)
        # a day later, without fetching: still the window of the 3 December listing, so the 18 December
        # event (inside a window counted from 4 December) stays out
        d = self.run_at(RUN_AT + dt.timedelta(days=1), offline=True)
        self.assertEqual((d["run_mode"], d["window"]["from"], d["window"]["to"]), ("offline", "2026-12-03", "2026-12-17"))
        ids = {e["api_id"] for e in d["events"]}
        self.assertIn("evt-02", ids)
        self.assertNotIn("evt-03", ids)
        self.assertEqual(d["counts"]["outside_window"], 1)
        self.assertEqual(self.web.calls["listing"], 3, "the offline rerun fetched nothing")

    def test_listing_saved_before_windows_were_recorded(self):
        # listing.json from before this change has no "window": use the day it was fetched, not the rerun's
        snapshot = {"fetched_at": "2026-12-03T10:45:07+00:00", "new_ids": [],
                    "entries": {e["entry"]["event"]["api_id"]: {"entry": e["entry"], "sources": ["topic"]}
                                for e in window_dataset()}}
        os.makedirs(self.paths.state)
        with open(self.paths.listing, "x", encoding="utf-8") as fh:
            json.dump(snapshot, fh)
        d = self.run_at(dt.datetime(2026, 12, 4, 12, 0, tzinfo=UTC), offline=True)
        self.assertEqual((d["window"]["from"], d["window"]["to"]), ("2026-12-03", "2026-12-17"))
        self.assertEqual(d["counts"]["outside_window"], 1)

    def test_room_reaches_the_digest(self):
        d = self.run_at(RUN_AT)
        venue = {e["api_id"]: e["venue"] for e in d["events"]}["evt-01"]
        self.assertEqual(venue, "LG04, 26 Bedford Way, London WC1H 0AP, UK")

    def test_paging_warning_reaches_the_digest(self):
        d = self.run_at(RUN_AT, web=NoCursorWeb(window_dataset()))
        self.assertEqual(len([w for w in d["warnings"] if "城市列表 london" in w and "cursor" in w]), 1, d["warnings"])

    def test_offline_rerun_next_day_keeps_the_events_of_its_listing(self):
        # Kimi's review, item 5: 「已结束」 is judged at the time of the fetch, not of the rerun
        web = FakeWeb(window_dataset() + [make_event(4, "AI Lunch & Learn", "2026-12-03T13:00:00", 2, AI_TEXT)])
        online = self.run_at(RUN_AT, web=web)  # 11:45: the 13:00–15:00 lunch is still to come
        offline = self.run_at(RUN_AT + dt.timedelta(days=1), offline=True)  # the next day it is over
        self.assertEqual(sorted(e["api_id"] for e in offline["events"]), sorted(e["api_id"] for e in online["events"]))
        self.assertIn("evt-04", [e["api_id"] for e in offline["events"]])
        for key in ("listing_entries", "outside_window", "outside_area", "in_window_area", "events"):
            self.assertEqual(offline["counts"][key], online["counts"][key], key)
        lunch = {e["api_id"]: e for e in offline["events"]}["evt-04"]
        self.assertIn("活动已经开始", [x["label"] for x in lunch["exclusions"]], "listed, but not recommended any more")
        self.assertNotIn("evt-04", [p["api_id"] for p in offline["picks"]])

    def test_overnight_event_is_multi_day(self):
        # Kimi's review, item 4: https://luma.com/x3xskpsz runs 19:00 to 00:00 the next day
        web = FakeWeb([make_event(1, "Making AI Work in Industry", "2026-12-10T19:00:00", 5, AI_TEXT),  # → 00:00
                       make_event(2, "AI Hackathon weekend", "2026-12-05T10:00:00", 55, AI_TEXT),  # → 7 Dec 17:00
                       make_event(3, "AI Agents Night", "2026-12-08T18:00:00", 3, AI_TEXT)])  # same day
        d = self.run_at(RUN_AT, web=web)
        by = {e["api_id"]: e for e in d["events"]}
        self.assertEqual([(by[k]["ends_next_day"], by[k]["multi_day"]) for k in ("evt-01", "evt-02", "evt-03")],
                         [(True, True), (True, True), (False, False)])
        page = {e["u"]: e for e in load_json(self.paths.page_data)["EVENTS"]}
        self.assertEqual((page["slug01"]["nx"], page["slug01"]["e"]), (1, "00:00"))  # 「19:00–次日 00:00」
        self.assertEqual((page["slug02"]["nx"], page["slug02"]["e"]), (0, "12月7日 17:00"))
        self.assertEqual((page["slug03"]["nx"], page["slug03"]["e"]), (0, "21:00"))


# ---------------------------------------------------------------- venue

def venue_event(note, address="26 Bedford Way", full="26 Bedford Way, London WC1H 0AP, UK", mode="shown"):
    return {"location_type": "offline", "geo_address_visibility": "public",
            "coordinate": {"latitude": 51.524, "longitude": -0.129},
            "geo_address_info": {"mode": mode, "city": "London", "country_code": "GB", "address": address,
                                 "full_address": full, "description": note}}


class VenueTest(unittest.TestCase):
    def venue(self, *args, **kw):
        return build.location(venue_event(*args, **kw), DEFAULTS)["venue"]

    def test_room_is_kept_and_written_once(self):
        # the two events in the review
        self.assertEqual(self.venue("LG04, 26 Bedford Way"), "LG04, 26 Bedford Way, London WC1H 0AP, UK")
        self.assertEqual(self.venue("ELG01", "Northampton Square", "Northampton Square, London, UK"),
                         "ELG01, Northampton Square, London, UK")
        # other notes seen on Luma: only the first sentence, the shared part once
        self.assertEqual(self.venue("eOffice, 3rd Floor, 60 Strand. 2 minutes from Embankment station.",
                                    "60 Strand", "60 Strand, London WC2N 5LR, UK"),
                         "eOffice, 3rd Floor, 60 Strand, London WC2N 5LR, UK")
        self.assertEqual(self.venue("East Side Meeting Room at The Gate London City", "The Gate London City",
                                    "The Gate London City, 41 White Church Ln, London E1 7QR, UK"),
                         "East Side Meeting Room at The Gate London City, 41 White Church Ln, London E1 7QR, UK")
        self.assertEqual(self.venue("IT lab D264, Greenwich campus. Bring your laptop and charger.",
                                    "University of Greenwich", "University of Greenwich, Park Row, London SE10 9LS, UK"),
                         "IT lab D264, Greenwich campus, University of Greenwich, Park Row, London SE10 9LS, UK")
        # a room the address already names is not added again
        self.assertEqual(self.venue("First Floor", "Civo Tech Junction",
                                    "Civo Tech Junction, First Floor, 32-37 Cowper St, London EC2A 4AW, UK"),
                         "Civo Tech Junction, First Floor, 32-37 Cowper St, London EC2A 4AW, UK")
        self.assertEqual(self.venue("Room 2", "Old Hall", "Old Hall, Room 20, London, UK"),
                         "Room 2, Old Hall, Room 20, London, UK")

    def test_notes_that_are_not_a_room_stay_out(self):
        full = "26 Bedford Way, London WC1H 0AP, UK"
        for note in ["", None, "https://www.rafclub.org.uk/members",
                     "Check in with security at reception. Please register with the name on your ID.",
                     "Come at 6PM for a free drink at the bar, or join us upstairs from 6:45!",
                     "Having trouble finding the venue?\nFollow this Google Maps link to Room 3.",
                     "Instructions for how to find our studio: \n• Take the lift to the first floor.",
                     "26 Bedford Way",
                     "The seminar room is the one with the big windows on the left of the main entrance hall"]:
            self.assertEqual(self.venue(note), full, note)

    def test_private_venue_unchanged(self):
        loc = build.location(venue_event("LG04, 26 Bedford Way", mode="obfuscated"), DEFAULTS)
        self.assertTrue(loc["venue_private"])
        self.assertEqual(loc["venue"], "伦敦（私密场地，报名后公布）")


# ---------------------------------------------------------------- the two lists

class ListWeb:
    """Listing pages only: {slug: [page, ...]}; a page's next_cursor "N" asks for page N."""

    def __init__(self, pages):
        self.pages = pages

    def __call__(self, req, timeout):
        u = urllib.parse.urlparse(req.full_url)
        assert u.path.endswith("get-paginated-events"), req.full_url
        q = dict(urllib.parse.parse_qsl(u.query))
        return copy.deepcopy(self.pages[q["slug"]][int(q.get("pagination_cursor") or 0)])


def page(entries, more=False, cursor=None):
    return {"entries": entries, "has_more": more, "next_cursor": cursor}


BEDFORD = {"mode": "shown", "city": "London", "country_code": "GB", "address": "26 Bedford Way",
           "full_address": "26 Bedford Way, London WC1H 0AP, UK"}
CITY_COPY = {"event": {"api_id": "evt-1", "url": "abc", "name": "Agents in Prod | London",
                       "start_at": "2026-12-03T17:30:00.000Z", "geo_address_info": dict(BEDFORD, description=None)},
             "hosts": [{"name": "Ana"}], "calendar": {"name": "Agents Club"},
             "ticket_info": {"is_free": True, "is_sold_out": False, "spots_remaining": None},
             "guest_count": 120, "waitlist_active": True}
TOPIC_COPY = {"event": {"api_id": "evt-1", "url": "abc", "name": "Agents in Prod | London",
                        "start_at": "2026-12-03T17:30:00.000Z", "coordinate": {"latitude": 51.524, "longitude": -0.129},
                        "geo_address_info": dict(BEDFORD, description="LG04, 26 Bedford Way")},
              "hosts": [{"name": "Ana"}, {"name": "Ben"}], "calendar": None,
              "ticket_info": {"is_free": True, "is_sold_out": False, "spots_remaining": 12},
              "guest_count": 124, "waitlist_active": False}


class MergeTest(unittest.TestCase):
    def test_merge_keeps_what_either_copy_has(self):
        city, topic = copy.deepcopy(CITY_COPY), copy.deepcopy(TOPIC_COPY)
        m = luma.merge_entries(city, topic)
        self.assertEqual(m["event"]["geo_address_info"]["description"], "LG04, 26 Bedford Way")  # empty in the city copy
        self.assertEqual(m["event"]["coordinate"], {"latitude": 51.524, "longitude": -0.129})  # only in the AI copy
        self.assertEqual(m["calendar"], {"name": "Agents Club"})  # empty in the AI copy
        self.assertEqual(m["ticket_info"], {"is_free": True, "is_sold_out": False, "spots_remaining": 12})
        self.assertEqual([h["name"] for h in m["hosts"]], ["Ana", "Ben"])  # the longer list
        self.assertEqual(m["guest_count"], 124)  # both set: the later (AI) copy
        self.assertTrue(m["waitlist_active"], "a waitlist in either copy wins (Kimi's review, item 6)")
        shorter = dict(topic, event=dict(topic["event"], name="Agents in Prod"))
        self.assertEqual(luma.merge_entries(city, shorter)["event"]["name"], "Agents in Prod | London")  # the longer text
        self.assertEqual((city, topic), (CITY_COPY, TOPIC_COPY), "the two copies are not changed")

    def test_registration_status_takes_the_cautious_side(self):
        # Kimi's review, item 6: the city copy says waitlist, the AI copy (fetched a moment later) does not
        city = dict(CITY_COPY, registration_availability="waitlist")
        topic = dict(TOPIC_COPY, registration_availability="open")
        for first, second in ((city, topic), (topic, city)):
            m = luma.merge_entries(first, second)
            self.assertEqual((m["waitlist_active"], m["registration_availability"]), (True, "waitlist"))
            self.assertEqual(registration.classify(None, m)["state"], registration.WAITLIST)
        sold = dict(TOPIC_COPY, ticket_info=dict(TOPIC_COPY["ticket_info"], is_sold_out=True))
        self.assertTrue(luma.merge_entries(sold, CITY_COPY)["ticket_info"]["is_sold_out"])
        self.assertTrue(luma.merge_entries(CITY_COPY, sold)["ticket_info"]["is_sold_out"])
        both_open = luma.merge_entries(dict(CITY_COPY, waitlist_active=False, registration_availability="open"),
                                       dict(TOPIC_COPY, registration_availability="open"))
        self.assertEqual((both_open["waitlist_active"], both_open["registration_availability"]), (False, "open"))
        self.assertEqual(both_open["ticket_info"]["spots_remaining"], 12, "numbers still come from the later copy")

    def test_sold_out_and_waitlist_merge_to_waitlist(self):
        # one list says sold-out, the other waitlist: the waitlist, no matter which was fetched later
        # (Kimi's review of trial_13, point 2)
        sold = dict(CITY_COPY, registration_availability="sold-out", waitlist_active=False)
        wait = dict(TOPIC_COPY, registration_availability="waitlist", waitlist_active=True)
        for first, second in ((sold, wait), (wait, sold)):
            m = luma.merge_entries(first, second)
            self.assertEqual((m["registration_availability"], m["waitlist_active"]), ("waitlist", True))
            self.assertEqual(registration.classify(None, m)["state"], registration.WAITLIST)
        # the same value twice, or one copy without it, stays as it is
        self.assertEqual(luma.merge_entries(sold, dict(sold))["registration_availability"], "sold-out")
        self.assertEqual(luma.merge_entries(dict(TOPIC_COPY), sold)["registration_availability"], "sold-out")

    def test_collect_merges_the_two_lists(self):
        url_only = copy.deepcopy(TOPIC_COPY)  # a copy with no api_id joins the event with the same url
        del url_only["event"]["api_id"]
        url_only["event"]["name"] = "Agents in Prod | London (waitlist open)"
        other = {"event": {"api_id": "evt-2", "url": "def", "name": "Other"}}
        web = ListWeb({"london": [page([copy.deepcopy(CITY_COPY), other])],
                       "ai": [page([copy.deepcopy(TOPIC_COPY), url_only])]})
        warnings = []
        snap = pipeline.collect(deep_merge(DEFAULTS, {}), fake_http(web), RUN_AT, lambda m: None, warnings)
        self.assertEqual(sorted(snap["entries"]), ["evt-1", "evt-2"])
        rec = snap["entries"]["evt-1"]
        self.assertEqual(rec["sources"], ["city", "topic"])
        ev = rec["entry"]["event"]
        self.assertEqual((ev["api_id"], ev["name"]), ("evt-1", "Agents in Prod | London (waitlist open)"))
        self.assertEqual(rec["entry"]["ticket_info"]["spots_remaining"], 12)
        self.assertEqual(rec["entry"]["calendar"], {"name": "Agents Club"})
        self.assertEqual(build.location(ev, DEFAULTS)["venue"], "LG04, 26 Bedford Way, London WC1H 0AP, UK")
        self.assertEqual(snap["entries"]["evt-2"]["sources"], ["city"])
        self.assertEqual((warnings, snap["window"]["to"]), ([], "2026-12-17"))


class PagingTest(unittest.TestCase):
    def test_has_more_without_a_cursor_is_flagged(self):
        web = ListWeb({"london": [page([{"event": {"api_id": "evt-1", "url": "a"}}], more=True, cursor=None)]})
        entries, info = luma.fetch_listing(fake_http(web), "london")
        self.assertEqual((len(entries), info), (1, {"pages": 1, "truncated": False, "no_cursor": True}))

    def test_collect_says_which_list_and_how_many(self):
        city = [page([{"event": {"api_id": "evt-%d" % i, "url": "s%d" % i}} for i in range(3)], more=True, cursor="1"),
                page([{"event": {"api_id": "evt-3", "url": "s3"}}], more=True, cursor=None)]
        web = ListWeb({"london": city, "ai": [page([])]})
        warnings, logged = [], []
        snap = pipeline.collect(deep_merge(DEFAULTS, {}), fake_http(web), RUN_AT, logged.append, warnings)
        self.assertEqual(len(snap["entries"]), 4)
        self.assertEqual(len(warnings), 1, warnings)
        for part in ("城市列表 london", "第 2 页", "cursor", "只取到 4 条"):
            self.assertIn(part, warnings[0])
        self.assertTrue(any(warnings[0] in line for line in logged), "also printed during the run")

    def test_normal_end_and_page_cap(self):
        web = ListWeb({"ai": [page([{"event": {"api_id": "evt-1", "url": "a"}}], more=False, cursor="x")]})
        self.assertEqual(luma.fetch_listing(fake_http(web), "ai")[1], {"pages": 1, "truncated": False, "no_cursor": False})
        endless = ListWeb({"ai": [page([], more=True, cursor=str(i + 1)) for i in range(5)]})
        self.assertEqual(luma.fetch_listing(fake_http(endless), "ai", max_pages=3)[1],
                         {"pages": 3, "truncated": True, "no_cursor": False})


if __name__ == "__main__":
    unittest.main()
