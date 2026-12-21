"""Browser tests of the built site (site/ with site/data from the build): Playwright + Chromium.

  python3 -m unittest discover -s tests/e2e -v        # needs: pip install playwright && playwright install chromium

CI runs them in deploy.yml after the build, before anything is deployed. Locally site/data must exist (see README
«Запуск»). The tests drive the page through the UI and URL parameters only: the inline script is minified in CI.
"""
import functools
import http.server
import json
import os
import re
import threading
import unittest
from pathlib import Path
from urllib.parse import quote

from playwright.sync_api import sync_playwright

SITE = Path(__file__).resolve().parents[2] / "site"


class Handler(http.server.SimpleHTTPRequestHandler):
    def send_head(self):                       # /extension -> extension.html, as on Cloudflare
        p = self.path.split("?")[0].split("#")[0]
        f = SITE / p.lstrip("/")
        if not f.exists() and (SITE / (p.lstrip("/") + ".html")).exists():
            self.path = p + ".html"
        return super().send_head()

    def log_message(self, *a):
        pass


class Server(http.server.ThreadingHTTPServer):
    def handle_error(self, request, client_address):               # the browser closing a context mid-download
        import sys
        if not isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            super().handle_error(request, client_address)


class Site(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = Server(("127.0.0.1", 0), functools.partial(Handler, directory=str(SITE)))
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        self.ctx = self.browser.new_context(viewport={"width": 1200, "height": 900}, locale="en-US")
        self.ctx.grant_permissions(["clipboard-read", "clipboard-write"])
        self.ctx.route("**/api/**", lambda r: r.fulfill(status=404, body="{}"))          # no backend here
        self.ctx.route("**googletagmanager**", lambda r: r.abort())
        self.errors = []
        self.page = self.ctx.new_page()
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))

    def tearDown(self):
        self.ctx.close()
        self.assertEqual(self.errors, [], "JS errors on the page")

    def open(self, query="", script="s", known=None, tour=False, phrase=0):
        """Load the home page with a clean profile: tour done (unless tour=True), consent declined, the chosen 简/繁.
        phrase: the saved phrase index (0 = 我想学汉字), so tests don't depend on the random first phrase of a new visitor;
        None = a first visit. With tour=True nothing is saved (a saved phrase means "not a first visit"): pass ?p= instead."""
        init = ("" if tour else "localStorage.setItem('hanzi-tour','done');") + \
            f"localStorage.setItem('lipu-consent','no');localStorage.setItem('hanzi-script','{script}');"
        if phrase is not None and not tour:
            init += f"localStorage.setItem('hanzi-phrase','{int(phrase)}');"
        if known is not None:
            init += f"localStorage.setItem('hanzi-known', JSON.stringify({list(known)!r}));"
        self.page.add_init_script(init)
        self.page.goto(self.base + query)
        self.page.wait_for_selector("html.ready", timeout=20000)
        self.page.wait_for_timeout(300)

    def tree(self):
        self.page.wait_for_selector("#tree .node", timeout=10000)
        return self.page.eval_on_selector_all("#tree .node", "ns => ns.map(n => n.dataset.ch)")

    def heading(self):
        return self.page.eval_on_selector("#info h2 [data-c]", "e => e.dataset.c")

    # ---- phrase and tree ----
    def test_without_javascript_the_footer_and_about_are_shown(self):
        # html:not(.ready) hides them until the data loads; without JS .ready never comes, <noscript> shows them
        ctx = self.browser.new_context(java_script_enabled=False)
        try:
            page = ctx.new_page()
            page.goto(self.base)
            self.assertTrue(page.locator(".foot").is_visible())
            self.assertTrue(page.locator("#introD > summary").is_visible())
        finally:
            ctx.close()

    def test_footer_shows_even_if_the_data_fails_to_load(self):
        self.page.route("**/phrase.json", lambda r: r.abort())
        self.page.goto(self.base)
        self.page.wait_for_selector("html.ready", state="attached")
        self.assertTrue(self.page.locator(".foot").is_visible())
        self.errors.clear()   # the failed fetch itself is reported as an uncaught rejection

    def test_home_renders_a_phrase(self):
        self.open("?lang=en")
        self.assertGreater(self.page.locator("#phrase .ch").count(), 0)
        self.assertTrue(self.page.inner_text("#trans").strip())

    def phrase_text(self):
        return self.page.eval_on_selector_all("#phrase .ch", "bs => bs.map(b => b.dataset.ch).join('')")

    def test_first_visit_phrase_is_kept_after_a_reload(self):       # random for a new visitor, then remembered
        self.open("?lang=en", phrase=None)
        first = self.phrase_text()
        self.assertTrue(first)
        self.assertIsNotNone(self.page.evaluate("localStorage.getItem('hanzi-phrase')"))
        self.page.reload(); self.page.wait_for_selector("html.ready", timeout=20000)
        self.assertEqual(self.phrase_text(), first)

    def test_first_visit_phrase_varies(self):
        seen = set()
        for _ in range(6):                                          # 51 phrases: six clean profiles all on one is ~1e-8
            ctx = self.browser.new_context(locale="en-US")
            page = ctx.new_page()
            page.add_init_script("localStorage.setItem('hanzi-tour','done');localStorage.setItem('lipu-consent','no')")
            page.goto(self.base + "?lang=en")
            page.wait_for_selector("html.ready", timeout=20000)
            seen.add(page.eval_on_selector_all("#phrase .ch", "bs => bs.map(b => b.dataset.ch).join('')"))
            ctx.close()
        self.assertGreater(len(seen), 1)

    def test_saved_phrase_zero_is_not_replaced(self):               # a saved "0" is a choice, not "nothing saved"
        self.page.add_init_script("localStorage.setItem('hanzi-phrase','0')")
        self.open("?lang=en", phrase=None)
        self.assertTrue(self.phrase_text().startswith("我想学汉字"))

    def test_clicking_a_phrase_character_opens_its_tree(self):
        self.open("?lang=en")
        ch = self.page.locator("#phrase .ch").first
        c = ch.get_attribute("data-ch")
        ch.click()
        self.page.wait_for_selector("#card.open")
        self.assertEqual(self.tree()[0], c)

    def test_open_param_and_explode_all(self):
        self.open("?open=" + quote("想") + "&lang=en")
        self.assertEqual(self.tree()[:3], ["想", "相", "心"])
        self.page.click("#explodeAll")
        self.page.wait_for_timeout(500)
        self.assertTrue({"木", "目"} <= set(self.tree()))

    def test_open_param_hides_an_unrelated_phrase(self):           # «Мои иероглифы» → 呆: an unrelated sentence was on top
        self.open("?open=" + quote("呆"))
        self.assertEqual(self.tree()[0], "呆")
        for q in ("#phrase", "#trans", "#gloss", "#picker", "#view"):
            self.assertFalse(self.page.locator(q).is_visible(), q)
        self.page.click('.lang button[data-lang="en"]')            # still only the character after a language switch
        self.assertFalse(self.page.locator("#phrase").is_visible())
        self.page.click("#cardClose")                              # closing the card is not a dead end
        self.assertTrue(self.page.locator("#phrase .ch").first.is_visible())
        self.assertTrue(self.page.locator("#picker").is_visible())

    def test_open_param_keeps_a_phrase_with_that_character(self):
        self.open("?open=" + quote("想"))                          # the first phrase is 我想学汉字
        self.assertTrue(self.page.locator("#phrase .ch.sel").is_visible())

    def test_open_param_with_an_unknown_character_shows_the_phrase(self):
        self.open("?open=" + quote("㐀㐀"))
        self.assertTrue(self.page.locator("#phrase .ch").first.is_visible())

    def test_my_characters_tile_opens_the_character(self):
        self.open(known=["口", "木"])
        self.page.goto(self.base + "learned")
        self.page.click("a.c[href*='" + quote("呆") + "']")
        self.page.wait_for_selector("html.ready")
        self.assertEqual(self.tree()[0], "呆")
        self.assertFalse(self.page.locator("#phrase").is_visible())

    def test_tile_dot_does_not_cover_the_label(self):               # 卑 «скромный»: the blue dot hid the first letter
        self.open("?open=" + quote("啤") + "&explode=1", known=["口", "白", "十"])
        hit = self.page.evaluate("""() => [...document.querySelectorAll('#tree .glyph.allp')].map(g => {
            const a = getComputedStyle(g, '::after'), r = g.getBoundingClientRect(), b = parseFloat(getComputedStyle(g).borderLeftWidth);
            const t = document.createRange(); t.selectNodeContents(g.querySelector('.m'));
            return [g.closest('.node').dataset.ch, r.left + b + parseFloat(a.left) + parseFloat(a.width) > t.getBoundingClientRect().left];
        })""")
        self.assertEqual(hit, [["啤", False], ["卑", False]])

    # ---- the way back to the page a link came from ----
    def test_back_link_returns_to_the_open_hsk_level(self):        # «Мои иероглифы» → HSK 1 → a character → back to the same list
        self.open(known=["口"])
        self.page.goto(self.base + "learned")
        self.page.click('.lv[data-lv="3"]')
        tile = "#todo a.c >> nth=150"
        # the list is drawn twice: at once, then with the readings when they have loaded
        self.page.wait_for_function("(p => p.length > 150 && p.every(x => x.textContent))([...document.querySelectorAll('#todo .p')])")
        self.page.locator(tile).scroll_into_view_if_needed()
        y = self.page.evaluate("scrollY")
        self.assertGreater(y, 300)
        self.page.click(tile)
        self.page.wait_for_selector("html.ready")
        self.assertEqual(self.page.inner_text("#back"), "← My characters")   # this browser is en-US
        self.page.click("#back")
        self.page.wait_for_selector(tile)
        self.assertIn("/learned?hsk=3", self.page.url)
        self.page.wait_for_function(f"Math.abs(scrollY - {y}) < 60")

    def test_back_link_names_the_character_page(self):
        self.page.add_init_script("localStorage.setItem('lipu-consent','no');localStorage.setItem('hanzi-tour','done')")
        self.page.goto(self.base + "en/c/60f3")
        self.page.click("a.cta")
        self.page.wait_for_selector("html.ready")
        self.assertEqual(self.page.inner_text("#back"), "← 想")
        self.page.click("#back")
        self.page.wait_for_url("**/en/c/60f3")

    def test_no_back_link_without_a_page_to_return_to(self):
        self.open("?open=" + quote("想"))                          # typed address, bookmark, search engine
        self.assertFalse(self.page.locator("#back").is_visible())
        self.page.goto(self.base + "learned")
        self.page.click(".tn a >> nth=1")                          # the menu: just the home page
        self.page.wait_for_selector("html.ready")
        self.assertFalse(self.page.locator("#back").is_visible())

    # ---- tile buttons (#90): glyph = explanation, + / − = parts, ★ = known ----
    def test_glyph_click_opens_once_and_never_closes(self):
        self.open("?open=" + quote("想") + "&lang=en")
        g = self.page.locator('#tree .node[data-ch="相"] > .gw > .glyph')
        g.click()
        self.page.wait_for_timeout(400)
        self.assertEqual(self.heading(), "相")
        n = len(self.tree())
        self.assertGreater(n, 3)
        g.click()                                   # second click: explanation only, the parts stay
        self.page.wait_for_timeout(400)
        self.assertEqual(len(self.tree()), n)

    def test_plus_minus_toggles_parts(self):
        self.open("?open=" + quote("想") + "&lang=en")
        x = self.page.locator('#tree .node[data-ch="相"] > .gw > .xbtn')
        self.assertEqual(x.inner_text(), "+")
        x.click()
        self.page.wait_for_timeout(400)
        self.assertEqual(x.inner_text(), "−")
        self.assertIn("木", self.tree())
        x.click()
        self.page.wait_for_timeout(400)
        self.assertNotIn("木", self.tree())
        self.assertEqual(self.page.locator('#tree .node[data-ch="心"] > .gw > .xbtn').count(), 0)   # leaf: no button

    def test_star_marks_known(self):
        self.open("?open=" + quote("想") + "&lang=en", known=[])
        self.page.click('#tree .node[data-ch="心"] > .gw > .kbtn')
        self.page.wait_for_timeout(300)
        self.assertIn("心", self.page.evaluate("JSON.parse(localStorage.getItem('hanzi-known'))"))
        self.assertIn("on", self.page.get_attribute('#tree .node[data-ch="心"] > .gw > .kbtn', "class"))

    # ---- card ----
    def test_characters_in_the_description_are_links(self):        # #88: "compare 左"
        self.open("?open=" + quote("又") + "&lang=en")
        link = self.page.locator('#info a.xr[data-ch="左"]')
        self.assertEqual(link.count(), 1)
        link.click()
        self.page.wait_for_timeout(600)
        self.assertEqual(self.tree()[0], "左")

    def test_copy_button_copies_the_character(self):              # #91
        self.open("?open=" + quote("你") + "&lang=en")
        self.page.click('#tree .node[data-ch="尔"] > .gw > .glyph')
        self.page.click("#cpChBtn")
        self.page.wait_for_timeout(300)
        self.assertEqual(self.page.evaluate("navigator.clipboard.readText()"), "尔")

    # ---- 简 / 繁 (#80, #91, #93) ----
    def test_traditional_phrase_is_converted(self):
        self.open("?open=" + quote("学") + "&lang=en", script="t")
        self.assertEqual(self.tree()[0], "學")                    # the traditional form is broken down
        self.assertIn("學", self.page.inner_text("#gloss"))

    def test_switching_script_rebuilds_the_tree(self):
        self.open("?open=" + quote("学") + "&lang=en")
        self.assertEqual(self.tree()[0], "学")
        self.page.click("#set > summary")
        self.page.click('.scr label:has(input[value="t"])')
        self.page.wait_for_function("document.querySelector('#tree > .node').dataset.ch === '學'", timeout=10000)
        self.page.click('.scr label:has(input[value="s"])')
        self.page.wait_for_function("document.querySelector('#tree > .node').dataset.ch === '学'", timeout=10000)

    def test_traditional_search_from_url(self):                     # ?q= from other pages: used to race the s2t map
        self.open("?q=" + quote("学") + "&lang=en", script="t")
        self.assertEqual(self.tree()[0], "學")

    def test_copy_in_traditional_copies_what_is_shown(self):
        self.open("?lang=en", script="t")
        self.page.click("#copy > summary")
        self.page.click("#cpGo")
        self.page.wait_for_timeout(300)
        self.assertTrue(self.page.evaluate("navigator.clipboard.readText()").startswith("我想學漢字"))

    def test_traditional_mode_does_not_convert_the_parts(self):
        """你 = 亻 + 尔 in both modes: 尔 must not be drawn as 爾 (its traditional form) in the tree or the card."""
        paths = {}
        for script in ("s", "t"):
            self.open("?open=" + quote("你") + "&lang=en", script=script)
            self.assertEqual(self.tree()[:3], ["你", "亻", "尔"])
            paths[script] = self.page.inner_html('#tree .node[data-ch="尔"] > .gw > .glyph svg')
            self.page.click('#tree .node[data-ch="尔"] > .gw > .glyph')
            self.page.wait_for_timeout(300)
            self.assertEqual(self.page.inner_html("#info h2 svg"), paths[script])
            self.assertNotIn("爾", self.page.inner_text("#info"))
            self.page.click('#tree .node[data-ch="你"] > .gw > .glyph')
            self.page.wait_for_timeout(300)
            self.assertIn("尔", self.page.inner_text("#info"))     # "Pronoun 尔 for a person 亻"
        self.assertEqual(paths["s"], paths["t"])

    def test_traditional_loads_only_the_outlines_on_screen(self):   # fetched the 繁 outlines of all ~1500 characters: ~700 files
        shards = []
        self.page.on("request", lambda r: shards.append(r.url) if "/data/g/" in r.url else None)
        self.open("?lang=en", script="t")
        self.page.wait_for_timeout(1500)
        self.assertLess(len(shards), 40)
        self.page.click('#phrase .ch[data-ch="学"]')
        self.assertEqual(self.tree()[0], "學")
        # 学 of the phrase is drawn with the outline of 學, the root of its tree
        self.assertEqual(self.page.inner_html('#phrase .ch[data-ch="学"] svg'), self.page.inner_html("#tree > .node > .gw > .glyph svg"))

    def test_traditional_card_lists_where_else_the_character_is_used(self):   # usage.json has 马, the 繁 card looked up 馬
        chips = {}
        for script in ("s", "t"):
            self.open("?open=" + quote("马") + "&lang=en", script=script)
            self.assertEqual(self.tree()[0], "馬" if script == "t" else "马")
            self.page.wait_for_selector("#info .chip", state="attached", timeout=10000)
            chips[script] = self.page.eval_on_selector_all("#info .chip", "cs => cs.map(c => [c.dataset.ch, c.innerHTML])")
        self.assertEqual([c for c, _ in chips["s"]], [c for c, _ in chips["t"]])
        self.assertTrue(all(a != b for (_, a), (_, b) in zip(chips["s"], chips["t"])))   # 妈 → 媽: drawn traditional

    def test_traditional_known_button_saves_the_simplified_character(self):   # saved 學: the phrase, /learned and HSK never saw it
        self.open("?lang=en", script="t", known=[])
        self.page.click('#phrase .ch[data-ch="学"]')
        self.assertEqual(self.tree()[0], "學")
        self.page.click("#knownBtn")
        self.page.wait_for_timeout(300)
        self.assertEqual(self.page.evaluate("JSON.parse(localStorage.getItem('hanzi-known'))"), ["学"])
        self.assertIn("known", self.page.get_attribute('#phrase .ch[data-ch="学"]', "class"))
        self.assertIn("on", self.page.get_attribute("#tree > .node > .gw > .kbtn", "class"))
        self.assertIn("on", self.page.get_attribute("#knownBtn", "class"))

    def test_traditional_parts_are_known_by_their_simplified_form(self):   # 馬 in 媽: the same bug one level down
        self.open("?open=" + quote("妈") + "&lang=en", script="t", known=[])
        self.assertEqual(self.tree(), ["媽", "女", "馬"])
        self.page.click('#tree .node[data-ch="馬"] > .gw > .kbtn')
        self.page.wait_for_timeout(300)
        self.assertEqual(self.page.evaluate("JSON.parse(localStorage.getItem('hanzi-known'))"), ["马"])
        self.page.close()
        self.page = self.ctx.new_page()
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.open("?open=" + quote("妈") + "&lang=en", script="t", known=["马"])
        self.assertEqual(self.tree(), ["媽", "女", "馬"])
        self.assertIn("known", self.page.get_attribute('#tree .node[data-ch="馬"] > .gw > .glyph', "class"))
        self.assertIn("somep", self.page.get_attribute("#tree > .node > .gw > .glyph", "class"))
        self.page.click('#tree .node[data-ch="馬"] > .gw > .glyph')
        self.page.wait_for_selector("#info .chip", state="attached", timeout=10000)   # «Где ещё» of 马

    def test_traditional_mode_keeps_characters_that_are_also_simplified(self):   # 著 of 著名 is not saved as 着
        self.open("?open=" + quote("著") + "&lang=en", script="t", known=[])
        self.assertEqual(self.tree()[0], "著")
        self.page.click("#knownBtn")
        self.page.wait_for_timeout(300)
        self.assertEqual(self.page.evaluate("JSON.parse(localStorage.getItem('hanzi-known'))"), ["著"])

    def test_traditional_entries_saved_before_the_fix_become_simplified(self):   # «Знаю» in 繁 used to save 學 and 馬
        self.open("?lang=en", known=["學", "馬", "著", "我"])
        self.page.wait_for_function("localStorage.getItem('hanzi-known-t2s') === '1'", timeout=10000)
        self.assertEqual(sorted(self.page.evaluate("JSON.parse(localStorage.getItem('hanzi-known'))")), sorted(["学", "马", "著", "我"]))
        self.assertIn("known", self.page.get_attribute('#phrase .ch[data-ch="学"]', "class"))

    def test_known_list_is_migrated_only_once(self):   # one fetch of t2s.json per browser, not on every visit
        self.open("?lang=en")                                          # known=None: the reload keeps what is set below
        self.page.wait_for_function("localStorage.getItem('hanzi-known-t2s') === '1'", timeout=10000)
        fetched = []
        self.page.on("request", lambda r: fetched.append(r.url) if "t2s.json" in r.url else None)
        self.page.evaluate("localStorage.setItem('hanzi-known', JSON.stringify(['學']))")
        self.page.reload()
        self.page.wait_for_selector("html.ready", timeout=20000)
        self.page.wait_for_timeout(500)
        self.assertEqual(fetched, [])
        self.assertEqual(self.page.evaluate("JSON.parse(localStorage.getItem('hanzi-known'))"), ["學"])

    # ---- links from other pages and the extension ----
    def test_own_phrase_from_url(self):                            # extension link ?t=
        self.open("?t=" + quote("最近的地铁站在哪里？") + "&mode=zh&lang=en")
        chars = self.page.eval_on_selector_all("#phrase .ch", "bs => bs.map(b => b.dataset.ch).join('')")
        self.assertEqual(chars, "最近的地铁站在哪里")

    def test_own_phrase_without_characters_says_so(self):
        self.open("?t=hello&lang=en")
        self.page.wait_for_timeout(500)
        self.assertTrue(self.page.is_visible("#ownMsg"))
        self.assertIn("No characters", self.page.inner_text("#ownMsg"))

    def test_long_own_phrase_says_it_was_cut(self):
        self.open("?t=" + quote("我想学汉字。" * 20) + "&mode=zh&lang=en")
        self.assertLessEqual(self.page.locator("#phrase .ch").count(), 100)
        self.assertIn("first 100", self.page.inner_text("#trans"))

    def test_new_phrase_after_an_own_phrase_is_a_new_one(self):   # showed the own phrase again: it is always last in the list
        own = "我喜欢喝绿茶"
        self.open("?t=" + quote(own) + "&mode=zh&lang=en")
        js = "[...document.querySelectorAll('#phrase .ch')].map(b => b.dataset.ch).join('')"
        self.assertEqual(self.page.evaluate(js), own)
        self.page.click('#picker button:has-text("New phrase")')
        self.page.wait_for_function(f"{js} && {js} !== '{own}'", timeout=10000)

    def test_lang_switch_updates_the_url(self):                     # else a reload with ?lang=en brings English back
        self.open("?lang=en")
        self.page.click('.lang button[data-lang="ru"]')
        self.assertIn("lang=ru", self.page.url)

    # ---- / is Russian for everyone without a saved choice (crawlers render with en-US); others get a hint to /en/ ----
    def test_root_is_russian_for_an_english_browser_with_a_hint(self):   # this context is en-US, like Googlebot
        self.open("?open=" + quote("想"))
        self.assertEqual(self.page.evaluate("document.documentElement.lang"), "ru")
        self.assertIn("Разбор", self.page.title())
        self.assertTrue(self.page.is_visible("#enhint"))
        self.assertEqual(self.page.evaluate("new URL(document.querySelector('#enhintGo').href).pathname + decodeURIComponent(new URL(document.querySelector('#enhintGo').href).search)"), "/en/?open=想")

    def test_closing_the_hint_is_remembered_but_saves_no_language(self):   # hanzi-lang is read by /learned, the game, /extension
        self.open()
        self.page.click("#enhintX")
        self.assertFalse(self.page.is_visible("#enhint"))
        self.page.reload(); self.page.wait_for_selector("html.ready", timeout=20000)
        self.assertFalse(self.page.is_visible("#enhint"))
        self.assertIsNone(self.page.evaluate("localStorage.getItem('hanzi-lang')"))

    def test_hint_link_opens_en_and_remembers_english(self):
        self.open()
        self.page.click("#enhintGo")
        self.page.wait_for_selector("html.ready", timeout=20000)
        self.assertEqual(self.page.evaluate("location.pathname"), "/en/")
        self.page.goto(self.base); self.page.wait_for_selector("html.ready", timeout=20000)
        self.assertEqual(self.page.evaluate("document.documentElement.lang"), "en")   # saved choice: English in place
        self.assertFalse(self.page.is_visible("#enhint"))

    def test_no_hint_for_russian_browsers_or_on_en(self):
        self.open("en/")
        self.assertFalse(self.page.is_visible("#enhint"))
        ctx = self.browser.new_context(locale="ru-RU")
        try:
            page = ctx.new_page()
            page.route("**googletagmanager**", lambda r: r.abort())
            page.goto(self.base); page.wait_for_selector("html.ready", timeout=20000)
            self.assertFalse(page.is_visible("#enhint"))
            self.assertEqual(page.evaluate("document.documentElement.lang"), "ru")
        finally:
            ctx.close()

    # ---- /en/: the English copy of the home page (build_static.en_home) ----
    def test_en_home_is_english_even_if_russian_was_chosen(self):    # the address sets the language, not hanzi-lang
        bad = []
        ours = lambda u: u.startswith(self.base) and "/api/" not in u                    # not the beacon or GA4
        self.page.on("response", lambda r: r.status >= 400 and ours(r.url) and bad.append(f"{r.status} {r.url}"))
        self.page.on("requestfailed", lambda r: ours(r.url) and bad.append(r.url))
        self.page.add_init_script("localStorage.setItem('hanzi-lang','ru')")
        self.open("en/?open=" + quote("想"))
        self.assertEqual(self.page.evaluate("document.documentElement.lang"), "en")
        self.assertIn("radicals", self.page.inner_text("#h1"))
        self.assertIn("想", self.tree())
        self.assertEqual(bad, [], "requests that failed on /en/")

    def test_en_home_html_is_english_without_javascript(self):      # what crawlers and link previews read
        ctx = self.browser.new_context(java_script_enabled=False)
        try:
            page = ctx.new_page()
            page.goto(self.base + "en/")
            self.assertEqual(page.get_attribute("html", "lang"), "en")
            self.assertEqual(page.get_attribute('link[rel="canonical"]', "href"), "https://hanzi.lipu.dev/en/")
            self.assertEqual(page.get_attribute('meta[property="og:image"]', "content"), "https://hanzi.lipu.dev/og-en.png")
            self.assertEqual(page.get_attribute('meta[property="og:locale"]', "content"), "en_US")
            self.assertTrue(page.get_attribute('meta[property="og:image:alt"]', "content").startswith("Hanzi Burst — learn"))
            self.assertIn("Where to start", page.text_content("#intro"))
            self.assertEqual(page.get_attribute("#snav a.on", "href"), "/en/")
        finally:
            ctx.close()

    def test_link_preview_tags_on_every_kind_of_page(self):            # the full og: block + twitter:card
        ctx = self.browser.new_context(java_script_enabled=False)
        try:
            page = ctx.new_page()
            for path, typ in [("", "website"), ("en/", "website"), ("c/60f3", "article"), ("en/c/60f3", "article"),
                              ("r/", "website"), ("en/r/5fc3", "article"), ("eo/r/poster", "website"), ("about", "website"),
                              ("extension", "website"), ("privacy", "website"), ("radicals-game", "website"), ("japanese/", "website")]:
                with self.subTest(path=path):
                    page.goto(self.base + path)
                    lang = page.get_attribute("html", "lang")
                    tags = page.eval_on_selector_all(
                        'meta[property^="og:"], meta[name^="twitter:"]',
                        "ms => ms.map(m => [m.getAttribute('property') || m.getAttribute('name'), m.content])")
                    got = {k: [v for kk, v in tags if kk == k] for k in ("og:type", "og:locale", "og:title", "og:description", "og:image",
                                                                         "og:image:alt", "og:site_name", "og:url", "twitter:card")}
                    for k in ("og:title", "og:description", "og:image", "og:site_name"):
                        self.assertEqual(len(got[k]), 1, k)
                        self.assertTrue(got[k][0], k)
                    self.assertEqual(got["og:url"], [page.get_attribute('link[rel="canonical"]', "href")])
                    self.assertEqual(got["og:type"], [typ])
                    self.assertEqual(got["og:locale"], [{"ru": "ru_RU", "en": "en_US", "eo": "eo_EO"}[lang]])
                    self.assertEqual(len(got["og:image:alt"]), 1)
                    self.assertTrue(got["og:image:alt"][0])
                    self.assertEqual(got["twitter:card"], ["summary_large_image"])
        finally:
            ctx.close()

    def test_search_on_english_pages_lands_on_en_home(self):        # the header search of /en/… pages submits to /en/?q=
        self.page.add_init_script("localStorage.setItem('hanzi-tour','done');localStorage.setItem('lipu-consent','no')")
        self.page.goto(self.base + "en/hsk/")
        self.page.fill(".tq input[name=q]", "学")
        self.page.press(".tq input[name=q]", "Enter")
        self.page.wait_for_selector("html.ready", timeout=20000)
        self.assertEqual(self.page.evaluate("location.pathname"), "/en/")
        self.assertEqual(self.tree()[0], "学")
        self.assertEqual(self.page.evaluate("document.documentElement.lang"), "en")

    def test_lang_switch_moves_between_root_and_en(self):          # no reload; ?open= and the open character stay
        self.open("en/?open=" + quote("想"))
        self.page.click('.lang button[data-lang="ru"]')
        self.assertEqual(self.page.evaluate("location.pathname"), "/")
        self.assertIn("open=", self.page.url)
        self.assertIn("С чего начать", self.page.text_content("#intro"))   # Russian intro, though the HTML of /en/ is English
        self.assertIn("Разбор", self.page.title())
        self.page.click('.lang button[data-lang="en"]')
        self.assertEqual(self.page.evaluate("location.pathname"), "/en/")
        self.assertIn("想", self.tree())

    def test_open_param_ignores_object_keys(self):                  # ?open=constructor used to throw
        self.open("?open=constructor&lang=en")
        self.assertFalse(self.page.is_visible("#card"))

    def test_japanese_mode_loads(self):
        self.open("?mode=ja&lang=en")
        self.assertGreater(self.page.locator("#phrase .ch").count(), 0)
        self.assertEqual(self.page.locator("#phrase .word.ja").count() > 0, True)
        self.assertIn("kanji", self.page.inner_text("#h1").lower())

    # ---- character pages /c/, /en/c/: the buttons of the app's card (site/static.js) ----
    def char_page(self, ch, pre="", known=None):
        if known is not None:                                        # once: an init script would undo the clicks on reload
            self.page.goto(self.base + "about")
            self.page.evaluate("k => localStorage.setItem('hanzi-known', JSON.stringify(k))", known)
        self.page.goto(f"{self.base}{pre}c/{ord(ch):x}")
        self.page.wait_for_load_state()                              # the buttons are in the HTML, static.js (defer) makes them work

    def stored(self):
        return self.page.evaluate("JSON.parse(localStorage.getItem('hanzi-known'))")

    def test_char_page_known_button_saves_and_unsaves(self):
        self.char_page("大", known=["木"])
        b = self.page.locator("[data-a=known]")
        self.assertEqual((b.inner_text(), b.get_attribute("aria-pressed")), ("Знаю", "false"))
        self.page.evaluate("window.saves = 0; addEventListener('hanzi-known-saved', () => window.saves++)")   # the extension listens
        b.click()
        self.assertEqual(b.get_attribute("aria-pressed"), "true")
        self.assertEqual(set(self.stored()), {"木", "大"})           # the rest of the list stays
        self.page.reload(); self.page.wait_for_selector("[data-a=known].on")
        self.page.evaluate("window.saves = 0; addEventListener('hanzi-known-saved', () => window.saves++)")
        b.click()
        self.assertEqual(self.stored(), ["木"])
        self.assertEqual(self.page.evaluate("window.saves"), 1)

    def test_char_page_known_button_keeps_marks_made_elsewhere(self):      # another tab or the extension wrote the list
        self.char_page("大", known=["木"])
        self.page.evaluate("localStorage.setItem('hanzi-known', JSON.stringify(['木', '人']))")
        self.page.click("[data-a=known]")
        self.assertEqual(set(self.stored()), {"木", "人", "大"})
        self.page.evaluate("localStorage.setItem('hanzi-known', JSON.stringify(['木'])); dispatchEvent(new Event('hanzi-known'))")
        self.assertEqual(self.page.get_attribute("[data-a=known]", "aria-pressed"), "false")

    def test_char_page_dots_follow_the_button(self):                # 想 = 相 + 心
        self.char_page("想", known=["相"])
        self.page.wait_for_selector("a[data-c='相'].known")
        self.page.evaluate("localStorage.setItem('hanzi-known', JSON.stringify(['相', '心'])); dispatchEvent(new Event('hanzi-known'))")
        self.page.wait_for_selector("a[data-c='心'].known")
        self.page.evaluate("localStorage.setItem('hanzi-known', '[]'); dispatchEvent(new Event('hanzi-known'))")
        self.page.wait_for_function("!document.querySelector('a.known, a.allp, a.somep')")

    def test_char_page_buttons_do_not_move_the_page(self):         # they are in the HTML: the late static.js must not push the text down
        self.page.set_viewport_size({"width": 320, "height": 800})
        self.page.route("**/static.js", lambda r: (self.page.wait_for_timeout(500), r.continue_()))
        self.page.goto(self.base + "c/5927", wait_until="commit")
        self.page.wait_for_selector(".cta")
        y = self.page.evaluate("document.querySelector('.cta').getBoundingClientRect().top")
        self.page.wait_for_selector(".mn", state="attached")       # static.js has run
        self.assertEqual(self.page.evaluate("document.querySelector('.cta').getBoundingClientRect().top"), y)

    def test_char_page_copy_and_links(self):
        self.char_page("大", "en/")
        self.assertEqual(self.page.inner_text("[data-a=known]"), "Know it")
        self.page.click("[data-a=copy]")
        self.page.wait_for_function("document.querySelector('[data-a=copy]').textContent === 'Copied'")
        self.assertEqual(self.page.evaluate("navigator.clipboard.readText()"), "大")
        self.assertTrue(self.page.get_attribute(".act a", "href").startswith("https://en.wiktionary.org/wiki/"))
        self.assertEqual(self.page.get_attribute("a.cta", "href"), "/en/?open=大")     # no parts: still a way into the app

    def test_char_page_mnemonic_only_on_click_and_as_text(self):
        calls = []
        def api(route):
            rq = route.request
            calls.append((rq.method, rq.url.split("/api/")[1].split("?")[0]))
            cached = [{"variant": 1, "text": "<b>one</b>"}]
            route.fulfill(json={"variants": cached if rq.method == "GET" else cached + [{"variant": 2, "text": "two"}, {"variant": 3, "text": "three"}]})
        self.page.route("**/api/**", api)
        self.char_page("大")
        self.assertEqual(calls, [])                                  # thousands of pages, crawlers: no Worker call on load
        self.page.click("[data-a=mnemo]")
        self.page.wait_for_selector(".mn .mv")
        self.assertEqual(self.page.inner_text(".mn .mv"), "<b>one</b>")                # LLM text is never markup
        self.assertEqual(calls, [("GET", "mnemonics")])              # the cached one does not spend the daily limit
        self.page.click("[data-a=mnemo]")
        self.page.wait_for_function("document.querySelectorAll('.mn .mv').length === 3")
        self.assertEqual(calls[1:], [("POST", "explain")])
        self.assertTrue(self.page.locator("[data-a=mnemo]").is_hidden())               # three is the maximum

    def test_char_page_mnemonic_limit_is_explained(self):
        self.page.route("**/api/mnemonics**", lambda r: r.fulfill(json={"variants": []}))
        self.page.route("**/api/explain", lambda r: r.fulfill(status=429, json={"error": "rate_limited", "variants": []}))
        self.char_page("大", "en/")
        self.page.click("[data-a=mnemo]")
        self.page.wait_for_function("document.querySelector('.mn').textContent === 'Daily limit reached'")
        self.assertTrue(self.page.locator("[data-a=mnemo]").is_enabled())

    # ---- radicals game ----
    def game(self, query):
        self.page.add_init_script("localStorage.setItem('lipu-consent','no');")
        self.page.goto(self.base + "radicals-game" + query)
        self.page.wait_for_selector("#card .opts button", timeout=10000)

    def test_game_ignores_object_keys_in_lang(self):
        self.game("?lang=constructor")
        self.assertTrue(self.page.inner_text("#h1").strip())

    def test_game_counter_names_what_it_counts(self):
        self.game("?lang=en")
        self.assertIn("radicals", self.page.inner_text("#prog"))
        self.page.click('#mode button[data-v="find"]')
        self.assertIn("characters", self.page.inner_text("#prog"))

    def test_game_answer_shows_one_reading(self):                  # was «木 mù (му̀) — дерево»
        for phon, cyr in (("p", False), ("r", True)):              # r = only Palladius is ticked in the settings
            self.page.add_init_script(f"localStorage.setItem('hanzi-phon', '{phon}');")
            self.game("?lang=ru")
            self.page.click("#card .opts button >> nth=0")
            text = self.page.inner_text("#fb").split("—")[0].split()[-1]
            self.assertEqual(bool(re.search("[а-я]", text)), cyr, text)
            self.assertNotIn("(", text)

    def test_game_reset_asks_first(self):
        self.game("?lang=en")
        self.page.click("#card .opts button >> nth=0")
        self.assertTrue(self.page.evaluate("Object.keys(JSON.parse(localStorage.getItem('hanzi-radicals-srs'))).length") > 0)
        self.page.click("#reset")
        self.assertTrue(self.page.evaluate("Object.keys(JSON.parse(localStorage.getItem('hanzi-radicals-srs'))).length") > 0)
        self.page.click("#reset")
        self.assertEqual(self.page.evaluate("localStorage.getItem('hanzi-radicals-srs')"), "{}")

    # ---- HSK quiz (/hsk-quiz) ----
    def quiz(self, query="", known=None):
        init = "localStorage.setItem('lipu-consent','no');"
        if known is not None:
            init += f"localStorage.setItem('hanzi-known', JSON.stringify({list(known)!r}));"
        self.page.add_init_script(init)
        self.page.goto(self.base + "hsk-quiz" + query)
        self.page.wait_for_selector("#card .opts button, #toAll", timeout=10000)

    def quiz_answer(self, right=True):
        """Click the right (or a wrong) option of the current question; returns the character asked."""
        ch = self.page.inner_text("#card .q")
        self.page.click(f'#card .opts button[data-c="{ch}"]' if right else f'#card .opts button:not([data-c="{ch}"]) >> nth=0')
        return ch

    def test_quiz_round_of_ten_then_results(self):
        self.quiz("?lv=1&lang=en")
        for _ in range(10):
            opts = self.page.locator("#card .opts button")
            self.assertEqual(opts.count(), 4)
            self.assertEqual(len(set(opts.all_inner_texts())), 4)          # no two options read the same
            opts.first.click()
            self.assertEqual(self.page.locator("#card .opts button.ok").count(), 1)
            self.page.click("#nx")
        self.assertRegex(self.page.inner_text("#card .score"), r"^\d+ of 10 correct$")
        self.page.click("#nx")                                             # another round
        self.page.wait_for_selector("#card .opts button")

    def test_quiz_digits_typed_in_the_search_box_stay_there(self):   # 1–4 answered the question instead
        self.quiz("?lv=1&lang=en")
        self.page.click('input[name="q"]')
        self.page.keyboard.type("12")
        self.assertEqual(self.page.input_value('input[name="q"]'), "12")
        self.assertEqual(self.page.locator("#card .opts button:disabled").count(), 0)
        self.page.evaluate("document.activeElement.blur()")
        self.page.keyboard.press("1")                                      # outside the box a digit still answers
        self.assertEqual(self.page.locator("#card .opts button:disabled").count(), 4)

    def test_quiz_lang_switch_updates_the_url(self):                      # ?lang=en won over the choice after a reload
        self.quiz("?lv=1&lang=en")
        self.page.click('#lang button[data-v="ru"]')
        self.assertIn("lang=ru", self.page.url)
        self.page.reload()
        self.page.wait_for_selector("#card .opts button")
        self.assertEqual(self.page.inner_text("#h1"), "Викторина HSK")

    def test_quiz_mistakes_are_listed_at_the_end(self):
        self.quiz("?lv=2&lang=en")
        wrong = self.quiz_answer(right=False)
        self.assertEqual(self.page.locator("#card .opts button.bad").count(), 1)
        self.page.click("#nx")
        for _ in range(9):
            self.quiz_answer()
            self.page.click("#nx")
        self.assertEqual(self.page.inner_text("#card .score"), "9 of 10 correct")
        self.assertEqual(self.page.locator("#card .miss li").count(), 1)
        self.assertEqual(self.page.inner_text("#card .miss .z"), wrong)

    def test_quiz_known_only_asks_the_known_characters(self):
        known = ["不", "子", "大", "人", "一"]                                # all HSK 1
        self.quiz("?lv=1&set=known&lang=en", known=known + ["呆"])   # 呆 is HSK 5: not counted
        self.assertIn("Only known · 5", self.page.inner_text("#set"))
        self.assertIn("of 5", self.page.inner_text("#prog"))
        asked = []
        for _ in range(5):
            asked.append(self.quiz_answer())
            self.page.click("#nx")
        self.assertEqual(sorted(asked), sorted(known))
        self.assertEqual(self.page.inner_text("#card .score"), "5 of 5 correct")

    def test_quiz_known_with_nothing_marked_offers_all(self):
        self.quiz("?lv=3&set=known&lang=en", known=[])
        self.assertIn("HSK 3", self.page.inner_text("#card"))
        self.page.click("#toAll")
        self.page.wait_for_selector("#card .opts button")
        self.assertEqual(self.page.evaluate("JSON.parse(localStorage.getItem('hanzi-quiz'))"), {"lv": "3", "set": "all"})
        self.page.reload(); self.page.wait_for_selector("#card .opts button")
        self.assertIn("on", self.page.get_attribute('#set button[data-v="all"]', "class"))   # the address follows the choice

    def test_quiz_ignores_object_keys(self):
        self.quiz("?lv=constructor&set=constructor&lang=constructor")
        self.assertEqual(self.page.inner_text("#h1"), "Викторина HSK")
        self.assertIn("on", self.page.get_attribute('#lv button[data-v="1"]', "class"))

    def test_quiz_rows_pair_the_reading_with_its_meaning(self):   # 只 zhī «только», 题 «лоб», 长 zhǎng «длинный»
        self.quiz("?lv=2")
        rows = self.page.evaluate("fetch('/data/hskq/2.json').then(r => r.json())")
        got = {r[0]: (r[1].split(", ")[0], r[4]) for r in rows}
        self.assertEqual(got["只"], ("zhǐ", "только, лишь, просто"))
        self.assertEqual(got["长"][0], "cháng")
        self.assertEqual(got["题"][1], "тема")
        self.assertEqual(got["运"][1], "двигать, перевозить")

    def test_hsk_page_links_to_its_quiz(self):
        self.page.goto(self.base + "hsk/4")
        self.page.click("a.cta[href^='/hsk-quiz']")
        self.page.wait_for_selector("#card .opts button")
        self.assertIn("on", self.page.get_attribute('#lv button[data-v="4"]', "class"))

    def test_link_to_a_character_outside_the_phrase_data_loads_it(self):   # review 3: xref without loadChars
        self.open("?open=" + quote("马") + "&lang=en")
        self.page.click('#info a.xr[data-ch="馬"]')
        self.page.wait_for_selector('#info h2 [data-c="馬"]')
        self.assertEqual(self.tree()[0], "馬")
        self.assertIn("horse", self.page.inner_text("#info"))        # its data, not "no description"

    def test_escape_returns_focus_to_the_phrase(self):
        self.open("?lang=en")
        ch = self.page.locator("#phrase .ch").first
        ch.focus()
        self.page.keyboard.press("Enter")
        self.page.wait_for_selector("#card.open")
        self.page.focus("#explodeAll")                              # focus inside the card, which then hides
        self.page.keyboard.press("Escape")
        self.assertFalse(self.page.is_visible("#card"))
        self.assertEqual(self.page.evaluate("document.activeElement.dataset.ch"), ch.get_attribute("data-ch"))

    # Phone: the card is a bottom sheet up to 72dvh tall; it used to cover the whole phrase (only the header stayed above it).
    PHRASE_ABOVE_SHEET = """() => { const top = innerHeight - parseFloat(getComputedStyle(document.querySelector('#card')).maxHeight);
        return [...document.querySelectorAll('#phrase .ch')].every(b => { const r = b.getBoundingClientRect(); return r.top >= 0 && r.bottom <= top; }); }"""

    def tap(self, i):                      # a click without Playwright's scroll-into-view, like a finger on what is on screen
        self.page.locator("#phrase .ch").nth(i).dispatch_event("click")

    def test_phone_sheet_leaves_the_phrase_above_it(self):
        self.page.set_viewport_size({"width": 375, "height": 667})
        self.open()                                                  # 我想学汉字: two rows, fits above the sheet
        self.tap(0)
        self.page.wait_for_selector("#card.open")
        self.page.wait_for_function(self.PHRASE_ABOVE_SHEET, timeout=3000)
        self.page.wait_for_timeout(700)                              # the smooth scroll may still be running
        y = self.page.evaluate("scrollY")
        self.tap(4)                                                  # another character of the phrase: the page stays put
        self.page.wait_for_function("document.querySelector('#phrase .ch.sel').dataset.ch === '字'")
        self.page.wait_for_timeout(500)
        self.assertEqual(self.page.evaluate("scrollY"), y)

    def test_phone_sheet_shows_the_tapped_row_of_a_long_phrase(self):
        phrases = json.loads((SITE / "phrase.json").read_text(encoding="utf-8"))["phrases"]
        longest = max(range(len(phrases)), key=lambda i: len(phrases[i]["zh"]))
        self.page.set_viewport_size({"width": 320, "height": 568})
        self.open(phrase=longest)
        self.assertGreater(self.page.evaluate("document.querySelector('#phrase').getBoundingClientRect().height"), 568 * .28)   # can't fit
        n = self.page.locator("#phrase .ch").count()
        for i in (0, n - 1):
            self.page.evaluate("scrollTo(0, 0)")
            self.tap(i)
            self.page.wait_for_function("""() => { const s = document.querySelector('#phrase .ch.sel').getBoundingClientRect();
                const top = innerHeight - parseFloat(getComputedStyle(document.querySelector('#card')).maxHeight);
                return s.top >= 0 && s.bottom <= top; }""", timeout=3000)
            self.page.click("#cardClose")

    def test_close_button_on_desktop(self):
        self.open("?open=" + quote("想") + "&lang=en")
        self.page.click("#cardClose")
        self.assertFalse(self.page.is_visible("#card"))

    def test_hsk_characters_and_their_parts_have_a_russian_meaning(self):   # add what is missing to data/translations/ru.json
        allc = {}
        for f in (SITE / "data/chars").glob("*.json"):
            allc.update(json.loads(f.read_text(encoding="utf-8")))
        todo = list("".join(json.loads((SITE / "data/hsk.json").read_text(encoding="utf-8")).values()))
        seen = set(todo)
        while todo:
            new = set((allc.get(todo.pop()) or {}).get("components") or []) - seen
            seen |= new
            todo += new
        self.assertEqual([c for c in sorted(seen) if c in allc and allc[c].get("definition") and not allc[c].get("definition_ru")], [])
        self.assertEqual([c for c in sorted(seen) if ((allc.get(c) or {}).get("etymology") or {}).get("hint") and not allc[c]["etymology"].get("hint_ru")], [])

    def test_every_hsk_1_to_3_character_has_a_phrase(self):   # 67 had none; 媒: Tatoeba has no usable sentence
        levels = json.loads((SITE / "data/hsk.json").read_text(encoding="utf-8"))
        text = "".join(p["zh"] for p in json.loads((SITE / "pool.json").read_text(encoding="utf-8")))
        text += "".join(p["zh"] for p in json.loads((SITE / "phrase.json").read_text(encoding="utf-8"))["phrases"])
        self.assertEqual([c for lv in "123" for c in levels[lv] if c not in text], ["媒"])

    # ---- first visit ----
    def test_tour_tip_sits_on_top_of_the_card(self):                # desktop grid used to drop it below #info
        self.open("?lang=en&p=0", tour=True)
        self.page.click("#phrase .ch.pulse")
        tip = self.page.wait_for_selector("#tourTip:not([hidden])").bounding_box()
        bar = self.page.locator("#card .toolbar").bounding_box()
        self.assertLessEqual(tip["y"] + tip["height"], bar["y"] + 1)
        self.assertIn("+", self.page.inner_text("#tourTip"))

    def test_tour_pulses_a_character_that_bursts(self):           # 今 of 今天天气很好 has no parts: the tour stuck at step 1
        self.open("?lang=en&p=2", tour=True)
        self.assertTrue(self.phrase_text().startswith("今天"))
        self.assertEqual(self.page.get_attribute("#phrase .ch.pulse", "data-ch"), "天")
        self.page.click("#phrase .ch.pulse")
        self.page.wait_for_selector("#tourTip:not([hidden])")

    def test_root_tile_buttons_are_not_clipped(self):               # ★ and +/− stick out 10px above the tile
        self.open("?open=" + quote("想") + "&lang=en")
        self.tree()
        star = self.page.locator("#tree > .node > .gw > .kbtn").bounding_box()
        box = self.page.locator("#tree").bounding_box()
        self.assertGreaterEqual(star["y"], box["y"])


if __name__ == "__main__":
    unittest.main()
