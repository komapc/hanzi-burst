"""site/hsk-quiz.html and its data (build_shards.quiz_rows): the labels written into the HTML are the Russian strings
its script sets; the rows keep a short first meaning and skip dictionary notes. No data/raw needed."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import build_shards  # noqa: E402

PAGE = (ROOT / "site" / "hsk-quiz.html").read_text(encoding="utf-8")
BODY = PAGE[PAGE.index("<main>"):PAGE.index("</main>")]
RU = re.search(r"\bru: \{(.*?)\n  en: \{", PAGE, re.S).group(1)


def ru(key):
    return re.search(rf"\b{key}: '([^']*)'", RU).group(1)


class StaticLabels(unittest.TestCase):
    def test_labels_with_an_id(self):
        for el, key in [("h1", "title"), ("intro", "intro"), ("hint", "hint")]:
            with self.subTest(el):
                self.assertEqual(re.search(rf'id="{el}">([^<]*)<', BODY).group(1), ru(key))

    def test_set_buttons(self):
        for key in ("all", "known"):
            with self.subTest(key):
                self.assertEqual(re.search(rf'<button data-v="{key}">([^<]*)<', BODY).group(1), ru(key))

    def test_one_button_per_level(self):                     # the levels of site/data/hsk.json: 1–6 and 7 (= 7–9)
        self.assertEqual(re.findall(r'<button data-v="(\d)">', BODY), [str(n) for n in range(1, 8)])


class QuizRows(unittest.TestCase):
    def test_gloss_is_the_first_meaning_with_at_most_three_synonyms(self):
        self.assertEqual(build_shards.gloss("big, great, vast, high, deep"), "big, great, vast")
        self.assertEqual(build_shards.gloss("no, not, un-; negative prefix"), "no, not, un-")
        self.assertEqual(build_shards.gloss(None), "")

    def test_rows(self):
        chars = {
            "地": {"pinyin": ["dì", "de"], "definition": "earth, ground, soil; land", "definition_ru": "земля, почва"},
            "王": {"pinyin": ["wáng"], "definition": "surname Wang"},          # a note, not a meaning: skipped
            "丶": {"pinyin": ["zhǔ"]},                                         # no meaning at all: skipped
            "马": {"pinyin": ["mǎ"], "definition": "horse"},                   # no Russian: the English one
        }
        rows = build_shards.quiz_rows("马地王丶猫", chars)
        self.assertEqual([r[0] for r in rows], ["马", "地"])                   # order kept, unknown 猫 skipped
        self.assertEqual(rows[1][:2], ["地", "dì, de"])
        self.assertTrue(rows[1][2])                                           # Palladius
        self.assertEqual(rows[1][3:], ["earth, ground, soil", "земля, почва"])
        self.assertEqual(rows[0][3:], ["horse", "horse"])


if __name__ == "__main__":
    unittest.main()
