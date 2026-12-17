"""site/radicals-game.html: the labels written into the HTML are the Russian strings its script sets."""
import re
import unittest
from pathlib import Path

PAGE = (Path(__file__).resolve().parents[2] / "site" / "radicals-game.html").read_text(encoding="utf-8")
BODY = PAGE[PAGE.index("<main>"):PAGE.index("</main>")]
RU = re.search(r"\bru: \{(.*?)\n  en: \{", PAGE, re.S).group(1)


def ru(key):
    return re.search(rf"\b{key}: '([^']*)'", RU).group(1)


class StaticLabels(unittest.TestCase):
    def test_labels_with_an_id(self):
        for el, key in [("h1", "title"), ("intro", "intro"), ("hint", "hint"), ("reset", "reset")]:
            with self.subTest(el):
                self.assertEqual(re.search(rf'id="{el}">([^<]*)<', BODY).group(1), ru(key))

    def test_mode_and_set_buttons(self):
        for key in ("meaning", "find", "top", "all"):
            with self.subTest(key):
                self.assertEqual(re.search(rf'<button data-v="{key}">([^<]*)<', BODY).group(1), ru(key))


if __name__ == "__main__":
    unittest.main()
