import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "app"))
sys.path.insert(0, str(HERE))
import gemini_engine as ge  # noqa: E402
from test_lorecheck import TempCache, lorecheck  # noqa: E402

T = "Harbinger (Collector)/Battle Quotes"
CLAIM = {"line": 111, "claim": "Harbinger releases control of the form", "quote": "releasing control of the form"}


def text_reply(obj):
    return {"candidates": [{"content": {"role": "model", "parts": [{"text": json.dumps(obj)}]}}]}


def tool_reply(name, args, sig="sig-1"):
    return {"candidates": [{"content": {"role": "model", "parts": [
        {"functionCall": {"name": name, "args": args, "id": "c1"}, "thoughtSignature": sig}]}}]}


class Scripted:
    """A fake call(): returns the scripted replies in order (the last one forever), and records each body."""

    def __init__(self, *replies):
        self.replies, self.bodies = list(replies), []

    def __call__(self, body):
        self.bodies.append(json.loads(json.dumps(body)))
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


class GeminiEngine(TempCache):
    def setUp(self):
        super().setUp()
        self.old_get, lorecheck.GET = lorecheck.GET, self.wiki

    def tearDown(self):
        lorecheck.GET = self.old_get
        super().tearDown()

    def test_guardrail_overrides_model(self):
        call = Scripted(text_reply({"verdict": "confirmed", "title": T, "quote": "Harbinger loves the Collectors.",
                                    "tier": "in-game"}))
        r = ge.check_claim("mass-effect", CLAIM, call)
        self.assertEqual(r["verdict"], "couldn't verify")
        self.assertIn("quote check failed", r["note"])

    def test_tool_budget(self):
        call = Scripted(tool_reply("search", {"terms": "Harbinger"}))
        r = ge.check_claim("mass-effect", CLAIM, call)
        self.assertEqual(r["verdict"], "couldn't verify")
        searches = [q for q in self.wiki.calls if q.get("list") == "search"]
        self.assertEqual(len(searches), 6)
        self.assertLessEqual(len(call.bodies), 7)

    def test_near_quote_reported(self):
        call = Scripted(text_reply({"verdict": "quote real, context different", "title": T,
                                    "quote": "releasing control of the form", "tier": "in-game"}))
        r = ge.check_claim("mass-effect", CLAIM, call)
        self.assertIn("Releasing control of this form.", r["note"])
        self.assertEqual(r["quote"], "Releasing control of this form.")
        self.assertEqual(r["verdict"], "quote real, context different")

    def test_tool_turn_shape(self):
        call = Scripted(tool_reply("verify", {"title": T, "quote": "Releasing control of this form."}),
                        text_reply({"verdict": "confirmed", "title": T, "quote": "Releasing control of this form.",
                                    "tier": "in-game"}))
        r = ge.check_claim("mass-effect", CLAIM, call)
        self.assertEqual(r["verdict"], "confirmed")
        self.assertEqual(r["tier"], "in-game")
        first, second = call.bodies
        self.assertIn("functionDeclarations", first["tools"][0])
        model_turn, user_turn = second["contents"][-2:]
        self.assertEqual(model_turn["parts"][0]["thoughtSignature"], "sig-1")  # echoed unchanged
        fr = user_turn["parts"][0]["functionResponse"]
        self.assertEqual((user_turn["role"], fr["name"], fr["id"]), ("user", "verify", "c1"))
        self.assertEqual(fr["response"]["result"]["result"], "exact")

    def test_tool_args_from_model_are_coerced(self):
        call = Scripted(tool_reply("page_grep", {"title": "Javik", "words": ["initially", "unhappy"]}),
                        tool_reply("verify", {"title": "Javik"}),  # missing quote: an error result, not a crash
                        text_reply({"verdict": "couldn't verify", "note": "n"}))
        r = ge.check_claim("mass-effect", CLAIM, call)
        self.assertEqual(r["verdict"], "couldn't verify")
        grep_result = call.bodies[1]["contents"][-1]["parts"][0]["functionResponse"]["response"]["result"]
        self.assertIn("initially unhappy", grep_result[0]["text"])
        verify_result = call.bodies[2]["contents"][-1]["parts"][0]["functionResponse"]["response"]["result"]
        self.assertIn("error", verify_result)

    def test_claim_context_sent(self):
        call = Scripted(text_reply({"verdict": "couldn't verify", "note": "n"}))
        ge.check_claim("mass-effect", {**CLAIM, "context": "[Switch voice: Javik]"}, call)
        self.assertIn("[Switch voice: Javik]", call.bodies[0]["contents"][0]["parts"][0]["text"])
        self.assertEqual(ge.context_lines("   1  a\n   2  b\n   3  c", 1, around=1), "   1  a\n   2  b")

    def test_extract_claims(self):
        call = Scripted(text_reply([{"line": 111, "claim": "c", "quote": None}]))
        self.assertEqual(ge.extract_claims("   1  text", call), [{"line": 111, "claim": "c", "quote": None}])
        self.assertEqual(call.bodies[0]["generationConfig"]["responseMimeType"], "application/json")

    def test_call_waits_out_rate_limit(self):
        import io
        import urllib.error
        tries, naps = [], []

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def urlopen(req, timeout):
            tries.append(req.full_url)
            if len(tries) <= 3:  # every model busy on the first pass
                raise urllib.error.HTTPError(req.full_url, 429, "quota", {}, io.BytesIO(b"{}"))
            return Resp(b'{"ok": 1}')
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test"}), \
                mock.patch.object(ge.urllib.request, "urlopen", urlopen), \
                mock.patch.object(ge.time, "sleep", naps.append), mock.patch.dict(ge.BUSY, clear=True):
            self.assertEqual(ge.call({}), {"ok": 1})
        self.assertEqual(len(tries), 4)
        self.assertIn(ge.RATE_WAIT, naps)

    def test_missing_key_message(self):
        src = Path(self.tmp) / "s.md"
        src.write_text("Javik is a Prothean.\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError) as e:
                ge.gemini_check(str(src), "mass-effect", say=lambda m: None)
        self.assertIn("GEMINI_API_KEY", str(e.exception))


    def test_blocked_reply_is_unverified_not_a_crash(self):
        call = Scripted({"candidates": [], "promptFeedback": {"blockReason": "SAFETY"}})
        r = ge.check_claim("mass-effect", CLAIM, call)
        self.assertEqual(r["verdict"], "couldn't verify")
        self.assertIn("SAFETY", r["note"])

    def test_hedged_sentence_cannot_confirm(self):
        call = Scripted(text_reply({"verdict": "confirmed", "title": "Collector General",
                                    "quote": "it was always under Harbinger's control", "tier": "wiki"}))
        r = ge.check_claim("mass-effect", CLAIM, call)
        self.assertEqual(r["verdict"], "couldn't verify")
        self.assertIn("fan theory", r["note"])

    def test_negated_near_quote_cannot_confirm(self):
        call = Scripted(text_reply({"verdict": "confirmed", "title": "Mini", "quote": "he wasn't angry at first",
                                    "tier": "wiki"}))
        r = ge.check_claim("mass-effect", CLAIM, call)
        self.assertEqual(r["verdict"], "couldn't verify")
        self.assertIn("He was angry at first.", r["note"])


if __name__ == "__main__":
    unittest.main()
