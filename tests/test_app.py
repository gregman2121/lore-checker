import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "app"))
import lorecheck_app as app  # noqa: E402

app.lorecheck.ensure_game("mass-effect")


def wait(job_id, timeout=5):
    end = time.time() + timeout
    while app.JOBS[job_id]["state"] == "running" and time.time() < end:
        time.sleep(0.02)
    return app.JOBS[job_id]


class AppTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.input = self.dir / "script.md"
        self.input.write_text("Javik is a Prothean.\n", encoding="utf-8")
        self.old_usage, app.USAGE = app.USAGE, self.dir / "usage.json"
        self.old_gemini, app.DEFAULT_GEMINI = app.DEFAULT_GEMINI, self.no_gemini

    @staticmethod
    def no_gemini(input_path, game, say=None):
        raise RuntimeError("gemini disabled in tests")

    def tearDown(self):
        app.USAGE = self.old_usage
        app.DEFAULT_GEMINI = self.old_gemini
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_build_command(self):
        cmd = app.build_command(self.input, "mass-effect", "sonnet")
        self.assertIn("-p", cmd)
        self.assertIn("Bash(py .claude/skills/lore-check/lorecheck.py *)", cmd)
        self.assertIn("Edit(./reports/**)", cmd)
        for loose in ("Bash(py:*)", "Write", "Read", "acceptEdits"):
            self.assertNotIn(loose, cmd)
        self.assertEqual(cmd[cmd.index("--permission-mode") + 1], "default")
        self.assertIn(str(self.input), " ".join(cmd))
        self.assertNotIn("--dangerously-skip-permissions", cmd)
        self.assertEqual(cmd[cmd.index("--model") + 1], "sonnet")

    def test_job_done(self):
        def run(cmd, **kw):
            self.assertEqual(Path(kw["cwd"]), app.REPO)
            (self.dir / "lore-check-x.md").write_text("# report\n1 confirmed", encoding="utf-8")
            event = {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {"seven_day": {
                "utilization": 0.2, "resetsAt": time.time() + 86400}}}}
            out = json.dumps(event) + "\n" + json.dumps({"type": "result", "result": "done"})
            return SimpleNamespace(returncode=0, stdout=out, stderr="")
        job = wait(app.start_job(self.input, "mass-effect", run=run))
        self.assertEqual(job["state"], "done", job)
        self.assertIn("1 confirmed", job["report"])
        self.assertIn("seven_day", json.loads(app.USAGE.read_text(encoding="utf-8")))

    def test_job_failure_shown(self):
        def run(cmd, **kw):
            raise FileNotFoundError(2, "The system cannot find the file specified", cmd[0])
        job = wait(app.start_job(self.input, "mass-effect", run=run))
        self.assertEqual(job["state"], "error")
        self.assertIn("claude", job["error"])

    def test_job_no_report_is_error(self):
        def run(cmd, **kw):
            return SimpleNamespace(returncode=1, stdout="", stderr="usage limit reached")
        job = wait(app.start_job(self.input, "mass-effect", run=run))
        self.assertEqual(job["state"], "error")
        self.assertIn("usage limit reached", job["error"])

    def test_server_binds_localhost(self):
        self.assertEqual(app.HOST, "127.0.0.1")
        self.assertEqual(app.PORT, 4190)

    def test_links_render(self):
        out = app.render_report("See [Javik](https://masseffect.fandom.com/wiki/Javik) <b>")
        self.assertIn('<a href="https://masseffect.fandom.com/wiki/Javik" target="_blank" rel="noopener">Javik</a>', out)
        self.assertIn("&lt;b&gt;", out)


    def test_links_cannot_inject_attributes(self):
        out = app.render_report('[x](https://a"onmouseover="alert(1))')
        self.assertNotIn('"onmouseover', out)

    def test_progress_from_claude_stream(self):
        def tool(name, **inp):
            return json.dumps({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": name, "input": inp}]}})
        lines = [tool("Skill", skill="lore-check"),
                 tool("Bash", command='py .claude/skills/lore-check/lorecheck.py read reports/x.md'),
                 tool("Bash", command='py .claude/skills/lore-check/lorecheck.py search mass-effect "Javik anger"'),
                 tool("Bash", command='py .claude/skills/lore-check/lorecheck.py verify mass-effect Javik "x y"'),
                 tool("Write", file_path="reports/lore-check-x.md")]
        seen = []

        def run(cmd, **kw):
            (self.dir / "lore-check-x.md").write_text("# report", encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="\n".join(lines), stderr="")
        job_id = app.start_job(self.input, "mass-effect", engine="sonnet", run=run)
        job = wait(job_id)
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(job["lookups"], 2)
        self.assertEqual(job["stage"], "write")
        self.assertIn("Searching the wiki: Javik anger", job["steps"])
        self.assertIn("Verifying a quote on Javik", job["steps"])
        self.assertIsNotNone(job["finished"])

    def test_progress_from_gemini(self):
        def gemini(p, g, say):
            say("Reading the script")
            say("Claim 3/8, line 12")
            return "report"
        job = wait(app.start_job(self.input, "mass-effect", engine="gemini", gemini=gemini))
        self.assertEqual(job["progress"], (3, 8))
        self.assertIn("3 of 8", app.progress_html({**job, "state": "running"}))

    def test_stream_run_real_process(self):
        code = "import sys; print('{\"type\": \"x\"}', flush=True); sys.stderr.write('boom\\n'); sys.exit(4)"
        seen = []
        r = app.stream_run([sys.executable, "-c", code], seen.append)
        self.assertEqual(r.returncode, 4)
        self.assertIn('"type"', r.stdout)
        self.assertIn("boom", r.stderr)
        self.assertEqual(len(seen), 2)

    def test_stream_run_kills_on_timeout(self):
        start = time.monotonic()
        r = app.stream_run([sys.executable, "-c", "import time; time.sleep(30)"], lambda line: None, timeout=1)
        self.assertNotEqual(r.returncode, 0)
        self.assertLess(time.monotonic() - start, 10)

    def test_brief_command_keeps_the_same_permissions(self):
        cmd = app.build_command(None, "mass-effect", "sonnet", topic="the fall of Thessia")
        prompt = cmd[cmd.index("-p") + 1]
        self.assertIn("research mode", prompt)
        self.assertIn("the fall of Thessia", prompt)
        self.assertEqual(cmd[cmd.index("--allowedTools"):cmd.index("--permission-mode")],
                         app.build_command(self.input, "mass-effect", "sonnet")[
                             cmd.index("--allowedTools"):cmd.index("--permission-mode")])

    def test_brief_job_reads_the_brief_from_reports(self):
        old, app.REPORTS = app.REPORTS, self.dir
        self.addCleanup(setattr, app, "REPORTS", old)

        def run(cmd, **kw):
            (self.dir / "lore-brief-thessia-2026-11-26.md").write_text("# Lore brief: Thessia", encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        job = wait(app.start_job(None, "mass-effect", engine="sonnet", run=run, topic="Thessia"))
        self.assertEqual(job["state"], "done", job)
        self.assertIn("Lore brief", job["report"])
        self.assertIn("Collecting facts", app.progress_html({**job, "state": "running"}))

    def test_brief_never_falls_back_to_gemini(self):
        def gemini(p, g, say):
            raise AssertionError("gemini has no research mode")
        run = lambda cmd, **kw: SimpleNamespace(returncode=1, stdout="", stderr="limit hit")
        job = wait(app.start_job(None, "mass-effect", engine="sonnet", run=run, gemini=gemini, topic="Thessia"))
        self.assertEqual(job["state"], "error")
        self.assertIn("limit hit", job["error"])
        job = wait(app.start_job(None, "mass-effect", engine="gemini", gemini=gemini, topic="Thessia"))
        self.assertIn("need Claude", job["error"])

    def test_finished_job_carries_sources_block(self):
        old = app.lorecheck.sources_block
        app.lorecheck.sources_block = lambda text: "Sources (W):\n- </textarea><script>x</script>: https://w"
        self.addCleanup(setattr, app.lorecheck, "sources_block", old)

        def run(cmd, **kw):
            (self.dir / "lore-check-x.md").write_text("# report", encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        job = wait(app.start_job(self.input, "mass-effect", engine="sonnet", run=run))
        self.assertIn("Sources (W)", job["sources"])
        out = app.sources_html(job)
        self.assertIn("&lt;/textarea&gt;&lt;script&gt;", out)
        self.assertNotIn("<script>x", out)

    def test_sources_failure_keeps_the_report(self):
        def boom(text):
            raise RuntimeError("wiki down")
        old, app.lorecheck.sources_block = app.lorecheck.sources_block, boom
        self.addCleanup(setattr, app.lorecheck, "sources_block", old)

        def run(cmd, **kw):
            (self.dir / "lore-check-x.md").write_text("# report", encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        job = wait(app.start_job(self.input, "mass-effect", engine="sonnet", run=run))
        self.assertEqual(job["state"], "done")
        self.assertEqual(app.sources_html(job), "")

    def test_describe_ignores_noise(self):
        self.assertEqual(app.describe("not json"), [])
        self.assertEqual(app.describe(json.dumps({"type": "result"})), [])
        self.assertEqual(app.describe(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": "py x.py 'unclosed"}}]}})),
            [("check", "Running a command")])
        games = json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash",
                            "input": {"command": "py .claude/skills/lore-check/lorecheck.py games"}}]}})
        self.assertEqual(app.describe(games), [("check", "Running games")])

    def test_report_renders_tables_and_badges(self):
        md = ("# Lore check: x\n\nIntro **bold** <script>.\n\n## Needs your call (1)\n\n"
              "| Line | Verdict |\n|---|---|\n| 3 | **Contradicted** |\n| 4 | Confirmed |\n\n- a note\n")
        out = app.render_report(md)
        self.assertIn("<h2>Lore check: x</h2>", out)
        self.assertIn("<strong>bold</strong> &lt;script&gt;", out)
        self.assertIn('<span class="badge bad">Contradicted</span>', out)
        self.assertIn('<span class="badge ok">Confirmed</span>', out)
        self.assertNotIn("---", out)
        self.assertIn("<li>a note</li>", out)
        self.assertIn("an <em>inactive</em> relay", app.render_report("an *inactive* relay"))
        self.assertIn("2 * 3 * 4", app.render_report("2 * 3 * 4"))


class ServerTests(unittest.TestCase):
    def setUp(self):
        import threading
        from http.server import ThreadingHTTPServer
        self.dir = Path(tempfile.mkdtemp())
        self.old = app.REPORTS, app.start_job
        app.REPORTS, self.started = self.dir, []
        app.start_job = lambda path, game, engine="auto", topic=None: (
            self.started.append(Path(path) if path else ("topic", topic)) or "j1")
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        app.REPORTS, app.start_job = self.old
        shutil.rmtree(self.dir, ignore_errors=True)

    def post(self, fields, host=None):
        import http.client
        b = "----x"
        body = "".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in fields.items())
        body = (body + f"--{b}--\r\n").encode()
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        headers = {"Content-Type": f"multipart/form-data; boundary={b}"}
        if host:
            headers["Host"] = host
        c.request("POST", "/check", body, headers)
        return c.getresponse().status

    def test_post_needs_token(self):
        self.assertEqual(self.post({"game": "mass-effect", "text": "Javik"}), 403)
        self.assertEqual(self.started, [])

    def test_post_needs_local_host(self):
        self.assertEqual(self.post({"game": "mass-effect", "text": "Javik", "token": app.TOKEN},
                                   host="evil.example:4190"), 403)

    def test_paste_keeps_line_numbers(self):
        self.assertEqual(self.post({"game": "mass-effect", "text": "line one\r\nline two", "token": app.TOKEN}), 303)
        sys.path.insert(0, str(HERE.parent / ".claude" / "skills" / "lore-check"))
        import lorecheck
        self.assertEqual(lorecheck.read_input(str(self.started[0])), "   1  line one\n   2  line two")

    def get(self, path, host=None):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.request("GET", path, headers={"Host": host} if host else {})
        r = c.getresponse()
        return r.status, r.read().decode()

    def test_search_lists_found_wikis(self):
        old = app.lorecheck.find_wiki
        app.lorecheck.find_wiki = lambda q: [{"key": "eldenring-wikigg", "name": "Eldenpedia",
                                              "wiki": "https://eldenring.wiki.gg", "articles": 6854}]
        try:
            status, page = self.get("/?q=elden+ring")
        finally:
            app.lorecheck.find_wiki = old
        self.assertEqual(status, 200)
        self.assertIn('value="https://eldenring.wiki.gg" checked', page)
        self.assertIn("6,854 articles", page)
        self.assertIn("Mass Effect", page)

    def test_search_needs_local_host(self):
        self.assertEqual(self.get("/?q=x", host="evil.example:4190")[0], 403)

    def test_post_new_wiki_adds_game(self):
        old = app.lorecheck.find_wiki, app.lorecheck.add_game
        added = []
        app.lorecheck.find_wiki = lambda q: [{"key": "eldenring", "name": "Elden Ring", "wiki": q}]
        def add_game(hit):
            added.append(hit)
            app.GAMES["eldenring"] = {"name": "Elden Ring"}
            return "eldenring"
        app.lorecheck.add_game = add_game
        try:
            status = self.post({"game": "https://eldenring.fandom.com", "text": "Malenia", "token": app.TOKEN})
        finally:
            app.lorecheck.find_wiki, app.lorecheck.add_game = old
            app.GAMES.pop("eldenring", None)
        self.assertEqual(status, 303)
        self.assertEqual(added[0]["wiki"], "https://eldenring.fandom.com")

    def test_post_refused_wiki(self):
        old = app.lorecheck.find_wiki
        app.lorecheck.find_wiki = lambda q: []
        try:
            self.assertEqual(self.post({"game": "https://evil.example", "text": "x", "token": app.TOKEN}), 400)
        finally:
            app.lorecheck.find_wiki = old
        self.assertEqual(self.started, [])

    def saved_list(self):
        """Point the saved list at a temp file for one test; restores GAMES afterwards."""
        old_file, old_games = app.lorecheck.GAMES_FILE, dict(app.GAMES)
        app.lorecheck.GAMES_FILE = self.dir / "games.json"

        def restore():
            app.lorecheck.GAMES_FILE = old_file
            app.GAMES.clear()
            app.GAMES.update(old_games)
        self.addCleanup(restore)

    def post_to(self, path, fields):
        import http.client
        b = "----x"
        body = "".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in fields.items())
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.request("POST", path, (body + f"--{b}--\r\n").encode(),
                  {"Content-Type": f"multipart/form-data; boundary={b}"})
        return c.getresponse().status

    def test_delete_removes_saved_game(self):
        self.saved_list()
        self.assertEqual(self.post_to("/delete", {"target": "mass-effect"}), 403)  # no token
        self.assertIn("mass-effect", app.GAMES)
        self.assertEqual(self.post_to("/delete", {"target": "mass-effect", "token": app.TOKEN}), 303)
        self.assertNotIn("mass-effect", app.GAMES)
        status, page = self.get("/")
        self.assertIn("No saved games yet", page)

    def test_save_adds_found_wiki(self):
        self.saved_list()
        old = app.lorecheck.find_wiki
        app.lorecheck.find_wiki = lambda q: [{"key": "hollowknight", "name": "Hollow Knight", "wiki": q}]
        try:
            self.assertEqual(self.post_to("/save", {"target": "https://hollowknight.fandom.com",
                                                    "token": app.TOKEN}), 303)
            self.assertEqual(self.post_to("/save", {"target": "not a url", "token": app.TOKEN}), 400)
        finally:
            app.lorecheck.find_wiki = old
        self.assertIn("hollowknight", json.loads((self.dir / "games.json").read_text(encoding="utf-8")))

    def test_topic_alone_starts_a_brief(self):
        status = self.post({"game": "mass-effect", "topic": "the fall\r\nof  Thessia", "token": app.TOKEN})
        self.assertEqual(status, 303)
        self.assertEqual(self.started, [("topic", "the fall of Thessia")])

    def test_script_wins_over_topic(self):
        self.post({"game": "mass-effect", "text": "Javik", "topic": "Thessia", "token": app.TOKEN})
        self.assertIsInstance(self.started[0], Path)

    def test_card_buttons_sit_outside_the_check_form(self):
        page = self.get("/")[1]
        check_form = page[page.index('action="/check"'):]
        self.assertIn('form="manage"', check_form)
        self.assertNotIn('<button class="mini" formaction', page)

    def test_form_carries_token(self):
        import urllib.request
        page = urllib.request.urlopen(f"http://127.0.0.1:{self.port}/").read().decode()
        self.assertIn(app.TOKEN, page)


if __name__ == "__main__":
    unittest.main()
