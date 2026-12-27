"""The automatic AI step (ai_fill, 2026-12-05): Claude writes the missing Chinese text, stars and
travel-time estimates during an online run. No real Claude here: a stand-in answers the prompts."""

import datetime as dt
import json
import os
import stat
import unittest
from zoneinfo import ZoneInfo

from luma_digest import ai_fill, cli, pipeline, transit, view
from luma_digest.config import DEFAULTS, ConfigError, Paths, deep_merge, load_config
from luma_digest.enrichment import FACT_FIELDS, JUDGEMENT_FIELDS, EnrichmentStore
from luma_digest.extract import FORMS
from luma_digest.http import Http
from tests.test_pipeline import NOW, FakeWeb, TflRefusingWeb, dataset, load_json, new_tmp_dir

LONDON = ZoneInfo("Europe/London")


def items_in(prompt):
    line = next(l for l in prompt.splitlines() if l.startswith("items: "))
    return json.loads(line[len("items: "):])


class StandInClaude:
    """Answers each prompt for every item, with what its need asks (and, to test the filter, a little
    more than it asks)."""

    def __init__(self, minutes=None, fail=False, extra_title=False, hang_first=0, english_detail=False,
                 half_width=False):
        self.prompts, self.timeouts, self.debug, self.schemas = [], [], [], []
        self.minutes = minutes or {}
        self.fail = fail
        self.extra_title = extra_title
        self.hang_first = hang_first  # the first N calls time out (as on 2026-12-05 17:51)
        self.english_detail = english_detail  # competition details with an English sentence left in
        self.half_width = half_width  # half-width punctuation in Chinese text (as on 2026-12-06 22:08)

    def __call__(self, prompt, timeout=None, debug=False, schema=None):
        self.prompts.append(prompt)
        self.timeouts.append(timeout)
        self.debug.append(debug)
        self.schemas.append(schema)
        if self.fail:
            raise ai_fill.AIError("Claude 没有正常回答（退出码 1）：not logged in")
        if len(self.prompts) <= self.hang_first:
            raise ai_fill.AIError("Claude 超过 %d 秒没有回答" % timeout)
        out = []
        for it in items_in(prompt):
            fill = {}
            if "facts" in it["need"] or self.extra_title:
                fill.update({"title_zh": "中文：" + it["title_en"], "detailed_intro_zh": "AI 写的介绍。",
                             "format": ["讲座/分享"], "food": "未注明"})
                if self.half_width:
                    fill.update({"title_zh": "第 5 周:AI 与红牛(Red Bull),外加问答",
                                 "agenda": "18:00 签到;18:30 开场", "competition_detail": "未注明"})
                if self.english_detail:
                    fill.update({"competition": True, "competition_detail": {
                        "c": "Build a trading strategy with Claude", "t": "未注明", "p": "未注明", "m": "未注明",
                        "o": "一个月的 VASA 灵感 MCP 专业版（Inspiration MCP Pro）"}})
            if "judgement" in it["need"]:
                fill.update({"recommendation_stars": 4, "recommendation_reason": "AI 的理由"})
            answer = {"api_id": it["api_id"], "fill": fill}
            if "route" in it["need"]:
                answer["route"] = {"minutes": self.minutes.get(it["api_id"], 30), "lines": "Central line"}
            out.append(answer)
        return "好的，结果如下：\n```json\n" + json.dumps({"items": out}, ensure_ascii=False) + "\n```"


class AIStepTest(unittest.TestCase):
    def setUp(self):
        self.paths = Paths(new_tmp_dir("ai"))
        self.cfg = deep_merge(DEFAULTS, {})
        self.cfg["_warnings"] = []
        self.sleeps = []  # pauses before retries (not really waited here)

    def http(self, web):
        return Http("test", opener=web, sleep=lambda s: None, log=lambda m: None)

    def runner(self, claude):
        return lambda events, store, now, prefs: ai_fill.fill_events(events, self.cfg, store, now, prefs, claude,
                                                                     log=lambda m: None, sleep=self.sleeps.append)

    def run_online(self, web, claude=None, now=NOW):
        return pipeline.run(self.paths, self.cfg, self.http(web), now=now, log=lambda m: None,
                            ai=self.runner(claude) if claude else None)

    def test_one_online_run_fills_what_is_missing(self):
        claude = StandInClaude()
        res = self.run_online(FakeWeb(dataset()), claude)
        c = res["counts"]
        self.assertEqual((c["needs_facts"], c["needs_judgement"]), (0, 0))
        self.assertEqual(c["ai_calls"], len(claude.prompts))
        self.assertEqual(c["ai_calls"], 2, "9 events need Chinese text: 8 per call")
        self.assertEqual((res["ai"]["facts"], res["ai"]["judgement"], res["ai"]["failed_calls"]), (9, 9, 0))
        by = {e["api_id"]: e for e in res["digest"]["events"]}
        e3 = by["evt-03"]
        self.assertEqual(e3["title_zh"], "中文：PyTorch Workshop: hands-on fine-tuning LLMs")
        self.assertEqual((e3["recommendation_source"], e3["recommendation_stars"]), ("ai", 4))
        self.assertIn("Claude 自动", e3["recommendation_note"])
        self.assertEqual(load_json(self.paths.needs)["count"], 0)
        store = EnrichmentStore(self.paths.enrichment)
        self.assertEqual(store.get("evt-03")["facts_meta"]["source"], ai_fill.SOURCE)
        self.assertTrue(store.get("evt-03")["facts_meta"]["desc_hash"], "tied to the description it was written for")
        self.assertEqual(store.get("evt-03")["judgement_meta"]["state"], e3["state"],
                         "the stars are tied to the registration state they were given for")
        self.assertEqual(claude.timeouts, [450, 135], "8 events with Chinese text, then 1 (90 s + 45 s each)")
        self.assertEqual(claude.debug, [False, False], "no debug log when nothing fails")
        prompt = claude.prompts[0]
        self.assertIn("SW1A 1AA", prompt)
        self.assertIn("理由里不要写会变的数字", prompt, "seat counts in a reason go stale (2026-12-05)")
        self.assertIn("英文原名放在后面的括号里", prompt, "product-name rule (2026-12-06)")
        self.assertIn("要用引号时用「」，不要用英文双引号", prompt, "an English quote broke the JSON (2026-12-06)")
        self.assertNotIn("route", items_in(prompt)[0]["need"], "TfL answered, so no estimate is asked")
        # each call carries the shape of its own batch: every event answered, by its own api_id
        for p, schema in zip(claude.prompts, claude.schemas):
            ids = [it["api_id"] for it in items_in(p)]
            listing = schema["properties"]["items"]
            self.assertEqual((listing["minItems"], listing["items"]["properties"]["api_id"]["enum"]), (len(ids), ids))
        # the next run has nothing to ask
        again = StandInClaude()
        res = self.run_online(FakeWeb(dataset()), again, now=NOW + dt.timedelta(hours=1))
        self.assertEqual((again.prompts, res["counts"]["ai_calls"]), ([], 0))

    def test_only_the_missing_groups_are_taken(self):
        store = EnrichmentStore(self.paths.enrichment)
        store.data["evt-03"] = {"facts": {"title_zh": "原来的中文标题", "detailed_intro_zh": "原来的介绍"},
                                "facts_meta": {"source": "Kimi", "desc_hash": None}}
        store.save()
        res = self.run_online(FakeWeb(dataset()), StandInClaude(extra_title=True))
        e3 = {e["api_id"]: e for e in res["digest"]["events"]}["evt-03"]
        self.assertEqual(e3["title_zh"], "原来的中文标题", "only stars were asked for, so the title stays")
        self.assertEqual((e3["recommendation_source"], e3["recommendation_stars"]), ("ai", 4))
        self.assertEqual(EnrichmentStore(self.paths.enrichment).get("evt-03")["facts_meta"]["source"], "Kimi")

    def test_estimates_stand_in_while_tfl_refuses_and_tfl_wins_later(self):
        web = TflRefusingWeb(dataset())
        claude = StandInClaude(minutes={"evt-03": 75})
        res = self.run_online(web, claude)
        d = res["digest"]
        by = {e["api_id"]: e for e in d["events"]}
        e3 = by["evt-03"]
        self.assertTrue(e3["transit_estimated"])
        self.assertEqual(e3["tfl_minutes"], 75)
        self.assertEqual(e3["transit"], "约 75 分钟（Central line）〔AI 估计，仅供参考〕")
        self.assertEqual(view.transit_text(e3), "约 75 分钟（AI 估计）")
        self.assertIn("路程约 75 分钟（AI 估计），超过 60 分钟上限", [x["label"] for x in e3["exclusions"]])
        self.assertEqual(res["counts"]["routes_estimated"], 8)
        self.assertFalse([e for e in d["events"] if e["transit"].startswith("路程未知（TfL")])
        self.assertEqual(by["evt-12"]["transit"], "路程未知（活动已开始，未查询）", "no estimate for a started event")
        tfl = [w for w in d["warnings"] if w.startswith("TfL")]
        self.assertEqual(len(tfl), 1)
        self.assertTrue(tfl[0].endswith(transit.estimates_note(8)))
        self.assertFalse(os.path.exists(self.paths.transit), "estimates never go into TfL's cache")
        # TfL still refusing: the stored estimates are used, Claude is not asked again
        again = StandInClaude()
        res = self.run_online(web, again, now=NOW + dt.timedelta(hours=1))
        self.assertEqual(again.prompts, [])
        self.assertEqual(res["counts"]["routes_estimated"], 8)
        # TfL answers: its answer replaces every estimate
        web.refuse = False
        res = self.run_online(web, StandInClaude(), now=NOW + dt.timedelta(hours=2))
        self.assertEqual(res["counts"]["routes_estimated"], 0)
        self.assertFalse([e for e in res["digest"]["events"] if "AI 估计" in e["transit"]])

    def test_a_moved_event_needs_a_new_estimate(self):
        web = TflRefusingWeb(dataset())
        self.run_online(web, StandInClaude())
        for e in web.events:  # the hackathon moves an hour later
            if e["entry"]["event"]["api_id"] == "evt-01":
                for d in (e["entry"]["event"], e["detail"]["data"]["event"]):
                    d["start_at"] = "2026-12-05T10:30:00.000Z"
        claude = StandInClaude(minutes={"evt-01": 33})
        res = self.run_online(web, claude, now=NOW + dt.timedelta(hours=1))
        asked = [it["api_id"] for p in claude.prompts for it in items_in(p) if "route" in it["need"]]
        self.assertEqual(asked, ["evt-01"])
        e1 = {e["api_id"]: e for e in res["digest"]["events"]}["evt-01"]
        self.assertEqual((e1["tfl_minutes"], e1["transit_estimated"]), (33, True))

    def test_when_claude_fails_the_run_goes_on(self):
        self.cfg["ai"]["facts_per_call"] = 2
        claude = StandInClaude(fail=True)
        res = self.run_online(FakeWeb(dataset()), claude)
        c = res["counts"]
        self.assertEqual((c["ai_calls"], c["ai_retries"], c["ai_failed_calls"]), (4, 2, 2),
                         "each batch is tried twice; it stops after two failed batches in a row")
        self.assertEqual(claude.debug, [False, True, False, True], "the retries write Claude Code's debug log")
        self.assertEqual(self.sleeps, [ai_fill.RETRY_WAIT_SECONDS] * 2)
        self.assertEqual(c["needs_facts"], 9, "nothing stored; the next run asks again")
        warnings = res["digest"]["warnings"]
        self.assertTrue(any(w.startswith("AI 补写第 1 批（2 场）没成功（重试一次也不行）：") and "not logged in" in w
                            for w in warnings), warnings)
        self.assertIn("AI 补写连续 2 批没成功，这次不再问 Claude，还有 5 场下次运行再补", warnings)
        self.assertTrue(os.path.exists(self.paths.html))

    def test_a_call_that_hangs_is_tried_once_more(self):
        # 2026-12-05 17:51: one call hung for the whole 480 s; the same call took 15 s an hour later
        claude = StandInClaude(hang_first=1)
        res = self.run_online(FakeWeb(dataset()), claude)
        r = res["ai"]
        self.assertEqual((r["calls"], r["retries"], r["failed_calls"], r["facts"]), (3, 1, 0, 9))
        self.assertEqual(claude.debug, [False, True, False], "only the retry writes Claude Code's debug log")
        self.assertEqual(claude.timeouts, [450, 450, 135])
        self.assertEqual(self.sleeps, [ai_fill.RETRY_WAIT_SECONDS])
        self.assertIn("第 1 批第一次没成功（Claude 超过 450 秒没有回答），重试成功", r["notes"])
        self.assertFalse([w for w in res["digest"]["warnings"] if w.startswith("AI 补写")], "nothing for the user to do")
        self.assertEqual((res["counts"]["needs_facts"], res["counts"]["ai_failed_calls"]), (0, 0))
        self.assertIn("调用 3 次（其中重试 1 次）", ai_fill.summary(r))

    def test_english_left_in_a_detail_is_kept_and_asked_again(self):
        # 2026-12-06: the page said 「…不合格，没有采用」 although the details had been kept
        res = self.run_online(FakeWeb(dataset()), StandInClaude(english_detail=True))
        warnings = res["digest"]["warnings"]
        self.assertIn("AI 补写有 9 场的比赛信息里还有英文原句：先保存了，下次运行再请 Claude 改成中文（详见日志）", warnings)
        self.assertFalse([w for w in warnings if "没有采用" in w], warnings)
        self.assertEqual((res["ai"]["flagged"], res["ai"]["rejected"], res["counts"]["needs_facts"]), (9, 0, 9))

    def test_half_width_punctuation_is_stored_full_width(self):
        # 2026-12-06 22:08: with --json-schema, Claude wrote 「第 37 期:天气…AI,外加」「红牛(Red Bull)」
        res = self.run_online(FakeWeb(dataset()), StandInClaude(half_width=True))
        facts = EnrichmentStore(self.paths.enrichment).get("evt-01")["facts"]
        self.assertEqual(facts["title_zh"], "第 5 周：AI 与红牛（Red Bull），外加问答")
        self.assertEqual(facts["agenda"], "18:00 签到；18:30 开场", "times keep their colon")
        self.assertNotIn("competition_detail", facts, "「未注明」 for a non-competition is the same as nothing")
        self.assertEqual(res["ai"]["rejected"], 0, "and it is not counted as a rejected part")

    def test_how_long_a_call_may_take(self):
        facts, stars = (None, ["facts", "judgement"]), (None, ["judgement"])
        self.assertEqual(ai_fill.batch_timeout([facts], self.cfg["ai"]), 135, "one event: about 2 minutes, not 8")
        self.assertEqual(ai_fill.batch_timeout([facts] * 8, self.cfg["ai"]), 450)
        self.assertEqual(ai_fill.batch_timeout([stars] * 40, self.cfg["ai"]), 250)
        self.assertEqual(ai_fill.batch_timeout([facts] * 30, self.cfg["ai"]), 480, "never more than timeout_seconds")
        self.assertEqual(ai_fill.batch_timeout([facts], dict(self.cfg["ai"], timeout_seconds=60)), 60)

    def test_new_stars_when_the_registration_state_changes(self):
        web = FakeWeb(dataset())
        self.run_online(web, StandInClaude())
        before = EnrichmentStore(self.paths.enrichment).get("evt-01")["judgement_meta"]["state"]
        entry = web.events[0]["entry"]  # evt-01 fills up; only the waitlist is open
        entry["ticket_info"]["is_sold_out"] = True
        entry["registration_availability"] = "waitlist"
        entry["waitlist_active"] = True
        res = self.run_online(web, None, now=NOW + dt.timedelta(hours=1))  # Claude not asked this time
        e1 = {e["api_id"]: e for e in res["digest"]["events"]}["evt-01"]
        self.assertEqual(e1["state"], "已满可候补")
        self.assertEqual(e1["recommendation_source"], "rule", "the old reason was written for the old state")
        self.assertIn("报名状态变了（%s → 已满可候补），需要重新评分" % before, e1["needs_enrichment_why"])
        claude = StandInClaude()
        res = self.run_online(web, claude, now=NOW + dt.timedelta(hours=2))
        self.assertEqual([(it["api_id"], it["need"]) for p in claude.prompts for it in items_in(p)],
                         [("evt-01", ["judgement"])], "only the stars of that event are asked again")
        self.assertEqual(EnrichmentStore(self.paths.enrichment).get("evt-01")["judgement_meta"]["state"], "已满可候补")
        e1 = {e["api_id"]: e for e in res["digest"]["events"]}["evt-01"]
        self.assertEqual((e1["recommendation_source"], e1["needs_enrichment"]), ("ai", []))
        self.assertNotIn("evt-01", [p["api_id"] for p in res["digest"]["picks"]], "a waitlist is not a pick")

    def test_batches_and_the_call_limit(self):
        self.cfg["ai"].update({"facts_per_call": 4, "max_calls_per_run": 2})
        claude = StandInClaude()
        res = self.run_online(FakeWeb(dataset()), claude)
        self.assertEqual([len(items_in(p)) for p in claude.prompts], [4, 4])
        self.assertEqual(res["counts"]["needs_facts"], 1)
        self.assertEqual(res["ai"]["left"], 1)
        self.assertIn("AI 补写这次最多交给 Claude 2 批，还有 1 场下次运行再补", res["digest"]["warnings"])
        firsts = [items_in(p)[0]["when"] for p in claude.prompts]
        self.assertEqual(firsts, sorted(firsts), "soonest events first")

    def test_offline_runs_never_ask_claude(self):
        self.run_online(FakeWeb(dataset()))

        def boom(*_args):
            raise AssertionError("an offline run must not call Claude")

        res = pipeline.run(self.paths, self.cfg, None, now=NOW, offline=True, log=lambda m: None,
                           ai=self.runner(boom))
        self.assertIsNone(res["ai"])

    def test_missing_claude_is_reported(self):
        self.cfg["ai"]["command"] = os.path.join(new_tmp_dir("noclaude"), "claude")
        runner = ai_fill.make_runner(self.cfg, log=lambda m: None)
        res = pipeline.run(self.paths, self.cfg, self.http(FakeWeb(dataset())), now=NOW, log=lambda m: None,
                           ai=runner)
        self.assertTrue(any("找不到 claude 命令" in w for w in res["digest"]["warnings"]))
        self.assertEqual(res["counts"]["needs_facts"], 9)
        self.cfg["ai"]["enabled"] = False
        self.assertIsNone(ai_fill.make_runner(self.cfg))


class ReplyAndCommandTest(unittest.TestCase):
    def test_reading_the_answer(self):
        self.assertEqual(ai_fill.parse_reply('{"items": [{"api_id": "evt-1"}]}'), [{"api_id": "evt-1"}])
        self.assertEqual(ai_fill.parse_reply('前言\n```json\n{"items": []}\n```\n后记'), [])
        self.assertEqual(ai_fill.parse_reply('结果：{"items": [1, {"api_id": "x"}]} 完'), [{"api_id": "x"}])
        for bad in ("没有 JSON", '{"items": 3}', "{broken", ""):
            with self.assertRaises(ai_fill.AIError):
                ai_fill.parse_reply(bad)

    def stand_in(self, body):
        folder = new_tmp_dir("claude-cmd")
        path = os.path.join(folder, "claude")
        with open(path, "x", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\n" + body)
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        return folder, path

    def test_the_command_line_call(self):
        folder, path = self.stand_in(
            'printf "%s\\n" "$@" > "$(dirname "$0")/args.txt"\ncat > "$(dirname "$0")/stdin.txt"\n'
            'echo \'{"type":"result","is_error":false,"result":"{\\"items\\": []}"}\'\n')
        self.assertEqual(ai_fill.find_claude(path), path)
        out = ai_fill.call_claude(path, "提示文字", "sonnet", 30, cwd=folder)
        self.assertEqual(out, '{"items": []}')
        with open(os.path.join(folder, "args.txt"), encoding="utf-8") as fh:
            args = fh.read().split("\n")
        self.assertEqual(args[:3], ["-p", "--model", "sonnet"])
        self.assertEqual(args[args.index("--tools") + 1], "", "Claude gets no tools")
        for flag in ("--strict-mcp-config", "--no-session-persistence"):
            self.assertIn(flag, args)
        self.assertNotIn("disableAllHooks", " ".join(args), "the user's own hooks stay on")
        with open(os.path.join(folder, "stdin.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "提示文字")

    def test_the_answer_comes_back_already_checked(self):
        # 2026-12-06 21:58: Claude's text had an English " inside a Chinese sentence, left unescaped
        broken = '{"items": [{"api_id": "evt-1", "fill": {"title_zh": "AI 如何超越"聊天""}}]}'
        with self.assertRaisesRegex(ai_fill.AIError, "Expecting ',' delimiter"):
            ai_fill.parse_reply(broken)
        # with --json-schema, Claude Code hands back the answer already parsed in "structured_output"
        folder, path = self.stand_in('printf "%s\\n" "$@" > "$(dirname "$0")/args.txt"\ncat > /dev/null\n'
                                     'cat "$(dirname "$0")/reply.json"\n')
        good = {"items": [{"api_id": "evt-1", "fill": {"title_zh": 'AI 如何超越"聊天"'}}]}
        with open(os.path.join(folder, "reply.json"), "x", encoding="utf-8") as fh:
            json.dump({"type": "result", "is_error": False, "result": broken, "structured_output": good}, fh,
                      ensure_ascii=False)
        out = ai_fill.call_claude(path, "x", "sonnet", 30, cwd=folder)
        self.assertEqual(ai_fill.parse_reply(out), good["items"])
        with open(os.path.join(folder, "args.txt"), encoding="utf-8") as fh:
            args = fh.read().split("\n")
        self.assertEqual(json.loads(args[args.index("--json-schema") + 1]), ai_fill.REPLY_SCHEMA)

    def test_the_shape_asked_for_one_batch(self):
        both, facts, stars = ({"api_id": "evt-a"}, ["facts", "judgement"]), ({"api_id": "evt-b"}, ["facts"]), (
            {"api_id": "evt-c"}, ["judgement", "route"])
        schema = ai_fill.reply_schema([both, facts, stars])
        listing = schema["properties"]["items"]
        self.assertEqual(listing["minItems"], 3, "every event answered")
        item = listing["items"]
        self.assertEqual(item["properties"]["api_id"]["enum"], ["evt-a", "evt-b", "evt-c"])
        rules = {r["if"]["properties"]["api_id"]["const"]: r["then"] for r in item["allOf"]}
        self.assertEqual(rules["evt-a"]["properties"]["fill"]["required"],
                         ["title_zh", "detailed_intro_zh", "recommendation_stars", "recommendation_reason"],
                         "Chinese text and stars: the stars can no longer be left out (2026-12-06 22:08)")
        self.assertEqual(rules["evt-b"]["properties"]["fill"]["required"], ["title_zh", "detailed_intro_zh"])
        self.assertEqual(rules["evt-c"], {"properties": {"fill": {"required": ["recommendation_stars",
                                                                               "recommendation_reason"]}},
                                          "required": ["route"]})
        fill = item["properties"]["fill"]
        self.assertEqual(sorted(fill["properties"]), sorted(FACT_FIELDS + JUDGEMENT_FIELDS))
        self.assertFalse(fill["additionalProperties"], "no field under another name")
        self.assertEqual(fill["properties"]["format"]["items"]["enum"], FORMS)
        generic = ai_fill.REPLY_SCHEMA["properties"]["items"]
        self.assertEqual((generic["minItems"], "allOf" in generic["items"]), (0, False))

    def test_full_width_punctuation_next_to_chinese(self):
        fix = ai_fill.cjk_punctuation
        self.assertEqual(fix("AI Signals 第 37 期:天气、漫画、交通、企业与医疗 AI,外加知识问答"),
                         "AI Signals 第 37 期：天气、漫画、交通、企业与医疗 AI，外加知识问答")
        self.assertEqual(fix("Lovable 与红牛(Red Bull)联合建造之夜,由 YFL 主办"),
                         "Lovable 与红牛（Red Bull）联合建造之夜，由 YFL 主办")
        self.assertEqual(fix("内容偏入门, 但有 MCP;为什么?太好了!"), "内容偏入门，但有 MCP；为什么？太好了！")
        self.assertEqual(fix("「需审核」,路程 43 分钟"), "「需审核」，路程 43 分钟")
        for same in ("18:00 签到；18:30 开场", "https://luma.com/abc", "约 1,000 人", "Week 5: How AI Goes Beyond Chat",
                     "Jane Doe｜CTO, Acme｜AI 研究", "(英文 note)", "f(x)"):
            self.assertEqual(fix(same), "（英文 note）" if same == "(英文 note)" else same, same)
        self.assertEqual(fix({"c": ["第一名:500 英镑"], "n": 3, "ok": True}), {"c": ["第一名：500 英镑"], "n": 3, "ok": True})

    def test_a_claude_code_without_json_schema_is_asked_again_without_it(self):
        folder, path = self.stand_in(
            "cat > /dev/null\n"
            "for a in \"$@\"; do if [ \"$a\" = \"--json-schema\" ]; then "
            "echo \"error: unknown option '--json-schema'\" >&2; exit 1; fi; done\n"
            'printf "%s\\n" "$@" > "$(dirname "$0")/args.txt"\n'
            'echo \'{"type":"result","is_error":false,"result":"{\\"items\\": []}"}\'\n')
        self.assertEqual(ai_fill.call_claude(path, "x", "sonnet", 30, cwd=folder), '{"items": []}')
        with open(os.path.join(folder, "args.txt"), encoding="utf-8") as fh:
            self.assertNotIn("--json-schema", fh.read().split("\n"))

    def test_command_line_failures(self):
        _, path = self.stand_in('echo "Please run /login" >&2\nexit 1\n')
        with self.assertRaisesRegex(ai_fill.AIError, "退出码 1.*Please run /login"):
            ai_fill.call_claude(path, "x", "sonnet", 30)
        _, path = self.stand_in('echo \'{"is_error": true, "result": "usage limit reached"}\'\n')
        with self.assertRaisesRegex(ai_fill.AIError, "usage limit"):
            ai_fill.call_claude(path, "x", "sonnet", 30)
        self.assertIsNone(ai_fill.find_claude(os.path.join(new_tmp_dir("none"), "claude")))

    def test_debug_file_and_a_call_that_hangs(self):
        folder, path = self.stand_in(
            'printf "%s\\n" "$@" > "$(dirname "$0")/args.txt"\ncat > /dev/null\n'
            'echo \'{"type":"result","is_error":false,"result":"{\\"items\\": []}"}\'\n')
        debug = os.path.join(folder, "debug.txt")
        ai_fill.call_claude(path, "x", "sonnet", 30, cwd=folder, debug_file=debug)
        with open(os.path.join(folder, "args.txt"), encoding="utf-8") as fh:
            args = fh.read().split("\n")
        self.assertEqual(args[args.index("--debug-file") + 1], debug)
        _, slow = self.stand_in('cat > /dev/null\necho "starting up" >&2\nexec sleep 5\n')
        with self.assertRaisesRegex(ai_fill.AIError, r"^Claude 超过 1 秒没有回答（它最后输出：starting up）$"):
            ai_fill.call_claude(slow, "x", "sonnet", 1)

    def test_a_retry_writes_claude_codes_debug_log_into_logs(self):
        # a stand-in that fails unless asked for a debug log, so every batch needs its retry
        folder, path = self.stand_in(
            'cat > /dev/null\ndbg=""\nprev=""\n'
            'for a in "$@"; do if [ "$prev" = "--debug-file" ]; then dbg="$a"; fi; prev="$a"; done\n'
            'if [ -z "$dbg" ]; then echo "hung up" >&2; exit 1; fi\n'
            'echo "debug log" > "$dbg"\n'
            'echo \'{"type":"result","is_error":false,"result":"{\\"items\\": []}"}\'\n')
        cfg = deep_merge(DEFAULTS, {"ai": {"command": path}})
        cfg["_warnings"] = []
        logs = os.path.join(folder, "logs")
        wait, ai_fill.RETRY_WAIT_SECONDS = ai_fill.RETRY_WAIT_SECONDS, 0
        try:
            runner = ai_fill.make_runner(cfg, log=lambda m: None, logs_dir=logs)
            http = Http("test", opener=FakeWeb(dataset()), sleep=lambda s: None, log=lambda m: None)
            res = pipeline.run(Paths(new_tmp_dir("ai-retry")), cfg, http, now=NOW, log=lambda m: None, ai=runner)
        finally:
            ai_fill.RETRY_WAIT_SECONDS = wait
        self.assertEqual((res["ai"]["calls"], res["ai"]["retries"], res["ai"]["failed_calls"]), (4, 2, 0))
        made = sorted(os.listdir(logs))
        self.assertEqual(len(made), 2, made)
        for name in made:
            self.assertRegex(name, r"^claude_debug_\d{8}_\d{6}(_\d+)?\.txt$", "a new file each time, never one reused")

    def test_postcode(self):
        self.assertEqual(ai_fill.postcode("EC1A1BB"), "EC1A 1BB")
        self.assertEqual(ai_fill.postcode("sw1a 1aa"), "SW1A 1AA")


class EveningRunTest(unittest.TestCase):
    """A manual run in the morning must not stop the evening run (2026-12-05)."""

    def test_only_a_run_after_run_after_counts(self):
        now = dt.datetime(2026, 12, 5, 17, 50, tzinfo=LONDON)
        ok = lambda at: {"status": "ok", "run_at": at}
        self.assertFalse(cli.ran_this_evening(ok("2026-12-05T01:30:00+00:00"), now, (17, 45)))
        self.assertTrue(cli.ran_this_evening(ok("2026-12-05T17:46:00+00:00"), now, (17, 45)))
        self.assertFalse(cli.ran_this_evening(ok("2026-12-04T18:05:00+00:00"), now, (17, 45)), "yesterday")
        self.assertFalse(cli.ran_this_evening({"status": "error", "run_at": "2026-12-05T18:00:00+00:00"}, now,
                                              (17, 45)))
        self.assertTrue(cli.ran_this_evening({"status": "ok"}, now, (17, 45)), "old records: as before")
        summer = dt.datetime(2026, 7, 1, 18, 0, tzinfo=LONDON)
        self.assertTrue(cli.ran_this_evening(ok("2026-07-01T16:50:00+00:00"), summer, (17, 45)), "17:50 BST")


class AIConfigTest(unittest.TestCase):
    def write(self, text):
        path = os.path.join(new_tmp_dir("cfg"), "config.jsonc")
        with open(path, "x", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def test_defaults_and_mistakes(self):
        cfg = load_config(self.write('{"ai": {"model": "opus"}}'))
        self.assertEqual((cfg["ai"]["enabled"], cfg["ai"]["model"], cfg["ai"]["facts_per_call"]), (True, "opus", 8))
        for bad in ('{"ai": {"enabled": "yes"}}', '{"ai": {"model": " "}}', '{"ai": {"max_calls_per_run": 99}}'):
            with self.assertRaises(ConfigError):
                load_config(self.write(bad))


if __name__ == "__main__":
    unittest.main()
