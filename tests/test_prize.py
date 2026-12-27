"""Unit tests for luma_digest/prize.py: cash prizes versus credits, subscriptions and other prizes.

The English snippets are shortened from real event pages (ALFRD, ComputeWorks, East London AI Summit,
Disrupt the Ordinary, Gaming Hack, Wellness Hackathon); the Chinese ones follow the AI field format.
"""

import unittest

from luma_digest import prize


class EnglishTest(unittest.TestCase):
    def test_cash_versus_the_value_of_a_subscription(self):
        desc = ("Alfrd x Cognition track:\n"
                "1st: 6 months of Devin Max for each team member ($1,200 each), plus a slot to present your build to CFOs.\n"
                "2nd: 4 months of Devin Max for each team member ($800 each)\n"
                "Solana track:\n"
                "1st: $500 in stablecoins\n2nd: $300 in stablecoins\n3rd: $200 in stablecoins, paid to a Solana wallet\n"
                "Build bounty: the top three can also earn up to $1,000 if Alfrd adopts their build\n"
                "Everyone who takes part gets over $250 of AI tools: Devin Max for one month ($200)")
        r = prize.analyze("ALFRD Hackathon", desc)
        self.assertEqual(r["cash"], ["$1,000", "$500", "$300", "$200"])
        self.assertTrue(r["noncash"])
        self.assertIsNone(r["pool"])

    def test_pool_and_places(self):
        r = prize.analyze("East London AI Summit 2026 + £3,000 AI Challenge",
                          "Win a share of £3,000.\n£1,500, £1,000 and £500 for the top three.")
        self.assertEqual(r["pool"], "£3,000")
        self.assertEqual(r["cash"], ["£3,000", "£1,500", "£1,000", "£500"])

    def test_track_names_and_startup_credits(self):
        r = prize.analyze("ComputeWorks",
                          "$1,000 for Track 1 winner (Stop Wasting Compute)\n"
                          "$1,000 for Track 3 winner (Verifiable AI Agents), powered by Solana\n"
                          "Google Cloud credits for the winning teams, on top of the cash prizes\n"
                          "A fast track into the Google for Startups Cloud Program with up to $350,000 in credits "
                          "for AI-first, VC-backed startups")
        self.assertEqual(r["cash"], ["$1,000"])
        self.assertTrue(r["noncash"])

    def test_worth_and_credits_are_not_cash(self):
        r = prize.analyze("Disrupt the Ordinary Hackathon",
                          "Overall Winning Team: 3 months of ElevenLabs Pro for every team member, worth $297 per "
                          "person, with 600,000 credits per month.")
        self.assertEqual((r["cash"], r["noncash"]), ([], True))
        r = prize.analyze("Gaming Hack", "Best Overall: 12,000 Manus Credits per person")
        self.assertEqual((r["cash"], r["noncash"]), ([], True))

    def test_amounts_that_are_not_prizes(self):
        self.assertEqual(prize.analyze("AI Summit", "Tickets are £20. Early bird £10 until Friday.")["cash"], [])
        self.assertEqual(prize.analyze("Founders night", "Our last winner raised $2M from top investors.")["cash"], [])
        self.assertEqual(prize.analyze("Christmas social", "There will be a prize draw for a £50 voucher.")["cash"], [])
        r = prize.analyze("Pitch night", "A £5,000 prize fund for the best pitch.")
        self.assertEqual((r["cash"], r["pool"]), (["£5,000"], "£5,000"))
        # https://luma.com/qga6hf4t (Orchestra Hackathon): a sponsor's reward for filling in a survey
        r = prize.analyze("Orchestra Hackathon", "Perks:\nbrox.ai: platform access to test your idea on digital twins "
                                                 "of your target customers while you build, plus $50 cash for "
                                                 "completing a short survey")
        self.assertEqual(r["cash"], [], "a survey reward is not a prize")

    def test_to_be_announced_and_unclear(self):
        self.assertTrue(prize.analyze("Wellness Hackathon", "Prizes to be announced.")["tbd"])
        r = prize.analyze("Buildathon", "Over $5,000 in prizes from our sponsors.")
        self.assertEqual((r["cash"], r["unclear"]), ([], ["$5,000"]))
        self.assertFalse(prize.analyze("Trading game", "The strategies that attract the most money win.")["prize_words"])

    def test_money_value(self):
        self.assertEqual(prize.money_value("$10k"), ("$", 10000.0))
        self.assertEqual(prize.money_value("500USDC"), ("$", 500.0))
        self.assertEqual(prize.money_value("€2.5m"), ("€", 2500000.0))


class ChineseFieldTest(unittest.TestCase):
    def test_ai_fields(self):
        a = prize.analyze_ai({
            "m": "Solana 赛道第一名：$500 稳定币；作品悬赏：前三名的作品如果被 Alfrd 采用，最多可再得 $1,000",
            "p": "总冠军：全队获得 Kickstart 创业资助项目面试、每位队员 3 个月 ElevenLabs Pro（每人价值 $297）"})
        self.assertEqual(a["cash"], ["$1,000", "$500"], "a subscription value next to 「资助」 is still not cash")
        self.assertTrue(a["noncash"])
        a = prize.analyze_ai({"m": "三名获奖者共分 £3,000；奖金分别为 £1,500、£1,000、£500", "p": "未注明"})
        self.assertEqual((a["pool"], a["cash"]), ("£3,000", ["£3,000", "£1,500", "£1,000", "£500"]))
        self.assertEqual(prize.analyze_ai({"m": "赛道一（别浪费算力）冠军 $1,000", "p": "未注明"})["cash"], ["$1,000"])
        self.assertEqual(prize.analyze_ai({"m": "冠军 1000 美元；亚军 1.5万英镑", "p": "未注明"})["cash"],
                         ["£15,000", "$1,000"])
        a = prize.analyze_ai({"m": "未注明", "p": "现场颁奖（具体奖品未注明）"})
        self.assertEqual((a["cash"], a["noncash"], a["unknown"]), ([], False, True))

    def test_labels(self):
        rule = prize.analyze("Hack", "1st: $500 in stablecoins. 2nd: $300 in stablecoins.")
        self.assertEqual(prize.combine(rule, None, True)["label"], "现金奖 最高 $500")
        self.assertEqual(prize.combine({"cash": ["£3,000"], "pool": "£3,000"}, None, False)["label"], "现金奖池 £3,000")
        self.assertEqual(prize.combine({"cash": ["$1,000"]}, None, True)["cash_items"], ["描述里写的现金奖：$1,000"])
        self.assertEqual(prize.combine({"cash": [], "noncash": True}, None, True)["label"], "有奖品（非现金）")
        self.assertEqual(prize.combine({"cash": [], "tbd": True}, None, True)["label"], "奖品待公布")
        self.assertEqual(prize.combine({"cash": [], "unclear": ["$5,000"]}, None, True)["label"],
                         "奖品总值 $5,000（未写明是否现金）")
        self.assertIsNone(prize.combine({"cash": [], "prize_words": True}, None, False)["kind"],
                          "only competitions get a plain prize label; any event gets the cash one")
        both = prize.combine({"cash": ["$1,000", "$500"]}, {"m": "第一名 $1,000 现金；第二名 $500 现金", "p": "未注明"}, True)
        self.assertEqual(both["cash_items"], ["第一名 $1,000 现金", "第二名 $500 现金"])

    ORCHESTRA = {  # what Claude wrote for https://luma.com/qga6hf4t on 2026-12-05 (shortened)
        "c": "一天内以 2–3 人团队开发 AI 原生运营项目，当晚演示",
        "p": "获胜者：Ramen Club 一年联合办公；最佳生成式媒体项目：价值 $1,000 的 fal 额度",
        "m": "获胜者可获现金（金额和名次未注明）",
        "o": "fal $20 额度；brox.ai 平台使用权，完成简短问卷另得 $50 现金；全天导师指导"}

    def test_the_ais_prize_money_wins(self):
        # 2026-12-05: the rules took the survey's "$50 cash" for a prize and the card said 「现金奖 $50」
        p = prize.combine({"cash": ["$50"], "noncash": True}, self.ORCHESTRA, True)
        self.assertEqual((p["kind"], p["label"], p["cash"]), ("cash", "现金奖（金额未写明）", []))
        self.assertEqual(p["cash_items"], ["获胜者可获现金（金额和名次未注明）"])
        p = prize.combine({"cash": ["$50"]}, {"m": "未注明", "p": "价值 $1,000 的 fal 额度"}, True)
        self.assertEqual((p["kind"], p["label"], p["cash"]), ("noncash", "有奖品（非现金）", []))
        self.assertFalse(prize.analyze_ai({"m": "无现金奖", "p": "未注明"})["cash_unspecified"])
        # 2026-12-06: Claude itself put the survey reward into 「奖金」
        p = prize.combine({"cash": []}, {"m": "优胜者现金奖（具体金额未注明）；完成 brox.ai 简短问卷可得 $50 现金",
                                         "p": "最佳生成式媒体项目：$1,000 fal 额度"}, True)
        self.assertEqual((p["label"], p["cash"], p["cash_items"]),
                         ("现金奖（金额未写明）", [], ["优胜者现金奖（具体金额未注明）"]))
        self.assertEqual(prize.analyze_ai({"m": "填写调研问卷可得 $20 现金；第一名 $300 现金", "p": "未注明"})["cash"],
                         ["$300"])
        # a pool the rules found still names the AI's amount when it is the same sum
        p = prize.combine({"cash": ["£3,000"], "pool": "£3,000"}, {"m": "前三名分 £3,000 奖金", "p": "未注明"}, True)
        self.assertEqual(p["label"], "现金奖池 £3,000")
        p = prize.combine({"cash": ["$50", "$5,000"], "pool": "$5,000"}, {"m": "冠军 $1,000 现金", "p": "未注明"}, True)
        self.assertEqual((p["label"], p["pool"]), ("现金奖 $1,000", None))


if __name__ == "__main__":
    unittest.main()
