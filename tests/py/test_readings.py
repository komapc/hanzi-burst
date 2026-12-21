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
             "尽": "jìn", "绩": "jì", "卷": "juàn", "率": "shuài", "咳": "ké", "茄": "qié", "脏": "zāng"}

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
        self.assertEqual(breakdown.context_reading("只", "一", "会"), ["zhī"])       # 一只会飞的鸟: after a number always
        self.assertEqual(breakdown.context_reading("只", "这", "苹果"), ["zhī"])     # 这只苹果
        self.assertEqual(breakdown.context_reading("只", "那", "会"), ["zhǐ"])       # 那只会在电影里发生
        self.assertEqual(breakdown.context_reading("只", "我", "去"), ["zhǐ"])       # 我只去过一次
        self.assertEqual(breakdown.context_reading("只", "", "剩下"), ["zhǐ"])       # 只剩下两天了

    def test_dao(self):
        self.assertEqual(breakdown.context_reading("倒", "树", "在"), ["dǎo"])       # 树倒在了地上
        self.assertEqual(breakdown.context_reading("倒", "杯子", "满"), ["dào"])     # 杯子倒满了牛奶
        self.assertEqual(breakdown.context_reading("倒", "", "了"), ["dào"])         # 倒了一杯水
        self.assertEqual(breakdown.context_reading("倒", "没", "过来", "我时差还没倒过来呢。"), ["dǎo"])   # 倒时差

    def test_gan_dry(self):   # 干 alone is gàn «to do» (干什么) everywhere in the pool except this shirt
        self.assertEqual(breakdown.context_reading("干", "没", "", "我的衬衫还没干。"), ["gān"])
        self.assertIsNone(breakdown.context_reading("干", "没事", "", "我天天上班没事干。"))

    def test_other_words_use_the_dictionary(self):
        self.assertIsNone(breakdown.context_reading("好", "很", ""))

    def test_gloss_follows_the_reading(self):   # 一只猫 showed «только», the meaning of the character
        self.assertIn("measure word", breakdown.READING_GLOSS["只", "zhī"][0])
        self.assertTrue(all(len(v) == 2 and all(v) for v in breakdown.READING_GLOSS.values()))


class ReviewedPhrases(unittest.TestCase):
    """Every standalone 只/倒 in the pool, read by hand. A new phrase with them fails here until it is read too."""
    REVIEWED = {
        "我只去过一次。": "zhǐ", "对不起，我们只收现金。": "zhǐ", "一本小书卖五只角子。": "zhī",
        "我有一只黑狗和一只白狗。": "zhī zhī", "床下有一只猫。": "zhī", "树倒在了地上。": "dǎo", "我养过一只猫。": "zhī",
        "这里只卖女鞋。": "zhǐ", "他有一只狗。": "zhī", "你有三只猫。": "zhī", "他有两只猫。": "zhī",
        "那只会在电影里发生。": "zhǐ", "我只会等三分钟。": "zhǐ", "我把这个杯子倒满了牛奶": "dào", "这只苹果非常红。": "zhī",
        "我看见一只猫追着一只狗跑。": "zhī zhī", "我只想要一个明确的答案。": "zhǐ", "我累得只想躺在床上。": "zhǐ",
        "大熊猫只住在中国里。": "zhǐ", "书桌下有一只猫。": "zhī", "我们有两只耳朵。": "zhī", "只剩下两天了。": "zhǐ",
        "那只狗像子弹飞走了。": "zhī", "黑猫在吃一只白老鼠。": "zhī", "写字台下是一只苹果。": "zhī", "我只睡了三个小时觉。": "zhǐ",
        "我时差还没倒过来呢。": "dǎo", "我只会说一点法语。": "zhǐ", "我现在只想睡点觉。": "zhǐ", "我们只做维族式的饭菜。": "zhǐ",
        "那只鸟是什么？": "zhī", "我只知道我什么都不知道。": "zhǐ",
        "那只猫相当地胖。": "zhī", "我昨天买了这只猪。": "zhī",
    }
    CANTONESE = {"呢只字点解？", "只只手机贵到着火！"}   # not Mandarin: a separate fix (Wiktionary phrases)

    def test_readings(self):
        pool = json.loads((ROOT / "site/pool.json").read_text(encoding="utf-8"))
        got = {p["zh"]: " ".join(w["pinyin"][0] for w in p["words"] if w["word"] in ("只", "倒") and "pinyin" in w) for p in pool}
        got = {k: v for k, v in got.items() if v and k not in self.CANTONESE}
        self.assertEqual(got, self.REVIEWED)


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

    def test_measure_word_zhi_has_its_own_meaning(self):
        ws = [w for p in self.pool for w in p["words"] if w["word"] == "只" and w.get("pinyin") == ["zhī"]]
        self.assertTrue(ws)
        self.assertTrue(all(w.get("gloss_ru", "").startswith("счётное слово") for w in ws))

    def test_read_and_rejected_phrases_stay_out(self):
        import build_tatoeba_pool
        self.assertIn("509684", build_tatoeba_pool.SKIP_IDS)
        rejected = {"他为什么看上去很黑？", "什么是非死不可？", "要么你去，要么我去。", "妈的！真不错！"}
        self.assertFalse(rejected & {p["zh"] for p in self.pool})

    def test_rude_phrases_stay_out(self):   # Wiktionary and Common Voice; in both pool files
        import clean_pool
        self.assertIn("信不信我干你？", clean_pool.REJECT)
        for f in ("data/pool.json", "site/pool.json"):
            zh = {p["zh"] for p in json.loads((ROOT / f).read_text(encoding="utf-8"))}
            self.assertFalse(set(clean_pool.REJECT) & zh, f)
        for zh in clean_pool.REJECT:   # a re-fetch followed by clean_pool.py drops them again
            self.assertFalse(clean_pool.is_phrase({"zh": zh, "en": "It is a phrase.", "source": "wiktionary"}), zh)

    def test_pinned_phrases_cover_their_characters(self):   # HSK 1–3 characters that had no phrase
        import build_tatoeba_pool
        src = {p.get("source"): p["zh"] for p in json.loads((ROOT / "data/pool.json").read_text(encoding="utf-8"))}
        built = {p["zh"] for p in self.pool}
        for cid, chars in build_tatoeba_pool.PINNED.items():
            zh = src.get(f"tatoeba #{cid}")
            self.assertTrue(zh and all(c in zh for c in chars) and zh in built, (cid, chars))

    def test_pinned_phrases_have_russian(self):   # 49 had none in Tatoeba: a Russian visitor would see the English line
        import build_tatoeba_pool
        zh = {p["zh"] for p in json.loads((ROOT / "data/pool.json").read_text(encoding="utf-8"))
              if (p.get("source") or "").removeprefix("tatoeba #") in build_tatoeba_pool.PINNED}
        self.assertEqual(len(zh), len(build_tatoeba_pool.PINNED))
        self.assertEqual([p["zh"] for p in self.pool if p["zh"] in zh and not p.get("ru")], [])
        self.assertLessEqual(set(build_tatoeba_pool.PINNED_RU), set(build_tatoeba_pool.PINNED))

    def test_pinned_phrases_read_in_context(self):   # read by hand; the dictionary's first reading was wrong for 脏 and 干
        want = {"她想洗脏衣服。": ("脏", "zāng"), "我的衬衫还没干。": ("干", "gān"),
                "警察调查事故的原因。": ("调查", "diào chá"), "空调坏了。": ("空调", "kōng tiáo")}
        got = {p["zh"]: p["words"] for p in self.pool if p["zh"] in want}
        for zh, (w, py) in want.items():
            self.assertIn(py, [" ".join(x["pinyin"]) for x in got[zh] if x["word"] == w], zh)

    def test_no_duplicates(self):
        zh = [p["zh"] for p in self.pool]
        self.assertEqual(len(zh), len(set(zh)))


if __name__ == "__main__":
    unittest.main()
