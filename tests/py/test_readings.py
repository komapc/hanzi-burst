"""Readings and meanings a learner sees next to each other (HSK quiz, /c/, /hsk/, phrases), and the phrase pool.
No data/raw needed: pure functions on small inputs and the committed site/phrase.json, site/pool.json."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import breakdown  # noqa: E402
import fetch_phrases  # noqa: E402


class TraditionalOnly(unittest.TestCase):
    LINES = [
        "# CC-CEDICT",
        "麼 么 [me5] /interrogative final particle/",
        "么 幺 [yao1] /variant of 幺/",              # 么 on the traditional side of a variant pair
        "什麼 什么 [shen2 me5] /what?/",
        "座標 坐标 [zuo4 biao1] /coordinate/",        # 座 on the traditional side
        "座 座 [zuo4] /seat/",
        "樓 楼 [lou2] /building/",
        "著名 著名 [zhu4 ming2] /famous/",
        "看著 看着 [kan4 zhe5] /to look at/",
    ]

    def test_a_character_used_in_simplified_words_is_not_traditional(self):   # no phrase had 什么
        trad = fetch_phrases.traditional_only_chars(self.LINES)
        self.assertNotIn("么", trad)
        self.assertNotIn("座", trad)
        self.assertIn("麼", trad)
        self.assertIn("樓", trad)

    def test_traditional_in_tatoeba_sentences_stays_out(self):   # 看著, 於是, 乾淨 although 著名 is simplified
        self.assertIn("著", fetch_phrases.traditional_only_chars(self.LINES))
        self.assertLessEqual({"著", "於", "乾"}, fetch_phrases.traditional_only_chars([]))


class HeadlineReading(unittest.TestCase):
    # the first reading belongs to the first meaning (MMH: 只 zhī next to «only», 长 zhǎng next to «long»)
    FIRST = {"只": "zhǐ", "长": "cháng", "干": "gān", "倒": "dǎo", "吧": "ba", "呢": "ne", "漂": "piāo", "似": "sì",
             "尽": "jìn", "绩": "jì", "卷": "juàn", "率": "shuài", "咳": "ké", "茄": "qié"}

    def test_overrides(self):
        for ch, py in self.FIRST.items():
            self.assertEqual(breakdown.PINYIN_OVERRIDES[ch][0], py, ch)

    def test_phrase_json_is_regenerated(self):
        chars = json.loads((ROOT / "site/phrase.json").read_text(encoding="utf-8"))["chars"]
        for ch, py in self.FIRST.items():
            if ch in chars:
                self.assertEqual(chars[ch]["pinyin"][0], py, ch)

    def test_root_meanings_are_not_first(self):   # the quiz asked 题 = «лоб», 被 = «постельное бельё»
        old = {"题": "forehead", "运": "to run", "示": "altar", "被": "bedding", "汽": "gasoline", "衣": "cloth",
               "青": "nature's color", "希": "rare", "永": "long", "险": "narrow pass", "靠": "nearby", "厂": "cliff"}
        for ch, gloss in old.items():
            en, ru = breakdown.DEFINITION_OVERRIDES[ch]
            self.assertNotIn(gloss, [x.strip() for x in en.split(";")[0].split(",")], ch)
            self.assertTrue(ru.split(";")[0], ch)


class ContextReading(unittest.TestCase):
    def test_zhi(self):
        self.assertEqual(breakdown.context_reading("只", "一", "猫"), ["zhī"])       # 一只猫
        self.assertEqual(breakdown.context_reading("只", "这", "苹果"), ["zhī"])     # 这只苹果
        self.assertEqual(breakdown.context_reading("只", "我", "去"), ["zhǐ"])       # 我只去过一次
        self.assertEqual(breakdown.context_reading("只", "那", "会"), ["zhǐ"])       # 那只会在电影里发生
        self.assertEqual(breakdown.context_reading("只", "", "剩下"), ["zhǐ"])       # 只剩下两天了

    def test_dao(self):
        self.assertEqual(breakdown.context_reading("倒", "树", "在"), ["dǎo"])       # 树倒在了地上
        self.assertEqual(breakdown.context_reading("倒", "杯子", "满"), ["dào"])     # 杯子倒满了牛奶

    def test_other_words_use_the_dictionary(self):
        self.assertIsNone(breakdown.context_reading("好", "很", ""))


class Pool(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pool = json.loads((ROOT / "site/pool.json").read_text(encoding="utf-8"))
        cls.phrases = cls.pool + json.loads((ROOT / "site/phrase.json").read_text(encoding="utf-8"))["phrases"]

    def test_question_words(self):
        for w in ("什么", "怎么", "这么", "那么"):
            self.assertGreater(sum(w in p["zh"] for p in self.pool), 5, w)

    def test_particle_ba(self):
        got = {tuple(w["pinyin"]) for p in self.phrases for w in p["words"] if w["word"] == "吧" and "pinyin" in w}
        self.assertEqual(got, {("ba",)})

    def test_no_duplicates(self):
        zh = [p["zh"] for p in self.pool]
        self.assertEqual(len(zh), len(set(zh)))


if __name__ == "__main__":
    unittest.main()
