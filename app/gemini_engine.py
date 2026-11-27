"""Gemini engine: checks a script one claim at a time with Gemini function calling (generateContent).

Gemini can't run the Claude skill, so it gets lorecheck's tools directly. The guardrail is enforced here in code:
every quote the model returns is re-run through lorecheck.verify, and a quote that isn't on the page turns the
verdict into "couldn't verify", whatever the model said. Field names come from Google's generateContent OpenAPI
spec (aistudio.google.com/api-reference/generate-content.openapi.json, read 2026-11-25).
"""
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parent
sys.path.insert(0, str(APP.parent / ".claude" / "skills" / "lore-check"))
import lorecheck  # noqa: E402
import picker  # noqa: E402

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
VERDICTS = ("confirmed", "contradicted", "couldn't verify", "quote real, context different")
STATS = {"calls": 0}

BUSY = {}  # model -> time it answered 429/5xx; skipped for BUSY_FOR seconds, the same as letters.py
BUSY_FOR = 600


RATE_WAIT, RATE_TRIES = 30, 4  # the free tier's limits are per minute, so waiting it out beats failing the run


class AllBusy(RuntimeError):
    pass


def call(body):
    """One generateContent call. When every model is busy (free-tier per-minute limits), wait and try again
    rather than lose the claims already checked."""
    for attempt in range(RATE_TRIES + 1):
        try:
            return _call_once(body)
        except AllBusy:
            if attempt == RATE_TRIES:
                raise
            time.sleep(RATE_WAIT)


def _call_once(body):
    """Tries the config's gemini_models in order, skipping one that was busy lately (the same as letters.py)."""
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("Set the GEMINI_API_KEY environment variable first (Gemini engine).")
    models = picker.CFG["gemini_models"]
    fresh = [m for m in models if time.time() - BUSY.get(m, 0) > BUSY_FOR]
    errors = []
    for attempt, model in enumerate(fresh or models):  # all busy recently: try them all again anyway
        if attempt:
            time.sleep(3)
        req = urllib.request.Request(API.format(model=model), data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "x-goog-api-key": key})
        try:
            STATS["calls"] += 1
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            errors.append(f"{model}: HTTP {e.code} {e.read().decode(errors='replace')[:160]}")
            if e.code not in (429, 500, 502, 503, 504):
                raise RuntimeError("Gemini refused the request.\n" + errors[-1]) from None
        except (TimeoutError, urllib.error.URLError) as e:
            errors.append(f"{model}: {type(e).__name__}")
        BUSY[model] = time.time()
    raise AllBusy("Every Gemini model is busy. Try again in a few minutes.\n" + "\n".join(errors))


def _text(out):
    if not out.get("candidates"):
        why = (out.get("promptFeedback") or {}).get("blockReason", "no reply")
        raise RuntimeError(f"Gemini blocked the reply ({why})")
    parts = out["candidates"][0].get("content", {}).get("parts", [])
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))


def _json(text):
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    return json.loads(text)


CLAIMS_PROMPT = """Split this lore video script into numbered factual claims about the game's story and world.
Each claim gets the script line number it starts on. Skip opinion, jokes, stage directions in [ ], headers,
recaps of earlier episodes and gameplay talk. Split a sentence that holds two claims (who did it, and how they
reacted). How a character reacted or felt is a claim, and so is a denial: "you think she'll panic. She doesn't."
is the claim "she didn't panic". Write each claim so it stands alone, naming the character.
If a claim quotes or reports a character's words, put the script's exact words in "quote", else null.
Answer with only a JSON array: [{"line": 12, "claim": "...", "quote": null}]."""


def extract_claims(text, call):
    out = call({"systemInstruction": {"parts": [{"text": CLAIMS_PROMPT}]},
                "contents": [{"role": "user", "parts": [{"text": text}]}],
                "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}})
    claims = _json(_text(out))
    return [{"line": int(c["line"]), "claim": str(c["claim"]), "quote": c.get("quote")} for c in claims]


def _decl(name, description, **props):
    d = {"name": name, "description": description}
    if props:
        d["parameters"] = {"type": "object", "properties": {k: {"type": "string", "description": v}
                                                            for k, v in props.items()}, "required": list(props)}
    return d


TOOLS = [{"functionDeclarations": [
    _decl("search", "Search the game's wiki. Put a phrase in double quotes for an exact-phrase search.",
          terms="search terms"),
    _decl("page_grep", "Sentences of a wiki page that contain every word, with section, tier, hedged flag and "
          "the sentences before and after.", title="exact page title", words="2-4 distinctive words"),
    _decl("subpages", "A page's subpages, such as a character's dialogue or battle quotes pages.",
          title="exact page title"),
    _decl("dialogue", "Every dialogue page on the wiki (in-game tier)."),
    _decl("verify", "The guardrail: is this exact quote on the page? result exact, near (match is the real "
          "wording) or none.", title="exact page title", quote="the words to check"),
]}]

CHECK_PROMPT = """You check one lore claim against the game's wiki, using only the tools. Never use your own memory
of the game. You have at most 6 tool calls, so start with page_grep on the main character's own page (its title is
usually the character's name), then search only if that misses. Rules:
- Verdicts: "confirmed", "contradicted", "couldn't verify", "quote real, context different".
- A verdict other than couldn't verify needs a short quote from the page that passed the verify tool.
- contradicted: the page says something that can't be true with the claim, including how someone reacted or felt.
  A claim that something didn't happen needs you to look for the opposite. Read each hit's before/after sentences.
- Dialogue (anything a character says, quoted or reported) is checked on dialogue pages: exact-phrase search on the
  script's words, then subpages of the speaker, then dialogue. Verify the script's own words; a near result means the
  script misquotes, and the note gives the real wording.
- quote real, context different: the line is real but the page places it in another moment than the claim does.
- Tiers: in-game, book, wiki, speculation. Speculation or hedged sentences can never confirm.
When done, answer with only JSON: {"verdict": "...", "title": "page title", "quote": "...", "tier": "...", "note": "..."}"""


def _run_tool(game, name, args):
    """Run one tool the model asked for. Its arguments are untrusted (a list where a string belongs, a missing
    field), so they're coerced to strings and any failure goes back to the model as an error, never a crash."""
    args = {k: " ".join(map(str, v)) if isinstance(v, list) else str(v) for k, v in dict(args).items()}
    try:
        if name == "search":
            return lorecheck.search(game, args["terms"])
        if name == "page_grep":
            return lorecheck.grep(game, lorecheck.page(game, args["title"]), args["words"])[:8]
        if name == "subpages":
            return lorecheck.subpages(game, args["title"])
        if name == "dialogue":
            return lorecheck.dialogue_pages(game)
        if name == "verify":
            return lorecheck.verify(game, args["title"], args["quote"])
        return {"error": f"unknown tool {name}"}
    except KeyError as e:
        return {"error": f"missing argument {e}"}
    except Exception as e:  # a bad title or odd input from the model must not end the whole run
        return {"error": f"{type(e).__name__}: {e}"}


def _result(claim, verdict, note, title="", quote="", tier="", url=""):
    return {"line": claim["line"], "claim": claim["claim"], "verdict": verdict, "title": title, "quote": quote,
            "tier": tier, "url": url, "note": note}


def _hedged(game, title, match):
    """Does the sentence the match sits in use hedged wording ("suggesting", "it is believed")?
    The match alone can miss it: "always under Harbinger's control" has no hedge word of its own."""
    m = lorecheck.norm(match)
    for _, text in lorecheck.page(game, title)["sections"]:
        for sent in re.split(r"(?<=[.!?])\s+|\n+", text):
            s = lorecheck.norm(sent)
            if s and (m in s or s in m) and lorecheck.HEDGE.search(sent):
                return True
    return False


def guardrail(game, claim, ans):
    """The model's answer, checked in code. Only a quote that verify finds on the page survives."""
    verdict = ans.get("verdict")
    note = str(ans.get("note") or "")
    if verdict not in VERDICTS:
        return _result(claim, "couldn't verify", f"model gave no valid verdict ({verdict!r}). {note}".strip())
    if verdict == "couldn't verify":
        return _result(claim, verdict, note)
    title, quote = str(ans.get("title") or ""), str(ans.get("quote") or "")
    try:
        r = lorecheck.verify(game, title, quote) if title and quote else {"result": "none"}
    except lorecheck.WikiError as e:
        r = {"result": "none", "error": str(e)}
    if r["result"] == "none":
        return _result(claim, "couldn't verify", f"quote check failed: {quote!r} is not on {title!r}. {note}".strip())
    if verdict == "confirmed" and (r["tier"] == "speculation" or _hedged(game, title, r["match"])):
        return _result(claim, "couldn't verify", "fan theory, not canon: the source is speculation or hedged "
                       "wording.", title, r["match"], r["tier"], r["url"])
    if verdict == "confirmed" and r.get("negation_differs"):
        return _result(claim, "couldn't verify", f"the page says the opposite: {r['match']!r} (the quote "
                       f"{quote!r} differs by a not/never).", title, r["match"], r["tier"], r["url"])
    if r["result"] == "near":
        note = f"near-miss: {quote!r} isn't word for word; the page says {r['match']!r}. {note}".strip()
    return _result(claim, verdict, note, title, r["match"], r["tier"], r["url"])


def context_lines(numbered, line, around=6):
    """The numbered script lines from line-around to line+around."""
    rows = numbered.splitlines()
    return "\n".join(rows[max(line - 1 - around, 0):line + around])


def check_claim(game, claim, call, max_tools=6):
    text = f"Game: {game}\nScript line {claim['line']}: {claim['claim']}"
    if claim.get("quote"):
        text += f"\nThe script's own words for the quoted line: {claim['quote']}"
    if claim.get("context"):
        text += f"\nThe script around it (to tell who 'he' or 'she' is):\n{claim['context']}"
    body = {"systemInstruction": {"parts": [{"text": CHECK_PROMPT}]}, "tools": TOOLS,
            "contents": [{"role": "user", "parts": [{"text": text}]}], "generationConfig": {"temperature": 0}}
    used = 0
    while True:
        out = call(body)
        if not out.get("candidates"):  # a safety block: no candidates, a promptFeedback.blockReason instead
            why = (out.get("promptFeedback") or {}).get("blockReason", "no reply")
            return _result(claim, "couldn't verify", f"Gemini blocked the reply ({why})")
        content = out["candidates"][0].get("content", {"role": "model", "parts": []})
        calls = [p["functionCall"] for p in content.get("parts", []) if "functionCall" in p]
        if not calls:
            try:
                return guardrail(game, claim, _json(_text(out)))
            except (ValueError, AttributeError):
                return _result(claim, "couldn't verify", "the model's answer wasn't JSON")
        if used >= max_tools or "toolConfig" in body:
            return _result(claim, "couldn't verify", f"used all {max_tools} tool calls without a verified quote")
        body["contents"].append(content)  # sent back unchanged, so its thoughtSignature goes back too
        responses = []
        for fc in calls:
            used += 1
            result = _run_tool(game, fc.get("name"), fc.get("args") or {}) if used <= max_tools else \
                {"error": "tool budget used up"}
            fr = {"name": fc.get("name"), "response": {"result": result}}
            if fc.get("id"):
                fr["id"] = fc["id"]
            responses.append({"functionResponse": fr})
        body["contents"].append({"role": "user", "parts": responses})
        if used >= max_tools:  # one last turn with tools off, so the model gives its answer
            body["toolConfig"] = {"functionCallingConfig": {"mode": "NONE"}}


def report_path(src):
    folder = Path(src).parent if Path(src).exists() else APP.parent / "reports"
    base = f"lore-check-{dt.date.today():%Y-%m-%d}"
    path, n = folder / f"{base}.md", 2
    while path.exists():
        path, n = folder / f"{base}-{n}.md", n + 1
    return path


def _cell(s):
    return str(s or "").replace("|", "\\|").replace("\n", " ")


def write_report(src, game, results):
    needs = [r for r in results if r["verdict"] != "confirmed"]
    ok = [r for r in results if r["verdict"] == "confirmed"]
    link = lambda r: f"[{r['title']}]({r['url']})" if r["url"] else ""
    lines = [f"# Lore check: {Path(src).name}, {dt.date.today():%Y-%m-%d}",
             f"Checked by the Gemini engine against {', '.join(lorecheck.GAMES[game]['wikis'])}. Every quote passed "
             "lorecheck's verify in code.", "", f"## Needs your call ({len(needs)})",
             "| Line | Script says | Source says | Verdict | Tier | Link | Note |", "|---|---|---|---|---|---|---|"]
    lines += [f"| {r['line']} | {_cell(r['claim'])} | {_cell(r['quote'])} | {r['verdict']} | {r['tier']} | "
              f"{link(r)} | {_cell(r['note'])} |" for r in needs]
    lines += ["", "## Wording notes"] + [f"- Line {r['line']}: {r['note']}" for r in results
                                        if "near-miss" in r["note"]]
    lines += ["", f"## Confirmed ({len(ok)})", "| Line | Claim | Quote | Tier | Link |", "|---|---|---|---|---|"]
    lines += [f"| {r['line']} | {_cell(r['claim'])} | {_cell(r['quote'])} | {r['tier']} | {link(r)} |" for r in ok]
    count = lambda v: sum(r["verdict"] == v for r in results)
    lines += ["", "## Not checked", "- Opinion, stage directions, recaps and gameplay talk were skipped when the "
              "claims were split.", "",
              f"{count('confirmed')} confirmed, {count('contradicted')} contradicted, "
              f"{count('quote real, context different')} context, {count(VERDICTS[2])} unverified"]
    path = report_path(src)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def gemini_check(src, game, say=print):
    """Check a whole script with Gemini and write the report next to it. Returns the report's path."""
    if not os.environ.get("GEMINI_API_KEY"):
        raise RuntimeError("Set the GEMINI_API_KEY environment variable first (Gemini engine).")
    say("Reading the script")
    text = lorecheck.read_input(src)
    say("Splitting the script into claims")
    claims = extract_claims(text, call)
    results = []
    for i, c in enumerate(claims, 1):
        say(f"Claim {i}/{len(claims)}, line {c['line']}")
        results.append(check_claim(game, {**c, "context": context_lines(text, c["line"])}, call))
    say("Writing the report")
    return write_report(src, game, results)
