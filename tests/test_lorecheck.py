import io
import json
import shutil
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / ".claude" / "skills" / "lore-check"))
import lorecheck  # noqa: E402

lorecheck.ensure_game("mass-effect")  # the tests use the preset, whatever the user's own saved list holds

FIX = HERE / "fixtures"


def fixture(name):
    return (FIX / name).read_text(encoding="utf-8")


class Task1(unittest.TestCase):
    def test_clean_blockquote(self):
        self.assertEqual(lorecheck.clean("{{blockquote|Releasing control.}}"), "Releasing control.")

    def test_clean_links_italics_refs(self):
        self.assertEqual(lorecheck.clean("''[[Javik|The Prothean]]'' is here.<ref>x</ref>"), "The Prothean is here.")

    def test_sections_javik(self):
        secs = lorecheck.sections(fixture("javik.wikitext"))
        self.assertEqual(secs[0][0], "")
        self.assertTrue(any("initially unhappy at more of his race being wiped out" in t for _, t in secs))

    def test_api_adds_params(self):
        seen = []

        def get(url, headers):
            seen.append((url, headers))
            return b'{"ok": 1}'
        self.assertEqual(lorecheck.api("https://w", {"action": "parse"}, get=get), {"ok": 1})
        url, headers = seen[0]
        for part in ("api.php?", "format=json", "formatversion=2", "redirects=1"):
            self.assertIn(part, url)
        self.assertIn("lore-checker/0.1", headers["User-Agent"])

    def test_api_http_error(self):
        def get(url, headers):
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, io.BytesIO(b""))
        with self.assertRaises(lorecheck.WikiError) as e:
            lorecheck.api("https://w", {"action": "parse"}, get=get)
        self.assertIn("429", str(e.exception))
        self.assertIn("https://w", str(e.exception))

    def test_api_error_object(self):
        body = (FIX / "api" / "parse_missing.json").read_bytes()
        with self.assertRaises(lorecheck.WikiError) as e:
            lorecheck.api("https://w", {"action": "parse"}, get=lambda u, h: body)
        self.assertIn("missingtitle", str(e.exception))


PAGES = {
    "Harbinger (Collector)/Battle Quotes": "harbinger_battle_quotes.wikitext",
    "Javik": "javik.wikitext",
    "Collector General": "collector_general.wikitext",
    "Mini": "mini.wikitext",
}


class FakeWiki:
    """A get() that answers like masseffect.fandom.com, from fixtures and captured API responses."""

    def __init__(self):
        self.calls = []

    def __call__(self, url, headers):
        q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        self.calls.append(q)
        if q.get("action") == "parse":
            if q["page"] not in PAGES:
                return (FIX / "api" / "parse_missing.json").read_bytes()
            return json.dumps({"parse": {"title": q["page"], "wikitext": fixture(PAGES[q["page"]])}}).encode()
        lst = q.get("list")
        if lst == "search":
            return (FIX / "api" / "search_releasing.json").read_bytes()
        if lst == "allpages":
            return (FIX / "api" / "allpages_harbinger_collector.json").read_bytes()
        if lst == "categorymembers":
            name = {"Category:Unique dialogue": "cat_unique_dialogue", "Category:Books": "cat_books"}[q["cmtitle"]]
            data = json.loads((FIX / "api" / f"{name}.json").read_text(encoding="utf-8"))
            if q.get("cmnamespace") == "0":
                data["query"]["categorymembers"] = [m for m in data["query"]["categorymembers"] if m["ns"] == 0]
            return json.dumps(data).encode()
        raise AssertionError(f"unexpected request {q}")


class TempCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old_cache, lorecheck.CACHE = lorecheck.CACHE, Path(self.tmp)
        self.wiki = FakeWiki()

    def tearDown(self):
        lorecheck.CACHE = self.old_cache
        shutil.rmtree(self.tmp, ignore_errors=True)


class Task2(TempCache):
    def test_cache_safe_names(self):
        a = lorecheck.cache_path("mass-effect", "Priority: Eden Prime")
        b = lorecheck.cache_path("mass-effect", "Harbinger (Collector)/Battle Quotes")
        c = lorecheck.cache_path("mass-effect", "Priority/ Eden Prime")
        self.assertEqual(len({a, b, c}), 3)
        for p in (a, b, c):
            self.assertFalse(set(p.name) & set(':/\\?*"<>|'), p.name)
            self.assertLessEqual(len(p.name), 150)

    def test_page_uses_cache(self):
        p = lorecheck.page("mass-effect", "Javik", get=self.wiki)
        lorecheck.page("mass-effect", "Javik", get=self.wiki)
        self.assertEqual(len(self.wiki.calls), 1)
        lorecheck.page("mass-effect", "Javik", fresh=True, get=self.wiki)
        self.assertEqual(len(self.wiki.calls), 2)
        self.assertEqual(p["title"], "Javik")
        self.assertEqual(p["url"], "https://masseffect.fandom.com/wiki/Javik")
        self.assertTrue(any("initially unhappy" in t for _, t in p["sections"]))

    def test_page_missing_raises(self):
        with self.assertRaises(lorecheck.WikiError):
            lorecheck.page("mass-effect", "No Such Page", get=self.wiki)

    def test_search_strips_html(self):
        r = lorecheck.search("mass-effect", '"releasing control of this form"', get=self.wiki)
        self.assertEqual(r[0]["title"], "Harbinger (Collector)/Battle Quotes")
        self.assertNotIn("<", r[0]["snippet"])

    def test_subpages_prefix(self):
        r = lorecheck.subpages("mass-effect", "Harbinger (Collector)", get=self.wiki)
        self.assertEqual(self.wiki.calls[0]["apprefix"], "Harbinger (Collector)/")
        self.assertEqual(r, ["Harbinger (Collector)/Battle Quotes"])

    def test_tier_rules(self):
        t = lambda title, sec: lorecheck.tier("mass-effect", title, sec, get=self.wiki)
        self.assertEqual(t("Codex/Aliens: Extinct Races", "Protheans"), "in-game")
        self.assertEqual(t("Harbinger (Collector)/Battle Quotes", "Releasing Control"), "in-game")
        self.assertEqual(t("Javik", "Mass Effect: Revelation"), "book")
        self.assertEqual(t("Javik", "Revelation"), "book")
        self.assertEqual(t("Javik", "Trivia"), "speculation")
        self.assertEqual(t("Javik", "Biography"), "wiki")


class Task3(TempCache):
    T = "Harbinger (Collector)/Battle Quotes"

    def v(self, quote):
        return lorecheck.verify("mass-effect", self.T, quote, get=self.wiki)

    def test_verify_exact(self):
        r = self.v("Releasing control of this form.")
        self.assertEqual(r["result"], "exact")
        self.assertEqual(r["section"], "Releasing Control")
        self.assertEqual(r["tier"], "in-game")
        self.assertEqual(r["match"], "Releasing control of this form.")
        self.assertTrue(r["url"].endswith("Harbinger_(Collector)/Battle_Quotes"))

    def test_verify_near_misquote(self):
        r = self.v("releasing control of the form")
        self.assertEqual(r["result"], "near")
        self.assertGreaterEqual(r["score"], 0.9)
        self.assertIn("this form", r["match"].lower())

    def test_verify_made_up(self):
        self.assertEqual(self.v("The Reapers love humanity.")["result"], "none")

    def test_verify_normalizes(self):
        self.assertEqual(self.v("“Assuming  direct control.”")["result"], "exact")

    def test_norm_quote_style(self):
        self.assertEqual(lorecheck.norm('he is "releasing control," then'), lorecheck.norm("he is 'releasing control,' then"))

    def test_verify_markup_and_dashes(self):
        self.assertEqual(self.v("''[[Assuming]] direct control.''")["result"], "exact")
        self.assertEqual(lorecheck.norm("A — b – c ’d’"), "a - b - c 'd")


class Task4(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, name, text):
        p = self.dir / name
        p.write_text(text, encoding="utf-8")
        return str(p)

    def test_read_md(self):
        self.assertEqual(lorecheck.read_input(self.write("a.md", "a\nb")), "   1  a\n   2  b")

    def test_read_docx(self):
        import zipfile
        p = self.dir / "s.docx"
        xml = ('<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
               '<w:body><w:p><w:r><w:t>Jav</w:t></w:r><w:r><w:t>ik</w:t></w:r></w:p>'
               '<w:p><w:r><w:t>Vengeance</w:t></w:r></w:p></w:body></w:document>')
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("word/document.xml", xml)
        self.assertEqual(lorecheck.read_input(str(p)).splitlines(), ["   1  Javik", "   2  Vengeance"])

    def test_read_pdf_without_extra(self):
        p = self.write("s.pdf", "%PDF-1.4")
        old = sys.modules.get("pypdf", "absent")
        sys.modules["pypdf"] = None
        try:
            with self.assertRaises(lorecheck.MissingExtra) as e:
                lorecheck.read_input(p)
        finally:
            if old == "absent":
                del sys.modules["pypdf"]
            else:
                sys.modules["pypdf"] = old
        self.assertIn("pip install pypdf", str(e.exception))

    def test_read_youtube_without_extra(self):
        old = sys.modules.get("youtube_transcript_api", "absent")
        sys.modules["youtube_transcript_api"] = None
        try:
            with self.assertRaises(lorecheck.MissingExtra) as e:
                lorecheck.read_input("https://youtu.be/abc123def45")
        finally:
            if old == "absent":
                del sys.modules["youtube_transcript_api"]
            else:
                sys.modules["youtube_transcript_api"] = old
        self.assertIn("pip install youtube-transcript-api", str(e.exception))

    def test_read_empty(self):
        with self.assertRaises(ValueError) as e:
            lorecheck.read_input(self.write("e.txt", "  \n "))
        self.assertIn("nothing to check", str(e.exception))


class Task5(TempCache):
    def setUp(self):
        super().setUp()
        self.old_get, lorecheck.GET = lorecheck.GET, self.wiki

    def tearDown(self):
        lorecheck.GET = self.old_get
        super().tearDown()

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        old = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = out, err
        try:
            code = lorecheck.main(list(argv))
        finally:
            sys.stdout, sys.stderr = old
        return code, out.getvalue(), err.getvalue()

    def test_cli_verify_exit_codes(self):
        t = "Harbinger (Collector)/Battle Quotes"
        self.assertEqual(self.run_main("verify", "mass-effect", t, "Releasing control of this form.")[0], 0)
        self.assertEqual(self.run_main("verify", "mass-effect", t, "releasing control of the form")[0], 2)
        code, out, _ = self.run_main("verify", "mass-effect", t, "The Reapers love humanity.")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["result"], "none")

    def test_grep_hedged(self):
        code, out, _ = self.run_main("page", "mass-effect", "Collector General", "--grep", "always under Harbinger's control")
        hits = json.loads(out)
        self.assertEqual(code, 0)
        self.assertTrue(hits)
        self.assertTrue(all(h["hedged"] for h in hits))
        self.assertIn("suggesting that it was always under Harbinger's control", hits[0]["text"])
        self.assertIn("section", hits[0])
        self.assertIn("tier", hits[0])

    def test_grep_not_hedged(self):
        hits = json.loads(self.run_main("page", "mass-effect", "Javik", "--grep", "initially unhappy")[1])
        self.assertFalse(hits[0]["hedged"])

    def test_grep_gives_neighbours(self):
        hits = json.loads(self.run_main("page", "mass-effect", "Javik", "--grep", "grateful mercy")[1])
        self.assertIn("initially unhappy", hits[0]["before"])
        self.assertIn("after", hits[0])

    def test_cli_wiki_error_exit_3(self):
        code, out, err = self.run_main("--fresh", "page", "mass-effect", "No Such Page")
        self.assertEqual(code, 3)
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertIn("missingtitle", err)

    def test_cli_read(self):
        f = Path(self.tmp) / "s.md"
        f.write_text("Javik\n", encoding="utf-8")
        code, out, _ = self.run_main("read", str(f))
        self.assertEqual((code, out.strip()), (0, "1  Javik"))


class ReviewFixes(TempCache):
    def test_exact_needs_whole_words(self):
        r = lorecheck.verify("mass-effect", "Mini", "trusts him", get=self.wiki)
        self.assertNotEqual(r["result"], "exact")
        self.assertEqual(lorecheck.verify("mass-effect", "Mini", "distrusts him.", get=self.wiki)["result"], "exact")

    def test_near_flags_negation(self):
        r = lorecheck.verify("mass-effect", "Mini", "he wasn't angry at first", get=self.wiki)
        self.assertEqual(r["result"], "near")
        self.assertTrue(r["negation_differs"])
        r = lorecheck.verify("mass-effect", "Harbinger (Collector)/Battle Quotes", "releasing control of the form", get=self.wiki)
        self.assertFalse(r["negation_differs"])

    def test_empty_codex_prefix_is_not_in_game(self):
        g = lorecheck.GAMES["mass-effect"]
        old, g["codex_prefix"] = g["codex_prefix"], ""
        try:
            self.assertEqual(lorecheck.tier("mass-effect", "Javik", "Biography", get=self.wiki), "wiki")
        finally:
            g["codex_prefix"] = old

    def test_self_closing_ref_with_slash(self):
        self.assertEqual(lorecheck.clean('A<ref name="ME3/Javik" />He was initially unhappy.<ref>x</ref> End.'),
                         "AHe was initially unhappy. End.")


def siteinfo_get(live):
    """A fake getter: wikis in `live` answer siteinfo, every other host is a 404."""
    def get(url, headers):
        wiki = url.split("/api.php")[0]
        if wiki not in live:
            raise urllib.error.HTTPError(url, 404, "nope", {}, None)
        name, articles = live[wiki] if isinstance(live[wiki], tuple) else (live[wiki], 10)
        return json.dumps({"query": {"general": {"sitename": name}, "statistics": {"articles": articles}}}).encode()
    return get


class GameSearch(TempCache):
    def setUp(self):
        super().setUp()
        self.old_file, lorecheck.GAMES_FILE = lorecheck.GAMES_FILE, Path(self.tmp) / "games.json"
        self.saved = dict(lorecheck.GAMES)

    def tearDown(self):
        lorecheck.GAMES.clear()
        lorecheck.GAMES.update(self.saved)
        lorecheck.GAMES_FILE = self.old_file
        super().tearDown()

    def test_missing_saved_list_is_empty(self):
        self.assertEqual(lorecheck.load_games(Path(self.tmp) / "nope.json"), {})

    def test_preset_comes_back_after_delete(self):
        lorecheck.remove_game("mass-effect")
        self.assertNotIn("mass-effect", lorecheck.GAMES)
        self.assertNotIn("mass-effect", json.loads(lorecheck.GAMES_FILE.read_text(encoding="utf-8")))
        get = siteinfo_get({"https://masseffect.fandom.com": "Mass Effect Wiki"})
        hits = lorecheck.find_wiki("https://masseffect.fandom.com/wiki/Javik", get=get)
        self.assertEqual(hits[0]["key"], "mass-effect")
        lorecheck.add_game(hits[0])
        self.assertEqual(lorecheck.GAMES["mass-effect"]["codex_prefix"], "Codex/")
        self.assertEqual(lorecheck.GAMES["mass-effect"]["dialogue_category"], "Unique dialogue")

    def test_ensure_game_uses_presets_without_saving(self):
        lorecheck.remove_game("mass-effect")
        self.assertTrue(lorecheck.ensure_game("mass-effect"))
        self.assertIn("mass-effect", lorecheck.GAMES)
        self.assertNotIn("mass-effect", json.loads(lorecheck.GAMES_FILE.read_text(encoding="utf-8")))
        self.assertFalse(lorecheck.ensure_game("no-such-game"))

    def test_remove_unknown_game_is_harmless(self):
        lorecheck.remove_game("no-such-game")
        self.assertIn("mass-effect", lorecheck.GAMES)

    def test_find_by_name_guesses_subdomains(self):
        get = siteinfo_get({"https://eldenring.fandom.com": "Elden Ring Wiki"})
        self.assertEqual(lorecheck.find_wiki("Elden Ring", get=get),
                         [{"key": "eldenring", "name": "Elden Ring", "wiki": "https://eldenring.fandom.com",
                           "articles": 10}])

    def test_find_tries_wiki_gg(self):
        get = siteinfo_get({"https://terraria.wiki.gg": "Terraria Wiki"})
        self.assertEqual(lorecheck.find_wiki("terraria", get=get)[0]["wiki"], "https://terraria.wiki.gg")

    def test_find_biggest_wiki_first_and_keys_differ(self):
        get = siteinfo_get({"https://eldenring.fandom.com": ("Elden Ring Wiki", 90),
                            "https://eldenring.wiki.gg": ("Eldenpedia", 9000)})
        hits = lorecheck.find_wiki("Elden Ring", get=get)
        self.assertEqual([h["wiki"] for h in hits], ["https://eldenring.wiki.gg", "https://eldenring.fandom.com"])
        self.assertEqual(len({h["key"] for h in hits}), 2)

    def test_find_known_game_needs_no_request(self):
        def get(url, headers):
            raise AssertionError("known games need no lookup")
        self.assertEqual(lorecheck.find_wiki("mass effect", get=get)[0]["key"], "mass-effect")

    def test_find_by_pasted_url(self):
        get = siteinfo_get({"https://hollowknight.fandom.com": "Hollow Knight Wiki"})
        hits = lorecheck.find_wiki("https://hollowknight.fandom.com/wiki/The_Knight", get=get)
        self.assertEqual(hits[0]["wiki"], "https://hollowknight.fandom.com")

    def test_find_refuses_other_hosts(self):
        def get(url, headers):
            raise AssertionError("must not fetch " + url)
        for bad in ("http://hollowknight.fandom.com", "https://127.0.0.1/wiki", "https://evil.example/x",
                    "https://fandom.com.evil.example/"):
            self.assertEqual(lorecheck.find_wiki(bad, get=get), [], bad)

    def test_find_nothing(self):
        self.assertEqual(lorecheck.find_wiki("zzqq", get=siteinfo_get({})), [])

    def test_add_game_saves_and_is_usable(self):
        lorecheck.add_game({"key": "eldenring", "name": "Elden Ring", "wiki": "https://eldenring.fandom.com"})
        self.assertIn("eldenring", lorecheck.GAMES)
        self.assertIn("eldenring", json.loads(lorecheck.GAMES_FILE.read_text(encoding="utf-8")))
        self.assertIn("mass-effect", json.loads(lorecheck.GAMES_FILE.read_text(encoding="utf-8")))

        def get(url, headers):
            raise AssertionError("an empty category needs no request: " + url)
        self.assertEqual(lorecheck.tier("eldenring", "Malenia", "Lore", get=get), "wiki")


class Sources(unittest.TestCase):
    REPORT = ("| 17 | x | y | contradicted | wiki | [Garrus Vakarian](https://masseffect.fandom.com/wiki/Garrus_Vakarian) |\n"
              "| 21 | x | y | contradicted | wiki | [SSV Normandy](https://masseffect.fandom.com/wiki/SSV_Normandy) |\n"
              "| 31 | again | [Garrus Vakarian](https://masseffect.fandom.com/wiki/Garrus_Vakarian) |\n"
              "planted: [click me](https://evil.example/x) and [local](https://127.0.0.1/wiki/A)\n")

    @staticmethod
    def get(url, headers):
        if url.startswith("https://masseffect.fandom.com/api.php"):
            return json.dumps({"query": {"general": {"sitename": "Mass Effect Wiki"},
                                         "rightsinfo": {"url": "https://www.fandom.com/licensing",
                                                        "text": "CC-BY-SA"}}}).encode()
        raise AssertionError("must not fetch " + url)

    def test_block_lists_each_page_once_with_plain_urls(self):
        out = lorecheck.sources_block(self.REPORT, get=self.get)
        self.assertEqual(out.count("https://masseffect.fandom.com/wiki/Garrus_Vakarian"), 1)
        self.assertIn("Garrus Vakarian: https://masseffect.fandom.com/wiki/Garrus_Vakarian", out)
        self.assertIn("SSV Normandy: https://masseffect.fandom.com/wiki/SSV_Normandy", out)
        self.assertNotIn("](", out)  # YouTube descriptions don't render markdown

    def test_block_credits_the_wiki_license(self):
        out = lorecheck.sources_block(self.REPORT, get=self.get)
        self.assertIn("Mass Effect Wiki", out)
        self.assertIn("CC-BY-SA", out)
        self.assertIn("https://www.fandom.com/licensing", out)

    def test_block_drops_links_that_are_not_wiki_pages(self):
        out = lorecheck.sources_block(self.REPORT, get=self.get)
        self.assertNotIn("evil.example", out)
        self.assertNotIn("127.0.0.1", out)

    def test_block_survives_a_wiki_outage(self):
        def down(url, headers):
            raise urllib.error.URLError("offline")
        out = lorecheck.sources_block(self.REPORT, get=down)
        self.assertIn("SSV Normandy: https://masseffect.fandom.com/wiki/SSV_Normandy", out)
        self.assertIn("masseffect.fandom.com", out)

    def test_block_empty_without_links(self):
        self.assertEqual(lorecheck.sources_block("no links here", get=self.get), "")


if __name__ == "__main__":
    unittest.main()
