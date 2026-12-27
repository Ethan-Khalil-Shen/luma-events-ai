"""Unit tests for the rule modules (offline, no dates that depend on today)."""

import datetime as dt
import io
import json
import os
import tempfile
import unittest
import urllib.error

from luma_digest import audience, extract, picks, registration, relevance, transit
from luma_digest.config import (DEFAULTS, ConfigError, deep_merge, load_config, preferences_text,
                                strip_comment_lines)
from luma_digest.http import Http
from luma_digest.luma import description_text
from luma_digest.util import parse_iso

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures")


def new_tmp_dir(tag):
    # The tests never delete or overwrite anything, not even their own temp folders (the project's
    # rule: nothing is deleted without asking). The folders sit in the system temp folder, which
    # macOS clears by itself.
    return tempfile.mkdtemp(prefix="luma-digest-test-%s-" % tag)


def tiers(title="", desc="", in_cat=False, hosts=None, calendar=""):
    return relevance.assess(DEFAULTS, title, hosts or [], calendar, desc, in_cat, have_description=True)


class RelevanceTest(unittest.TestCase):
    def test_acronym_boundaries(self):
        strong = relevance._STRONG
        for text in ["AI agents", "OpenAI", "GenAI", "PyAI", "AI/ML", "AIs", "(AI)", "AI-powered", "A.I. talk"]:
            self.assertTrue(relevance.find_terms(text, strong), text)
        for text in ["MAIN STAGE", "He SAID", "Thai food", "500 ml", "HTML and CSS", "AIM high", "PAID event",
                     "Dubai", "AIESEC", "explain"]:
            self.assertFalse(relevance.find_terms(text, strong), text)
        self.assertTrue(relevance.find_terms("LLMCamp", strong))
        self.assertTrue(relevance.find_terms("ML engineers", strong))

    def test_tiers(self):
        self.assertEqual(tiers("London AI Hackathon")["tier"], "high")
        self.assertEqual(tiers("Christmas Social", "Join us. We'll talk about AI.", in_cat=True)["tier"], "low")
        self.assertEqual(tiers("Robot party", "Instant robot learning. Robots everywhere. Our AI demo.",
                               in_cat=True)["tier"], "medium")
        self.assertEqual(tiers("Wine Tasting", "Lovely wines.", in_cat=False)["tier"], "none")
        self.assertEqual(tiers("Second-time founders", "AI AI AI AI startups", in_cat=False)["tier"], "high")
        self.assertEqual(tiers("Creative Academy", "Video workshop", in_cat=True, calendar="ElevenLabs")["tier"], "high")

    def test_missing_detail_is_provisional(self):
        r = relevance.assess(DEFAULTS, "Some meetup", [], "", "", True, have_description=False)
        self.assertEqual((r["tier"], r["provisional"]), ("medium", True))

    def test_product_names_in_any_case(self):
        # Kimi's review, item 2: Gemini, Llama, Grok, Copilot in any case, whole words only
        weak = relevance._WEAK
        for text in ["gemini", "LLAMA", "Gemini", "Llama 3", "Llama-3 workshop", "grok", "COPILOT", "(gemini)"]:
            self.assertEqual(relevance.find_terms(text, weak).get("Gemini/Llama"), 1, text)
        for text in ["llamas", "Geminids", "grokking", "Llama3"]:
            self.assertNotIn("Gemini/Llama", relevance.find_terms(text, weak), text)
        self.assertEqual(relevance.find_terms("gemini vs LLAMA vs Grok", weak)["Gemini/Llama"], 3)


class RegistrationTest(unittest.TestCase):
    def load(self):
        with open(os.path.join(FIX, "detail_ccc_1year.json"), encoding="utf-8") as fh:
            return json.load(fh)["data"]

    def test_sample_event_waitlist(self):
        r = registration.classify(self.load(), None)
        self.assertEqual(r["state"], registration.WAITLIST)
        self.assertTrue(r["approval_required"])
        self.assertIn("加入需审核", r["state_detail"])
        self.assertEqual(r["guest_count"], 0)

    def test_listing_overrides_cached_detail(self):
        entry = {"ticket_info": {"is_free": True, "is_sold_out": False, "require_approval": True, "spots_remaining": 5},
                 "registration_availability": "open", "waitlist_active": False, "guest_count": 42}
        r = registration.classify(self.load(), entry)
        self.assertEqual(r["state"], registration.APPROVAL)
        self.assertEqual((r["guest_count"], r["spots_remaining"]), (42, 5))

    def _detail(self, tickets, **kw):
        d = {"ticket_types": tickets, "ticket_info": kw.pop("ti", {}), "show_unlock_code_option": kw.pop("unlock", False),
             "has_available_ticket_types": kw.pop("available", True)}
        d.update(kw)
        return d

    # Review item 1. Tickets as in the cached details of the two events it named.
    ROUNDTABLES = {"name": "Roundtables and Panel Ticket", "type": "fiat-price", "cents": 1500, "currency": "gbp",
                   "min_cents": 0, "is_flexible": True, "require_approval": False,
                   "description": "Event is free. Pay what you can."}
    ROUNDTABLES_TI = {"price": {"cents": 1500, "currency": "gbp", "min_cents": 0, "is_flexible": True},
                      "is_free": False, "is_sold_out": False, "spots_remaining": 15, "require_approval": False}
    VOLUNTEER = {"name": "Volunteer Ticket", "type": "free", "is_disabled": True, "require_approval": True}

    # Unlock codes: 需解锁码 only when no ticket can be taken without one (2026-12-04, after
    # the stricter rule of Kimi's item 1 kept https://luma.com/sbjc2xzd out of the picks).
    SBJC_STANDARD = {"name": "Standard", "type": "free", "require_approval": True, "max_capacity": 90,
                     "is_hidden": False, "is_disabled": False}
    SBJC_TI = {"price": None, "is_free": True, "is_sold_out": False, "spots_remaining": 85, "require_approval": True}

    def test_unlock_option_but_a_ticket_anyone_can_take(self):
        # https://luma.com/sbjc2xzd: an unlock code is offered, and a public free Standard ticket (approval, 85 left)
        d = self._detail([self.SBJC_STANDARD], unlock=True, ti=self.SBJC_TI)
        r = registration.classify(d, None)
        self.assertEqual((r["state"], r["state_detail"]), (registration.APPROVAL, "免费，需主办方审核"))
        ev = {"slug": "sbjc2xzd", "state": r["state"], "restrictions": [], "tfl_minutes": 30, "livestream_only": False,
              "ai_relevance": "high", "start_iso": "2026-12-16T18:00:00+00:00"}
        self.assertEqual(picks.exclusions(ev, DEFAULTS, dt.datetime(2026, 12, 4, 3, 0, tzinfo=dt.timezone.utc),
                                          {"no": {}}), [], "it can be picked")
        # https://luma.com/8iv7iti5: a pay-what-you-can ticket from £0; the volunteer ticket is switched off
        d = self._detail([self.ROUNDTABLES, self.VOLUNTEER], unlock=True, ti=self.ROUNDTABLES_TI)
        r = registration.classify(d, None)
        self.assertEqual((r["state"], r["state_detail"]), (registration.OPEN, "免费，无需审核（可自选付款金额，最低 £0）"))
        # the listing's fresher numbers still apply
        entry = {"ticket_info": dict(self.SBJC_TI, spots_remaining=80), "registration_availability": "open",
                 "waitlist_active": False}
        r = registration.classify(self._detail([self.SBJC_STANDARD], unlock=True, ti=self.SBJC_TI), entry)
        self.assertEqual((r["state"], r["spots_remaining"]), (registration.APPROVAL, 80))

    def test_unlock_when_no_ticket_can_be_taken_without_a_code(self):
        # https://luma.com/mowfgky0: paid tickets, free ones only for mentors, investors, presenters
        d = self._detail([{"name": "EarlyBird Day (10:00 - 20:30)", "type": "fiat-price", "cents": 2499, "currency": "gbp"},
                          {"name": "TechItaliaLab Mentors", "type": "free", "require_approval": True},
                          {"name": "Investors", "type": "free", "require_approval": True},
                          {"name": "Innovation Showcase Presenter", "type": "free"}],
                         unlock=True, ti={"is_free": False})
        r = registration.classify(d, None)
        self.assertEqual(r["state"], registration.UNLOCK)
        self.assertTrue(r["state_detail"].startswith("需解锁码｜EarlyBird Day (10:00 - 20:30) £24.99；"), r["state_detail"])
        self.assertTrue(r["state_detail"].endswith("；需审核（不用码只能买收费票；免费票只给特定身份）"), r["state_detail"])
        # only hidden tickets; only a switched-off volunteer ticket
        for tickets in ([dict(self.SBJC_STANDARD, is_hidden=True)], [self.VOLUNTEER]):
            r = registration.classify(self._detail(tickets, unlock=True, ti={"is_free": True}), None)
            self.assertEqual(r["state"], registration.UNLOCK, tickets)
        # a public free ticket, but Luma says nothing is on offer
        shut = self._detail([self.SBJC_STANDARD], unlock=True, available=False, ti=self.SBJC_TI)
        r = registration.classify(shut, None)
        self.assertEqual(r["state"], registration.UNLOCK)
        self.assertIn("Luma 显示现在没有不用码就能选的票", r["state_detail"])
        # without an unlock code nothing changes: paid is 收费
        no_code = dict(d, show_unlock_code_option=False)
        self.assertEqual(registration.classify(no_code, None)["state"], registration.PAID)
        # sold out still comes first
        entry = {"ticket_info": {"is_sold_out": True}, "registration_availability": "waitlist", "waitlist_active": True}
        self.assertEqual(registration.classify(d, entry)["state"], registration.WAITLIST)

    def test_pay_what_you_can_from_zero_is_not_paid(self):
        d = self._detail([self.ROUNDTABLES, self.VOLUNTEER], ti=self.ROUNDTABLES_TI)  # no unlock code
        r = registration.classify(d, None)
        self.assertEqual(r["state"], registration.OPEN)
        self.assertEqual(r["state_detail"], "免费，无需审核（可自选付款金额，最低 £0）")
        self.assertEqual(r["price"], "Roundtables and Panel Ticket 可自选金额（建议 £15，最低 £0）")
        self.assertTrue(r["flexible_min0"])
        # only the event-level price known (listing entry, no detail yet)
        r = registration.classify(None, {"ticket_info": self.ROUNDTABLES_TI, "registration_availability": "open"})
        self.assertEqual((r["state"], r["price"]), (registration.OPEN, "可自选金额（建议 £15，最低 £0）"))
        # a £5 minimum is a price
        five = dict(self.ROUNDTABLES, min_cents=500)
        r = registration.classify(self._detail([five], ti={"is_free": False}), None)
        self.assertEqual((r["state"], r["price"]), (registration.PAID, "Roundtables and Panel Ticket 可自选金额（建议 £15，最低 £5）"))

    def test_member_only_free_ticket_counts_as_paid(self):
        d = self._detail([{"name": "Standard", "type": "fiat-price", "cents": 1000, "currency": "gbp"},
                          {"name": "GTA SemiconductorMember Ticket", "type": "free"}], ti={"is_free": False})
        r = registration.classify(d, None)
        self.assertEqual(r["state"], registration.PAID)
        self.assertIn("£10", r["price"])

    def test_free_ticket_plus_sponsor_ticket_is_free(self):
        d = self._detail([{"name": "Standard", "type": "free"},
                          {"name": "Sponsor", "type": "fiat-price", "cents": 15000, "currency": "gbp"}],
                         ti={"is_free": True})
        r = registration.classify(d, None)
        self.assertEqual(r["state"], registration.OPEN)
        self.assertIn("另有收费票", r["state_detail"])

    def test_livestream_only(self):
        d = self._detail([{"name": "Livestream Ticket", "type": "free"}], ti={"is_free": True})
        self.assertTrue(registration.classify(d, None)["livestream_only"])

    def test_questions_add_job_title(self):
        qs = registration.questions(self.load())
        self.assertIn("What is your job title?", [q["en"] for q in qs])
        self.assertTrue(all("required" in q for q in qs))


class AudienceTest(unittest.TestCase):
    def kinds(self, title, desc, **aud):
        a = {"is_student": None, "schools": [], "women_events_ok": False}
        a.update(aud)
        return {(f["kind"], f["applies"]) for f in audience.detect(title, desc, a)}

    def test_detections(self):
        self.assertIn(("women", True), self.kinds("Women in AI breakfast", ""))
        self.assertIn(("school", True), self.kinds("Trading game", "🎓 UCL students only. Use Claude."))
        self.assertIn(("school", False), self.kinds("Trading game", "Only open to Example students.",
                                                    schools=["Example"]))
        self.assertIn(("invite", True), self.kinds("Dinner", "This is strictly invite-only."))
        self.assertIn(("executive", True), self.kinds("London Executive Dinner", ""))
        self.assertIn(("executive", True), self.kinds("Drinks", "A reception for senior technology, security and "
                                                               "business leaders shaping AI."))
        self.assertIn(("members", True), self.kinds("Talk", "open to faculty, fellows, and candidates only"))
        self.assertIn(("students", False), self.kinds("Hack", "for students and recent graduates"))
        self.assertIn(("students", True), self.kinds("Hack", "for students and recent graduates", is_student=False))

    def test_false_alarms(self):
        self.assertEqual(set(), self.kinds("Talk To My Agent - turn AI into your executive assistant", ""))
        self.assertEqual(set(), self.kinds("How Executive Search Wins with AI", ""))
        self.assertEqual(set(), self.kinds("Founders social", "so much good work is going on behind closed doors"))
        self.assertEqual(set(), self.kinds("Marketing talk", "She has worked with C-suite and senior leaders."))
        self.assertEqual(set(), self.kinds("Hack night", "Open to all students and professionals alike."))
        # getmoxie-9boo: a mixed audience is not executives only
        self.assertEqual(set(), self.kinds("London AI breakfast", "A tactical AI breakfast for leaders, operators, "
                                                                  "and founders who want to grow their AI skills."))
        self.assertEqual(set(), self.kinds("Demo night", "For CTOs and engineers building agents."))

    def test_executive_audiences_from_the_trials(self):
        for desc in ["The event is intended for senior leaders across functions, including CEOs, CFOs, COOs.",
                     "A cocktail reception for senior technology, security and business leaders shaping enterprise AI.",
                     "The roundtable is set for engineering and technology leaders to openly discuss AI adoption."]:
            self.assertIn(("executive", True), self.kinds("Evening", desc), desc)

    def test_own_school_student(self):
        me = {"is_student": True, "schools": ["Example", "EXU"]}
        self.assertIn(("students", False), self.kinds("Hack", "for students and recent graduates", **me))
        for desc in ["Only open to Example College London students.", "EXU students only!",
                     "Restricted to Example Business School students."]:
            self.assertIn(("school", False), self.kinds("Hack", desc, **me), desc)
        for desc in ["🎓 UCL students only.", "Only open to KCL students.", "Only open to LSE students."]:
            self.assertIn(("school", True), self.kinds("Hack", desc, **me), desc)
        labels = [f["label"] for f in audience.detect("Hack", "EXU students only!", dict(me, women_events_ok=False))]
        self.assertEqual(labels, ["仅限 EXU 的学生/成员"])
        f = audience.detect("Hack", "for students and recent graduates", dict(me, women_events_ok=False))
        self.assertEqual([(x["label"], x["applies"]) for x in f], [("面向学生", False)])

    def test_language(self):
        self.assertEqual(audience.language("Hello " * 40), "en")
        self.assertEqual(audience.language("我們會在倫敦辦公室舉辦交流活動" * 10), "zh")
        self.assertEqual(audience.language("Υπό την αιγίδα και την παρουσία της Προέδρου" * 5), "other")


class WomenRuleTest(unittest.TestCase):
    """Kimi's review, item 3: mentioning women no longer keeps an event out of the picks (by default);
    the card still notes it."""
    NOW = dt.datetime(2026, 12, 4, 2, 0, tzinfo=dt.timezone.utc)
    CASES = [  # the four events the review named
        ("Women in AI Safety and Ethics (WISE) London - Holiday Lights Walk", ""),  # wki98c7l
        ("AI Curious - Women In Tech", ""),  # cvu4k03v
        ("Let’s Talk AI ☕ A Women of the Wharf breakfast with special guest Narmin", ""),  # evvx821b
        ("London AI breakfast", "About MOXIE\nMOXIE is the AI club for women building big careers."),  # getmoxie-9boo
    ]

    def event(self, title, desc, cfg):
        return {"slug": "x", "state": registration.APPROVAL, "tfl_minutes": 30, "livestream_only": False,
                "ai_relevance": "high", "start_iso": "2026-12-10T18:00:00+00:00",
                "restrictions": audience.detect(title, desc, cfg["audience"])}

    def test_default_keeps_them_in_the_picks_with_a_note(self):
        self.assertTrue(DEFAULTS["audience"]["women_events_ok"])
        for title, desc in self.CASES:
            ev = self.event(title, desc, DEFAULTS)
            self.assertEqual([(f["kind"], f["applies"]) for f in ev["restrictions"]], [("women", False)], title)
            self.assertEqual(picks.exclusions(ev, DEFAULTS, self.NOW, {"no": {}}), [], title)

    def test_can_still_be_switched_off(self):
        cfg = deep_merge(DEFAULTS, {"audience": {"women_events_ok": False}})
        for title, desc in self.CASES:
            codes = [x["code"] for x in picks.exclusions(self.event(title, desc, cfg), cfg, self.NOW, {"no": {}})]
            self.assertEqual(codes, ["women_only"], title)


class WaitlistPicksTest(unittest.TestCase):
    """A full event with only its waitlist open is not a pick (2026-12-06: on 12-05 the
    Orchestra Hackathon was pick 1 while full); it can still be a same-slot alternative, marked."""
    NOW = dt.datetime(2026, 12, 6, 15, 0, tzinfo=dt.timezone.utc)

    def event(self, slug, state, start, end):
        return {"slug": slug, "api_id": "evt-" + slug, "title_en": slug, "state": state, "restrictions": [],
                "tfl_minutes": 45, "livestream_only": False, "ai_relevance": "high", "start_iso": start,
                "end_iso": end, "recommendation_stars": 5, "rule_score": 3.0, "primary_goal": "hackathon"}

    def test_not_a_pick_but_an_alternative(self):
        full = self.event("qga6hf4t", registration.WAITLIST, "2026-12-12T09:00:00+00:00", "2026-12-12T21:00:00+00:00")
        free = self.event("g8mm8h5v", registration.APPROVAL, "2026-12-12T10:00:00+00:00", "2026-12-12T18:00:00+00:00")
        for ev in (full, free):
            ev["exclusions"] = picks.exclusions(ev, DEFAULTS, self.NOW, {"no": {}})
        self.assertEqual([(x["code"], x["label"], x["hard"]) for x in full["exclusions"]],
                         [("waitlist", "已满，只能候补", False)])
        self.assertEqual((picks.pick_ok(full), picks.pick_ok(free)), (False, True))
        choice = picks.choose([full, free], DEFAULTS, [])
        self.assertEqual([p["slug"] for p in choice["picks"]], ["g8mm8h5v"], "the full one ranks first, yet is skipped")
        self.assertEqual([a["slug"] for a in choice["alternatives"]["g8mm8h5v"]], ["qga6hf4t"])
        self.assertIn("已满，只能候补", picks.alt_note(full))

    def test_can_be_switched_back(self):
        cfg = deep_merge(DEFAULTS, {"exclude_from_picks": {"waitlist": False}})
        full = self.event("qga6hf4t", registration.WAITLIST, "2026-12-12T09:00:00+00:00", "2026-12-12T21:00:00+00:00")
        full["exclusions"] = picks.exclusions(full, cfg, self.NOW, {"no": {}})
        self.assertEqual((full["exclusions"], picks.pick_ok(full)), ([], True))


class ExtractTest(unittest.TestCase):
    def test_food_and_formats(self):
        self.assertEqual(extract.food("Pizza and drinks provided."), "描述提到：披萨、饮品")
        self.assertEqual(extract.food("Talks only."), "未注明")
        self.assertEqual(extract.formats("PyTorch Workshop", "")[0], "工作坊")
        self.assertIn("黑客松/比赛", extract.formats("Build day", "A one-day hackathon for builders"))
        self.assertIn("线上", extract.formats("Talk", "", online=True))

    def test_agenda_and_money(self):
        desc = "18:00 // Arrive\n18:20 // Q&A with Anthropic\n19:00 // Breakouts\nSee you!"
        self.assertEqual(extract.agenda(desc).count("；"), 2)
        self.assertIsNone(extract.agenda("No times here"))
        money = extract.money_amounts("Win a share of £3,000: £1,500, £1,000 and £500. "
                                      "Startups get up to $350,000 in credits.")
        self.assertEqual(money[0], "£3,000")
        self.assertNotIn("$350,000", money)

    def test_competition(self):
        self.assertTrue(extract.is_competition("Gaming Hack: Play", ""))
        self.assertTrue(extract.is_competition("Build night", "Prizes for the best team, judged live."))
        self.assertFalse(extract.is_competition("Christmas social", "There will be a prize draw."))


class TransitTest(unittest.TestCase):
    def test_summary_and_text(self):
        data = {"journeys": [
            {"duration": 47, "legs": [{"mode": {"id": "walking"}}, {"mode": {"id": "tube"}, "routeOptions": [{"name": "Central"}]}]},
            {"duration": 44, "legs": [{"mode": {"id": "walking"}}, {"mode": {"id": "tube"}, "routeOptions": [{"name": "Circle"}]},
                                      {"mode": {"id": "bus"}, "routeOptions": [{"name": "390"}]}]}]}
        s = transit.summarize(data)
        self.assertEqual((s["minutes"], s["lines"]), (44, ["Circle line", "巴士 390"]))
        self.assertEqual(transit.text(44, s["lines"], True), "约 44 分钟（Circle line → 巴士 390）〔路线至区域中心，仅供参考〕")
        self.assertEqual(transit.text(None, [], False, "TfL 查询失败（500）"), "路程未知（TfL 查询失败（500））")
        self.assertFalse(transit.summarize({"journeys": []})["ok"])


class TflRetryTest(unittest.TestCase):
    """Kimi's review, item 7: TfL's 403/429 is asked again twice after a short wait; a failure says so."""
    ARRIVE = dt.datetime(2026, 12, 10, 18, 0, tzinfo=dt.timezone.utc)
    JOURNEY = {"journeys": [{"duration": 41, "legs": [{"mode": {"id": "tube"}, "routeOptions": [{"name": "Central"}]}]}]}

    def http(self, answers):
        """Answers in turn (the last one repeats): a status code to fail with, or a JSON body."""
        self.slept, self.calls = [], 0

        def opener(req, timeout):
            self.calls += 1
            a = answers[min(self.calls, len(answers)) - 1]
            if isinstance(a, int):
                raise urllib.error.HTTPError(req.full_url, a, "refused", {}, io.BytesIO(b""))
            return a
        return Http("test", opener=opener, sleep=self.slept.append, log=lambda m: None)

    def plan(self, answers):
        return transit.plan(self.http(answers), "SW1A1AA", 51.5, -0.1, self.ARRIVE)

    def test_refused_then_answered(self):
        r = self.plan([403, 403, self.JOURNEY])
        self.assertEqual((r["ok"], r["minutes"], r["retries"], self.calls), (True, 41, 2, 3))
        self.assertEqual([s for s in self.slept if s >= 5], [5.0, 15.0])  # (the rest is the usual spacing)

    def test_refused_three_times(self):
        r = self.plan([403])
        self.assertEqual((r["ok"], r["status"], r["retries"], self.calls), (False, 403, 2, 3))
        self.assertEqual(transit.text(None, [], False, r["error"]), "路程未知（TfL 查询失败（403，已重试 2 次））")

    def test_other_errors_are_not_asked_again_here(self):
        r = self.plan([400])
        self.assertEqual((r["ok"], r["error"], self.calls), (False, "TfL 查询失败（400）", 1))

    def test_warning(self):
        failed = [{"ok": False, "status": 403, "retries": 2}] * 3
        self.assertEqual(transit.failure_warning(failed, 2, have_key=False),
                         "TfL 路程有 5 场没查到（403，每场已重试 2 次），这些场次显示「路程未知」，下次运行会再查；"
                         "连续 3 场被拒后，其余 2 场这次没再查。一直 403 的话，可以申请 TfL 免费 app key，"
                         "填进 config.jsonc 的 travel.tfl_app_key")
        self.assertNotIn("app key", transit.failure_warning(failed, 0, have_key=True))


class ConfigTest(unittest.TestCase):
    def test_project_config_matches_defaults(self):
        path = os.path.join(os.path.dirname(HERE), "config.example.jsonc")
        with open(path, encoding="utf-8") as fh:
            user = json.loads(strip_comment_lines(fh.read()))
        self.assertEqual(deep_merge(DEFAULTS, user), deep_merge(DEFAULTS, {}),
                         "config.example.jsonc 和程序内置默认值不一致；改了一边记得改另一边")

    def test_errors_have_line_numbers(self):
        d = new_tmp_dir("config")
        p = os.path.join(d, "trailing-comma.jsonc")
        with open(p, "x", encoding="utf-8") as fh:
            fh.write('// comment\n{\n  "picks": {"count": 5,}\n}\n')
        with self.assertRaises(ConfigError) as ctx:
            load_config(p)
        self.assertIn("第 3 行", str(ctx.exception))
        p = os.path.join(d, "zero-picks.jsonc")
        with open(p, "x", encoding="utf-8") as fh:
            fh.write('{"picks": {"count": 0}}')
        with self.assertRaises(ConfigError):
            load_config(p)

    def test_unknown_key_warning(self):
        p = os.path.join(new_tmp_dir("config"), "typo.jsonc")
        with open(p, "x", encoding="utf-8") as fh:
            fh.write('{"pick": {"count": 3}}')
        self.assertTrue(load_config(p)["_warnings"])

    def test_generic_audience_defaults(self):
        self.assertIs(DEFAULTS["audience"]["is_student"], False)
        self.assertEqual(DEFAULTS["audience"]["schools"], [])
        self.assertIs(DEFAULTS["sources"]["include_online"], False)

    def test_preferences_text_mentions_student(self):
        cfg = deep_merge(DEFAULTS, {"audience": {"is_student": True, "schools": ["Example", "EXU"]}})
        self.assertIn("你是 Example 的学生；从 ", preferences_text(cfg))
        cfg = deep_merge(DEFAULTS, {"audience": {"is_student": False, "schools": []}})
        self.assertIn("你不是学生；", preferences_text(cfg))
        cfg = deep_merge(DEFAULTS, {"audience": {"is_student": None, "schools": []}})
        self.assertNotIn("学生；", preferences_text(cfg))


class TextTest(unittest.TestCase):
    def test_description_text(self):
        with open(os.path.join(FIX, "detail_ccc_1year.json"), encoding="utf-8") as fh:
            d = json.load(fh)["data"]
        text = description_text(d["description_mirror"])
        self.assertIn("one year anniversary", text)
        self.assertIn("18:00 //", text)

    def test_parse_iso(self):
        self.assertEqual(parse_iso("2026-12-02T18:00:00.000Z"), dt.datetime(2026, 12, 2, 18, tzinfo=dt.timezone.utc))
        self.assertEqual(parse_iso("2026-12-08T17:36:00").tzinfo, dt.timezone.utc)
        self.assertIsNotNone(parse_iso("2026-12-02T18:00:00.1234567+00:00"))


if __name__ == "__main__":
    unittest.main()
