import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "app"))
sys.path.insert(0, str(HERE))
import lorecheck_app as app  # noqa: E402
import picker  # noqa: E402
from test_app import wait  # noqa: E402

DAY = 86400


def week(util, days_left, now=0.0):
    return {"seven_day": {"utilization": util, "resetsAt": now + days_left * DAY}}


class PickerTests(unittest.TestCase):
    def test_budget_fresh_week(self):
        self.assertEqual(picker.budget_per_day({}, 0), 100 / 7)

    def test_budget_floor(self):
        self.assertAlmostEqual(picker.budget_per_day(week(0.5, 0.1), 0), 50 / 0.25)

    def test_pick_rules(self):
        self.assertEqual(picker.pick_model(week(0.2, 2), 0)[0], "opus")
        self.assertEqual(picker.pick_model(week(0.9, 2), 0)[0], "haiku")
        self.assertEqual(picker.pick_model(week(0.99, 2), 0)[0], "gemini")
        model, reason = picker.pick_model(week(0.38, 2), 0)
        self.assertEqual((model, reason), ("opus", "31.0%/day left -> opus"))

    def test_five_hour_cutoff(self):
        usage = {**week(0.2, 2), "five_hour": {"utilization": 0.96, "resetsAt": 3600}}
        model, reason = picker.pick_model(usage, 0)
        self.assertEqual(model, "gemini")
        self.assertIn("5-hour", reason)
        usage["five_hour"]["resetsAt"] = -1  # already reset: ignored
        self.assertEqual(picker.pick_model(usage, 0)[0], "opus")


class FallbackTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.input = self.dir / "script.md"
        self.input.write_text("Javik is a Prothean.\n", encoding="utf-8")
        self.old_usage, app.USAGE = app.USAGE, self.dir / "usage.json"

    def tearDown(self):
        app.USAGE = self.old_usage
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_fallback_to_gemini(self):
        run = lambda cmd, **kw: SimpleNamespace(returncode=1, stdout="", stderr="limit hit")
        job = wait(app.start_job(self.input, "mass-effect", engine="sonnet", run=run, gemini=lambda p, g, say: "report"))
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(job["report"], "report")
        self.assertTrue(job["engine"].startswith("gemini (fallback"), job["engine"])
        self.assertIn("limit hit", job["engine"])

    def test_auto_gemini_skips_claude(self):
        app.USAGE.write_text('{"seven_day": {"utilization": 0.999, "resetsAt": %d}}' % (time.time() + DAY),
                             encoding="utf-8")

        def run(cmd, **kw):
            raise AssertionError("claude must not run when Auto picks gemini")
        job = wait(app.start_job(self.input, "mass-effect", engine="auto", run=run, gemini=lambda p, g, say: "r"))
        self.assertEqual(job["state"], "done", job)
        self.assertTrue(job["engine"].startswith("gemini (auto:"), job["engine"])

    def test_gemini_failure_shows_both_errors(self):
        run = lambda cmd, **kw: SimpleNamespace(returncode=1, stdout="", stderr="limit hit")

        def gemini(p, g, say):
            raise RuntimeError("Set GEMINI_API_KEY first.")
        job = wait(app.start_job(self.input, "mass-effect", engine="sonnet", run=run, gemini=gemini))
        self.assertEqual(job["state"], "error")
        self.assertIn("GEMINI_API_KEY", job["error"])
        self.assertIn("limit hit", job["error"])


if __name__ == "__main__":
    unittest.main()
