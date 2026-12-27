"""Unit tests for the page display pieces (luma_digest/view.py) and the Chinese-only competition rule.

The inputs are written the way the real data is (the Kimi 12-02 import and the rule fallbacks).
"""

import os
import re
import tempfile
import unittest

from luma_digest import view
from luma_digest.enrichment import EnrichmentStore, english_phrases, validate_fill


def new_tmp_dir(tag):
    # Never deleted by the tests (the project's rule: nothing is deleted without asking).
    return tempfile.mkdtemp(prefix="luma-digest-test-%s-" % tag)


class SplitTest(unittest.TestCase):
    def test_separators_inside_brackets_are_kept(self):
        self.assertEqual(view.split_top("全天小食（无正式午餐、有水果）；评审后饮品", "；、"),
                         ["全天小食（无正式午餐、有水果）", "评审后饮品"])
        self.assertEqual(view.split_top("“A；B”；C", "；"), ["“A；B”", "C"])
        self.assertEqual(view.split_top("没关上的括号（第一项；第二项", "；"), ["没关上的括号（第一项", "第二项"])


class VenueTransitTest(unittest.TestCase):
    def test_private_venue_and_time_only(self):
        self.assertEqual(view.venue_text({"venue": "South Kensington，伦敦（私密场地，报名后公布）",
                                          "venue_private": True}), "私密")
        self.assertEqual(view.venue_text({"venue": "Clutha House, London SW1P 3AY", "venue_private": False}),
                         "Clutha House, London SW1P 3AY")
        self.assertEqual(view.transit_text({"tfl_minutes": 37, "transit": "约 37 分钟（Circle line → 巴士 73）"}),
                         "约 37 分钟")
        self.assertEqual(view.transit_text({"tfl_minutes": None, "venue": "线上活动"}), "线上活动，不用出门")
        self.assertEqual(view.transit_text({"tfl_minutes": None, "venue": "伦敦"}), "未知")


class GuestTest(unittest.TestCase):
    def test_summary_formats(self):
        self.assertEqual(
            view.guest_rows({"guests": "圆桌主持：Federico Paoletti（Exogene）、Brian Wang（ARIA）；主持 Oliver Bailey"}),
            [["Federico Paoletti", "Exogene（圆桌主持）"], ["Brian Wang", "ARIA（圆桌主持）"], ["Oliver Bailey", "主持"]])
        self.assertEqual(view.guest_rows({"guests": "Olivia Pakeltyte、Josie White（主办）"}),
                         [["Olivia Pakeltyte", "主办"], ["Josie White", "主办"]])
        self.assertEqual(
            view.guest_rows({"guests": "Armend Avdijaj（GlassFlow）、Mostafa Elgayar、Mubarak (Moby) Marafa（主办）"}),
            [["Armend Avdijaj", "GlassFlow"], ["Mostafa Elgayar", "未注明"], ["Mubarak (Moby) Marafa", "主办"]])
        self.assertEqual(
            view.guest_rows({"guests": "Anastasia Kundush（Alpic 产品负责人）、Fresha 一位讲者（姓名未注明）"}),
            [["Anastasia Kundush", "Alpic 产品负责人"], ["（姓名未注明）", "Fresha 一位讲者"]])
        self.assertEqual(view.guest_rows({"guests": "炉边对话：Enzo（HawkFi）；评委来自 McKinsey、Wise、Meta"}),
                         [["Enzo", "HawkFi（炉边对话）"], ["（姓名未注明）", "评委，来自 McKinsey、Wise、Meta"]])
        self.assertEqual(view.guest_rows({"guests": "未注明"}), [])

    def test_backgrounds_first_then_summary(self):
        pub = {"speaker_backgrounds": ["Paul Carleton｜Member of Technical Staff，Anthropic｜讲 Claude 与 MCP 的企业用法",
                                       "Sohail Pathan｜Senior Developer Advocate，Okta｜描述未写更多背景"],
               "guests": "Paul Carleton（Anthropic）、Sohail Pathan（Okta）、Lucy Kemp（主办）"}
        self.assertEqual(view.guest_rows(pub), [["Paul Carleton", "Member of Technical Staff，Anthropic"],
                                                ["Sohail Pathan", "Senior Developer Advocate，Okta"],
                                                ["Lucy Kemp", "主办"]])
        self.assertEqual(view.background_rows(pub), ([["Paul Carleton", "讲 Claude 与 MCP 的企业用法"]], []))

        pub = {"speaker_backgrounds": ["Pranav Singhal｜Founder，Argo Compute"],
               "guests": "技术分享：Pranav Singhal（Argo Compute）；评委：Ahmed Fadhluddin、Pranav Singhal"}
        self.assertEqual(view.guest_rows(pub), [["Pranav Singhal", "Founder，Argo Compute（技术分享、评委）"],
                                                ["Ahmed Fadhluddin", "评委"]])

        # a position that already ends in a short label gets the new one inside the same brackets
        pub = {"speaker_backgrounds": ["Pranav Singhal｜工程负责人，Argo Compute；前 Palantir FDE（评委）"],
               "guests": "技术分享：Pranav Singhal（Argo Compute）"}
        self.assertEqual(view.guest_rows(pub), [["Pranav Singhal", "工程负责人，Argo Compute；前 Palantir FDE（评委、技术分享）"]])

        pub = {"speaker_backgrounds": ["Dom Pimenta｜CEO，Tortus"], "guests": "Dr Dom Pimenta（Tortus）、Kate Shields"}
        self.assertEqual(view.guest_rows(pub), [["Dom Pimenta", "CEO，Tortus"], ["Kate Shields", "未注明"]])

        pub = {"speaker_backgrounds": ["未注明：描述未点名讲者；AISA 创始人到场回答问题（未写姓名）"], "guests": "未注明"}
        self.assertEqual(view.guest_rows(pub), [])
        self.assertEqual(view.background_rows(pub), ([], ["描述未点名讲者；AISA 创始人到场回答问题（未写姓名）"]))


class AgendaTest(unittest.TestCase):
    def test_time_and_item_rows(self):
        self.assertEqual(
            view.agenda_rows("17:00 入场饮品；17:20 欢迎；18:00–19:30 工作坊（描述未给细分时间）；19:30 起分组圈子；"
                             "先工作坊后读书讨论（未写具体时间）"),
            [["17:00", "入场饮品"], ["17:20", "欢迎"], ["18:00–19:30", "工作坊（描述未给细分时间）"],
             ["19:30 起", "分组圈子"], ["", "先工作坊后读书讨论（未写具体时间）"]])
        # the rule fallback keeps the description's own lines
        self.assertEqual(view.agenda_rows("18:00 // Arrive；6pm - Doors open；18:20 – 19:00 Q&A"),
                         [["18:00", "Arrive"], ["6pm", "Doors open"], ["18:20 – 19:00", "Q&A"]])
        self.assertEqual(view.agenda_rows("未注明"), [])
        self.assertEqual(view.agenda_rows("2 场演讲；交流"), [["", "2 场演讲"], ["", "交流"]])
        self.assertEqual(view.agenda_rows("10:30–15:00 黑客松；15:00 前提交演示视频；18:00 前台签到"),
                         [["10:30–15:00", "黑客松"], ["15:00 前", "提交演示视频"], ["18:00", "前台签到"]])
        self.assertEqual(view.agenda_rows("未注明（描述被截断）"), [])
        self.assertEqual(view.agenda_note("未注明（描述被截断）"), "未注明（描述被截断）")
        self.assertEqual(view.agenda_rows("先工作坊后读书讨论（未写具体时间）"), [])
        self.assertEqual(view.agenda_note("先工作坊后读书讨论（未写具体时间）"), "先工作坊后读书讨论（未写具体时间）")


class ListTest(unittest.TestCase):
    def test_parallel_items_one_per_line(self):
        self.assertEqual(view.food_items("描述提到：披萨、饮品"), ["披萨", "饮品"])
        self.assertEqual(view.food_items("全天小食（无正式午餐）；评审后饮品"), ["全天小食（无正式午餐）", "评审后饮品"])
        self.assertEqual(view.food_items("未注明"), ["未注明"])
        self.assertEqual(
            view.why_items("黑客松/比赛，有奖金/奖品（$1,200、$1,000）；偏技术、可动手（engineers、developers）。"
                           "免费，需主办方审核，约 37 分钟。"),
            ["黑客松/比赛，有奖金/奖品（$1,200、$1,000）", "偏技术、可动手（engineers、developers）",
             "免费，需主办方审核，约 37 分钟"])
        rows = view.host_rows({"hosts": ["Encode Club", "Ana Williams"], "calendar": "Encode London",
                               "sponsors_partners": "Anthropic、ElevenLabs"})
        self.assertEqual(rows, [["主办/联合主办", ["Encode Club", "Ana Williams"]], ["日历", ["Encode London"]],
                                ["赞助与合作方", ["Anthropic", "ElevenLabs"]]])
        rows = view.audience_rows({"audience_and_capacity": "约 120 人报名。适合人群：创始人、工程师",
                                   "audience_zh": "创始人、工程师"})
        self.assertEqual(rows, [["人数", ["约 120 人报名"]], ["适合人群", ["创始人", "工程师"]]])
        self.assertEqual(view.labelled_items("合作：Google Cloud、Superteam UK；主办：sequel；Argo Compute（描述中参与）"),
                         ["合作：Google Cloud", "合作：Superteam UK", "主办：sequel", "Argo Compute（描述中参与）"])
        pub = {"registration_questions_full": [{"en": "Year of study", "options": "1st year / 2nd year / PhD"},
                                               {"en": "GitHub", "options": None},
                                               {"en": "Role", "options": "Finance / accounting / Other",
                                                "options_list": ["Finance / accounting", "Other"]}]}
        self.assertEqual(view.question_options(pub), [["1st year", "2nd year", "PhD"], [], ["Finance / accounting", "Other"]])

    def test_notes_skip_what_is_already_an_exclusion(self):
        pub = {"exclusions": [{"code": "other_school_only", "label": "仅限 UCL 的学生/成员", "hard": True}],
               "restrictions": [{"kind": "school", "label": "仅限 UCL 的学生/成员", "applies": True},
                                {"kind": "language", "label": "中文活动", "applies": False}]}
        self.assertEqual(view.notes(pub), ["中文活动"])
        pub = {"exclusions": [], "restrictions": [{"kind": "students", "label": "面向学生", "applies": False}]}
        self.assertEqual(view.notes(pub), ["面向学生"])


class CompetitionTest(unittest.TestCase):
    def test_rows_from_ai_text(self):
        pub = {"competition": True, "competition_detail": {
            "c": "一天的金融科技黑客松", "t": "Alfrd × Cognition 赛道：处在中间环节的智能体；Solana 赛道：会流动的钱",
            "p": "未注明", "m": "第一名 $500；第二名 $300", "o": "午餐"}}
        self.assertEqual(view.competition_rows(pub), [
            ["比赛内容", ["一天的金融科技黑客松"]],
            ["主题/赛道", ["Alfrd × Cognition 赛道：处在中间环节的智能体", "Solana 赛道：会流动的钱"]],
            ["奖品", ["未注明"]], ["奖金", ["第一名 $500", "第二名 $300"]], ["福利", ["午餐"]]])
        self.assertEqual(view.competition_rows({"competition": False}), [])

    def test_without_ai_text_no_english_is_shown(self):
        pub = {"competition": True, "competition_hints_en": {
            "cc": ["Build an agent that helps people"], "cm": ["1st place wins £1,000 and 2nd place £500"]},
               "prize": {"kind": "cash", "cash": ["£1,000", "£500"]}}
        rows = view.competition_rows(pub)
        self.assertEqual([r[0] for r in rows], ["比赛内容", "主题/赛道", "奖品", "奖金", "福利"])
        for _label, items in rows:
            for item in items:
                self.assertIsNone(re.search(r"[A-Za-z]{3,}", item), item)
        self.assertEqual(rows[3][1][0], "描述里写的现金奖：£1,000、£500")
        # credits or subscription values are never shown as prize money
        rows = view.competition_rows({"competition": True, "prize": {"kind": "noncash", "cash": []}})
        self.assertEqual(rows[3][1], [view.TODO_ZH])

    def test_english_left_in_competition_detail_is_flagged(self):
        self.assertTrue(english_phrases({"t": "两条赛道：“Alfrd x Cognition: Agents in the Middle”"}))
        self.assertEqual(english_phrases({"p": "每人 Devin Max 六个月（价值 $1,200）", "t": "Alfrd x Cognition 赛道"}), [])
        _clean, warnings = validate_fill({"competition_detail": {"c": "Build a trading strategy with Claude"}})
        self.assertTrue(any("英文原句" in w for w in warnings), warnings)
        store = EnrichmentStore(os.path.join(new_tmp_dir("enrich"), "enrichment.json"))
        store.data["evt-1"] = {"facts": {"title_zh": "交易游戏", "detailed_intro_zh": "介绍",
                                         "competition_detail": {"c": "Build a trading strategy with Claude"}},
                               "facts_meta": {"desc_hash": "h1"}}
        need, why = store.status("evt-1", "h1", "p1")
        self.assertIn("facts", need)
        self.assertIn("比赛信息里还有英文原句，需要改成中文描述", why)
        store.data["evt-1"]["facts"]["competition_detail"] = {"c": "用 Claude 做一个交易策略，再路演"}
        need, _why = store.status("evt-1", "h1", "p1")
        self.assertNotIn("facts", need)

    def test_product_names_in_brackets_are_not_english_sentences(self):
        # 2026-12-06: product names keep both languages; in Chinese text 「中文名（English Name）」
        self.assertEqual(english_phrases({"o": "一个月的 VASA 灵感 MCP 专业版（VASA Inspiration MCP Pro）"}), [])
        self.assertEqual(english_phrases({"o": "谷歌初创企业云计划（Google for Startups Cloud Program）"}), [])
        self.assertEqual(english_phrases({"o": "VASA Inspiration MCP Pro 一个月"}), ["VASA Inspiration MCP Pro"],
                         "without the Chinese in front it is still flagged (12-06: Orchestra was asked again every run)")
        self.assertTrue(english_phrases({"c": "做一个交易策略（Build a trading strategy with Claude and pitch it to judges）"}),
                        "a whole English sentence in brackets is still one")

    def test_stars_are_given_again_when_the_registration_state_changes(self):
        # 2026-12-05: 「需审核择优录取，剩 18 个名额，建议尽早报名」 on a card that said 已满，只能候补
        store = EnrichmentStore(os.path.join(new_tmp_dir("enrich"), "enrichment.json"))
        store.data["evt-1"] = {"facts": {"title_zh": "黑客松", "detailed_intro_zh": "介绍"}, "facts_meta": {"desc_hash": "h1"},
                               "judgement": {"recommendation_stars": 5, "recommendation_reason": "需审核，值得去"},
                               "judgement_meta": {"prefs_hash": "p1", "state": "免费需审核"}}
        self.assertEqual(store.status("evt-1", "h1", "p1", "免费需审核"), ([], []))
        self.assertEqual(store.status("evt-1", "h1", "p1", "已满可候补"),
                         (["judgement"], ["报名状态变了（免费需审核 → 已满可候补），需要重新评分"]))
        self.assertEqual(store.status("evt-1", "h1", "p1"), ([], []), "no state given: not checked")
        del store.data["evt-1"]["judgement_meta"]["state"]  # stars given before 2026-12-06: re-done once
        self.assertEqual(store.status("evt-1", "h1", "p1", "免费需审核"),
                         (["judgement"], ["评分时没有记下报名状态，按现在的状态（免费需审核）重新评分"]))
        self.assertEqual(store.status("evt-1", "h1", "p2", "已满可候补")[1], ["偏好已更新，需要重新评分"])


if __name__ == "__main__":
    unittest.main()
