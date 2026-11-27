# Lore Checker (Phase 1: skill + desktop app) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `lore-check` Claude Code skill and a desktop app that check a lore script against a game's wiki and write
a claim-by-claim report. Every verdict cites a quote that code has confirmed appears on the source page.

**Architecture:** One standard-library Python module, `lorecheck.py`, does all the deterministic work: wiki API calls,
caching, source tiers, quote verification, reading input files. It has no AI inside. `SKILL.md` tells Claude how to use
it to split claims and judge them. The desktop app is a 127.0.0.1 `http.server` page that runs `claude -p` in the repo
folder, so the same skill does the checking, and then shows the report.

**Tech Stack:** Python 3.13 standard library (`urllib`, `json`, `re`, `difflib`, `zipfile`, `http.server`). Optional:
`pypdf`, `youtube-transcript-api`, `mwparserfromhell`. Tests: `py -m unittest`. Claude Code CLI for the app.

**Spec:** `Personal\lore-checker\design.md`

## Global Constraints

- Default is standard library only. Optional extras are imported inside the function that needs them. If the import
  fails, raise `MissingExtra("<Feature> support is off: pip install <package>")`. Never fail at import time.
- Wiki access only through `<wiki>/api.php` with `format=json&formatversion=2&redirects=1` and the User-Agent
  `lore-checker/0.1 (+https://github.com/gregman2121/lore-checker)`. One request at a time, never scraping.
- Cache pages at `.cache/<game>/<safe-title>.json` and refetch after 7 days or with `--fresh`.
- Source tiers, exact strings: `in-game`, `book`, `wiki`, `speculation`. Verdicts, exact strings: `confirmed`,
  `contradicted`, `couldn't verify`, `quote real, context different`.
- Never edit the user's script. Reports are written as `lore-check-<YYYY-MM-DD>.md`.
- Quote excerpts in reports stay short (one or two sentences). Never copy whole codex entries or book text.
- Windows paths and PowerShell 5.1. Tests run offline from fixtures; only Task 5 touches the network.
- The repo is `Personal\lore-checker\`, its own git repo. Going public on GitHub needs Greg's explicit yes (Task 8).

## Review Focus

1. **The wiki is down, rate-limits (429) or times out.** Expect a `WikiError` with the wiki name and status, not a stack
   trace. Pinned in Task 1 (`test_api_http_error`).
2. **Titles with `:` `/` `(` `)`, like "Priority: Eden Prime" or "Harbinger (Collector)/Battle Quotes".** These must make
   valid, distinct Windows cache filenames. Pinned in Task 2 (`test_cache_safe_names`).
3. **Curly quotes, em dashes, `''italics''` and `[[links|text]]` on either side of a quote.** These must still count as an
   exact match. Pinned in Task 3 (`test_verify_normalizes`).
4. **Empty or whitespace-only input.** Expect a clear "nothing to check" error, not an empty report. Pinned in Task 4
   (`test_read_empty`).
5. **`GEMINI_API_KEY` isn't set when Auto picks gemini or falls back.** The job page must say "set GEMINI_API_KEY" and
   show the Claude error that caused the fallback. Pinned in Task 9 (`test_missing_key_message`: with no key in the
   env, `gemini_check` raises `RuntimeError` containing `GEMINI_API_KEY`).
6. **The `claude` binary is missing or the run fails in the app.** The page must show the error text, not hang on
   "checking...". Pinned in Task 7 (`test_job_failure_shown`).

---

### Task 1: Repo, games list, API call and markup cleanup

**Files:**
- Create: `.claude/skills/lore-check/lorecheck.py`, `.claude/skills/lore-check/games.json`
- Create: `tests/test_lorecheck.py`, `tests/fixtures/` (copy `HarbQuotes.txt`, `Javik.txt` and `Collector_General.txt`
  from the 11/25 scratchpad `...\scratchpad\lore\`, renamed `harbinger_battle_quotes.wikitext`, `javik.wikitext` and
  `collector_general.wikitext`)
- Create: `.gitignore` (`.cache/`, `__pycache__/`, `reports/`)

(The skill sits in `.claude/skills/` so `claude -p` run in the repo finds it, and that same folder is what other
users copy.)

**Interfaces:**
- Produces: `GAMES: dict` loaded from `games.json`; `class WikiError(Exception)`; `class MissingExtra(Exception)`;
  `api(wiki: str, params: dict, get=None) -> dict`, where `get(url: str, headers: dict) -> bytes` defaults to urllib and
  tests inject a fake; `clean(wikitext: str) -> str`; `sections(wikitext: str) -> list[tuple[str, str]]` (heading,
  cleaned text), with the lead section's heading as `""`.

- [ ] **Step 1: `git init`, write `games.json`**

```json
{"mass-effect": {"name": "Mass Effect",
  "wikis": ["https://masseffect.fandom.com"],
  "codex_prefix": "Codex/",
  "dialogue_category": "Unique dialogue",
  "books_category": "Books",
  "speculation_sections": ["Trivia", "Speculation"]}}
```

- [ ] **Step 2: Write failing tests**
  - `test_clean_blockquote`: `clean("{{blockquote|Releasing control.}}") == "Releasing control."`
  - `test_clean_links_italics_refs`: `clean("''[[Javik|The Prothean]]'' is here.<ref>x</ref>") == "The Prothean is here."`
  - `test_sections_javik`: from the `javik.wikitext` fixture, some section text contains
    `"initially unhappy at more of his race being wiped out"`.
  - `test_api_adds_params`: with a fake `get` that records the URL, `api("https://w", {"action": "parse"})` calls a URL
    containing `api.php?`, `format=json`, `formatversion=2` and `redirects=1`, and sends the User-Agent header.
  - `test_api_http_error`: if the fake `get` raises `urllib.error.HTTPError(... 429 ...)`, then `WikiError` is raised and
    its message contains `429` and the wiki URL.

- [ ] **Step 3: Run `py -m unittest tests.test_lorecheck -v` and confirm they fail.** Expected: ImportError or
  AttributeError.

- [ ] **Step 4: Implement** `api`, `clean` and `sections`. `clean` is regex only: it drops `<ref>...</ref>`, file and
  category links and `{{...}}` templates, but keeps the first unnamed parameter of `blockquote`/`quote`. It unwraps
  `[[a|b]]` to `b` and `[[a]]` to `a`, and strips `''`/`'''`. Tests import `lorecheck` by adding the skill folder to
  `sys.path`.

- [ ] **Step 5: Run the tests and confirm they PASS. Then commit:** `feat: wiki api call and markup cleanup`

### Task 2: Cached pages, search, subpages, dialogue pages, tiers

**Files:** Modify `lorecheck.py`; Test `tests/test_lorecheck.py`

**Interfaces:**
- Consumes: `api`, `sections`, `GAMES`.
- Produces:
  - `page(game: str, title: str, fresh=False, get=None) -> dict` returns `{"title", "wiki", "url", "sections": [[heading, text], ...]}`.
    It uses the title the wiki resolves to after redirects. `url` is `<wiki>/wiki/<title with spaces as _>`.
  - `cache_path(game: str, title: str) -> Path`.
  - `search(game: str, terms: str, limit=5, get=None) -> list[dict]` returns `{"title", "wiki", "snippet"}`, checking
    each wiki in order. `list=search`, `srwhat=text`; the snippet has its HTML tags removed.
  - `subpages(game: str, title: str, get=None) -> list[str]` uses `list=allpages`, `apprefix=<title>/`.
  - `dialogue_pages(game: str, get=None) -> list[str]` uses `list=categorymembers` for `Category:<dialogue_category>`
    and keeps only titles containing `/`.
  - `book_titles(game: str, get=None) -> list[str]` uses `Category:<books_category>` and is cached in
    `.cache/<game>/_books.json`.
  - `tier(game: str, title: str, section: str, get=None) -> str` follows this order. If the title starts with
    `codex_prefix` or is in `dialogue_pages`, it's `in-game`. If the section's text equals a book title, or a book title
    with the `<game name>: ` prefix removed, it's `book`. If the section is in `speculation_sections`, it's
    `speculation`. Otherwise it's `wiki`.

- [ ] **Step 1: Write failing tests**, using a fake `get` that answers from fixtures and canned JSON:
  - `test_cache_safe_names`: `cache_path("mass-effect", "Priority: Eden Prime")` and
    `cache_path("mass-effect", "Harbinger (Collector)/Battle Quotes")` are different. Their filenames contain none of
    `:/\\?*"<>|` and are each at most 150 characters.
  - `test_page_uses_cache`: two `page()` calls make exactly one `get` call, and `fresh=True` makes a second one.
  - `test_subpages_prefix`: the request's `apprefix` is `"Harbinger (Collector)/"`, and the result is
    `["Harbinger (Collector)/Battle Quotes"]`.
  - `test_tier_rules`: `Codex/Aliens: Extinct Races` is `in-game`. `Harbinger (Collector)/Battle Quotes` (when it's in
    the dialogue list) is `in-game`. Section `Mass Effect: Revelation` (in the books list) is `book`. Section `Trivia`
    is `speculation`. Section `Biography` is `wiki`.

- [ ] **Step 2: Run and confirm they FAIL. Step 3: Implement. Step 4: Run and confirm they PASS.**
- [ ] **Step 5: Commit** `feat: cached pages, search, subpages, source tiers`

### Task 3: `verify`, the guardrail

**Files:** Modify `lorecheck.py`; Test `tests/test_lorecheck.py`

**Interfaces:**
- Consumes: `page`, `tier`.
- Produces: `norm(s: str) -> str`, which runs `clean`, lowercases, turns curly quotes into straight ones and em/en dashes
  into `-`, and collapses whitespace. `verify(game: str, title: str, quote: str, get=None) -> dict` returns
  `{"result": "exact"|"near"|"none", "score": float, "match": str, "section": str, "tier": str, "url": str}`.
  `match` is the source's own wording (from cleaned text, not normalized). `NEAR = 0.85`.

- [ ] **Step 1: Write failing tests** against the `harbinger_battle_quotes.wikitext` fixture:
  - `test_verify_exact`: `"Releasing control of this form."` gives `result == "exact"`, `section == "Releasing Control"`.
  - `test_verify_near_misquote`: `"releasing control of the form"` gives `result == "near"`, `score >= 0.9`, and
    `"this form" in match.lower()`.
  - `test_verify_made_up`: `"The Reapers love humanity."` gives `result == "none"`.
  - `test_verify_normalizes`: `“Assuming  direct control.”` (curly quotes, double space) gives `exact`.

- [ ] **Step 2: Run and confirm they FAIL.**
- [ ] **Step 3: Implement.** Exact means `norm(quote)` is a substring of `norm(section text)`. Near means sliding a window
  over each section's words, with window lengths of the quote's word count -1, 0 and +1, and taking the best
  `difflib.SequenceMatcher(None, a, b).ratio()`. Report the best window only when it scores at least `NEAR`.
- [ ] **Step 4: Run and confirm they PASS. Step 5: Commit** `feat: verify quotes against source text`

### Task 4: Reading input (text, md, docx built in; PDF and YouTube optional)

**Files:** Modify `lorecheck.py`; Test `tests/test_lorecheck.py`

**Interfaces:**
- Produces: `read_input(src: str) -> str` returns the text with lines numbered as `"{n:>4}  {line}"`. It accepts
  `.md`/`.txt`, `.docx` (via `zipfile`: `word/document.xml`, one line per `<w:p>`, the text of its `<w:t>` elements),
  `.pdf` (via `pypdf`, otherwise `MissingExtra`), and `youtube.com`/`youtu.be` URLs (via `youtube_transcript_api`,
  otherwise `MissingExtra`). Raises `ValueError("nothing to check")` for empty or whitespace-only text.

- [ ] **Step 1: Write failing tests**
  - `test_read_md`: a temp file with `"a\nb"` gives `"   1  a\n   2  b"`.
  - `test_read_docx`: build a minimal .docx in a temp dir with `zipfile` (two `<w:p>` paragraphs: "Javik", "Vengeance").
    The output lines are `"   1  Javik"` and `"   2  Vengeance"`.
  - `test_read_pdf_without_extra`: with `pypdf` import blocked (`sys.modules["pypdf"] = None`), a `.pdf` raises
    `MissingExtra` whose message contains `pip install pypdf`.
  - `test_read_empty`: a file containing `"  \n "` raises `ValueError` with `"nothing to check"`.
- [ ] **Step 2: FAIL. Step 3: Implement. Step 4: PASS. Step 5: Commit** `feat: read md, txt, docx, optional pdf and youtube`

### Task 5: Command line, plus a live smoke test

**Files:** Modify `lorecheck.py` (`main(argv: list[str]) -> int` with `argparse`, and `if __name__ == "__main__"`)

**Interfaces:**
- Produces these subcommands. Each prints JSON (`ensure_ascii=False`, indented) except `read`, which prints text.
  - `games`
  - `read <src>`
  - `search <game> <terms>`
  - `page <game> <title> [--grep WORDS]`. `--grep` returns only the sentences containing every word in WORDS, each with
    its `section`, `tier` and `hedged`. `hedged` is true when the sentence matches
    `it is believed|suggest|possibl|theor|speculat|may have|might`. The skill treats hedged wiki sentences as
    `speculation`. Add `test_grep_hedged`: the Collector General fixture's "suggesting that it was always under
    Harbinger's control" sentence gives `hedged: true`.
  - `subpages <game> <title>`
  - `dialogue <game>`
  - `tier <game> <title> <section>`
  - `verify <game> <title> <quote>`. Exit code 0 means exact, 2 means near, 1 means none.
  - A global `--fresh` flag.
  - `WikiError` and `MissingExtra` print one line to stderr and exit 3.

- [ ] **Step 1: Write a failing test** `test_cli_verify_exit_codes`: call `main()` with a monkeypatched fake `get`; the
  exact quote returns 0, the near one 2, the made-up one 1.
- [ ] **Step 2: FAIL. Step 3: Implement. Step 4: PASS.**
- [ ] **Step 5: Live smoke test** (network). Run
  `py .claude\skills\lore-check\lorecheck.py verify mass-effect "Harbinger (Collector)/Battle Quotes" "Releasing control of this form."`
  Expected: exit 0 and `"section": "Releasing Control"`. Also run `... search mass-effect "\"releasing control of this form\""`
  Expected: the first result is `Harbinger (Collector)/Battle Quotes`.
- [ ] **Step 6: Commit** `feat: command line`

### Task 6: `SKILL.md`, the Video 3 acceptance test, install into Codex After Dark

**Files:**
- Create: `.claude/skills/lore-check/SKILL.md`
- Create: `tests/acceptance/video3-prefix.md`: a copy of `CodexAfterDark\videos\03-what-happened-to-the-protheans\script.md`
  lines 1-219, with lines 179-180 changed back to the old line saying Javik isn't angry
- Create: `tests/acceptance/expected.md`: what the run must find (copied from the design doc's "Done means").
- Copy the skill folder into `..\CodexAfterDark\.claude\skills\lore-check\`.

**SKILL.md content (exact rules; the wording is the builder's):**
- The frontmatter description triggers on "lore check", "fact-check this script", "verify this lore", "is this video
  accurate", and a pasted YouTube lore link.
- The steps are the design's six (game, claims, search, verdict, report, never edit). Each command is named with its
  exact syntax from Task 5, run as `py "<skill dir>\lorecheck.py" ...`.
- Hard rules:
  - No verdict without a quote that passed `verify` (exit 0), or that came back as a `near` match, reported as a near-miss.
  - Never use your own memory of the game.
  - At most 3 searches per claim.
  - For quoted dialogue, always run exact-phrase search first, then `subpages` of the speaker, then `dialogue`.
  - Label every verdict with its tier.
  - A `speculation`-tier passage can only add "fan theory, not canon". It never confirms a claim.
  - Use "quote real, context different" when the quote verifies but the source's section or page puts it in a different scene.
- Report layout:
  - Needs your call: line, script says, source says, tier, link, suggested fix.
  - Wording notes.
  - Confirmed: line, claim, tier, link.
  - Not checked: what was skipped and why.
  - End with a one-line summary, e.g. `19 confirmed, 1 contradicted, 1 context, 0 unverified`.

- [ ] **Step 1: Write `video3-prefix.md` and `expected.md`.**
- [ ] **Step 2: Write SKILL.md.**
- [ ] **Step 3: Acceptance run.** From the repo root, run the skill on `tests/acceptance/video3-prefix.md`.
  Expected, checked against `expected.md`:
  - Javik lines 179-180 come back as `contradicted`, quoting "initially unhappy".
  - Line 111 comes back as `quote real, context different` and as a near-miss for "this form".
  - At least 15 of the 19 claims confirmed on 11/25 are confirmed.
  - No verdict quotes text that fails `verify`. Spot-check 3 quotes from the report with the CLI.
- [ ] **Step 4: Fix SKILL.md wording until Step 3 passes**, at most 3 rounds. If it still fails, stop and report what's
  missing. Don't loosen the expectations.
- [ ] **Step 5: Copy into CodexAfterDark's skills, then commit** `feat: lore-check skill, video 3 acceptance test`

### Task 7: Desktop app

**Files:**
- Create: `app/lorecheck_app.py`, `app/make-shortcut.ps1`
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: `GAMES` (imported from the skill folder).
- Produces:
  - `PORT = 4190` (Tee Watch already uses 4180) and `HOST = "127.0.0.1"`.
  - `build_command(input_path: Path, game: str, model: str) -> list[str]` returns `[claude_exe, "-p", prompt,
    "--model", model, "--allowedTools", "Bash(py:*)", "Read", "Write", "--permission-mode", "acceptEdits",
    "--no-session-persistence", "--output-format", "stream-json", "--verbose"]`. The stream's `rate_limit_event`
    `unifiedWindows` is saved to the usage file, the same as job-finder `letters.py:205-207`. The prompt is
    `"Use the lore-check skill on <input_path> for game <game>. Write the report next to it."` `claude_exe` is found the
    same way as job-finder `letters.py:182` (`shutil.which("claude")`, or `~/.local/bin/claude.exe`).
  - `start_job(input_path: Path, game: str, run=subprocess.run) -> str` returns a job id. It runs in a background thread
    with `cwd` set to the repo root and `CREATE_NO_WINDOW`.
  - `JOBS: dict[str, dict]` maps a job id to `{"state": "running"|"done"|"error", "report": str|None, "error": str|None}`.
  - Routes:
    - `GET /` shows a form: a game `<select>` from `GAMES`, a textarea, a file input, and Check.
    - `POST /check` saves pasted text to `reports/<YYYY-MM-DD-HHMM>.md`, or saves the uploaded file into `reports/`.
      It starts a job and redirects to `/job/<id>`.
    - `GET /job/<id>` refreshes every 3 s while running. When done, it shows the report in `<pre>` with markdown links
      turned into `<a href target=_blank>`. On error, it shows the error text.
  - `main()` serves the page and calls `webbrowser.open(f"http://{HOST}:{PORT}/")`.
  - `make-shortcut.ps1` creates a desktop shortcut, `Lore Checker.lnk`, with `WScript.Shell`. Its target is `pythonw.exe`
    (found via `py -c "import sys;print(sys.executable)"`, with `python.exe` swapped for `pythonw.exe`), its arguments
    are the full path to `app\lorecheck_app.py`, and its working directory is the repo root.

- [ ] **Step 1: Before relying on any `claude` flags, run `claude --help`** and confirm `--allowedTools`,
  `--permission-mode` and `--no-session-persistence` exist. (They did on 11/25.)
- [ ] **Step 2: Write failing tests**
  - `test_build_command`: it contains `"-p"`, `"Bash(py:*)"` and the input path, and not `"--dangerously-skip-permissions"`.
  - `test_job_done`: with a fake `run` that writes `lore-check-x.md` and returns code 0, `JOBS[id]["state"]` ends as
    `"done"` with the report text.
  - `test_job_failure_shown`: if the fake `run` raises `FileNotFoundError`, the state is `"error"` and `error` contains
    `claude`.
  - `test_server_binds_localhost`: `HOST == "127.0.0.1"`.
- [ ] **Step 3: FAIL. Step 4: Implement. Step 5: PASS.**
- [ ] **Step 6: Real run.** Run `make-shortcut.ps1`, double-click the shortcut, paste the Video 3 lines 176-183, and
  press Check. Expected: the report flags the Javik line. Use a copy of the lines, never the real script file in place.
- [ ] **Step 7: Commit** `feat: desktop app`

### Task 8: Engine picker (Auto / Claude models / Gemini), like the letter writer

**Files:**
- Create: `app/picker.py`, `app/config.json`
- Create: `app/my_config.json` (git-ignored; Greg's: `{"usage_file": "../job-finder/claude_usage.json"}`)
- Modify: `app/lorecheck_app.py` (dropdown, engine line on the job page, fallback)
- Test: `tests/test_picker.py`

**Interfaces:**
- `config.json` values, copied from job-finder's `config.json` on 11/25:
  - `auto_rules`: `[{"model":"opus","min_per_day":25},{"model":"sonnet","min_per_day":12},{"model":"haiku","min_per_day":5},{"model":"gemini","min_per_day":0}]`
  - `auto_five_hour_cutoff`: `95`
  - `gemini_models`: `["gemini-3.6-flash","gemini-3.5-flash","gemini-3.5-flash-lite"]`
  - `usage_file`: `"claude_usage.json"`
- Produces:
  - `budget_per_day(usage: dict, now: float) -> float`, which matches `letters.py:95-101` exactly, including
    `FRESH_WEEK = 100/7` and the 0.25-day floor.
  - `pick_model(usage: dict|None = None, now: float|None = None) -> tuple[str, str]`, returning `(model, reason)` with a
    reason such as `"31.0%/day left -> opus"` or `"5-hour window at 97% -> gemini"`.
  - `start_job(input_path, game, engine="auto", run=..., gemini=...)`. Auto calls `pick_model`. If a Claude run exits
    non-zero or writes no report, it runs `gemini_check` (Task 9) and records `"engine": "gemini (fallback: <reason>)"`
    in `JOBS[id]`.

- [ ] **Step 1: Write failing tests**
  - `test_budget_fresh_week`: `budget_per_day({}, 0) == 100/7`.
  - `test_pick_rules`: with `seven_day` utilization 0.2 and 2 days left, that's 40%/day, so `opus`. With 0.9 and 2 days
    left, that's 5%/day, so `haiku`. With 0.99, it's `gemini`.
  - `test_five_hour_cutoff`: a `five_hour` utilization of 0.96 that hasn't reset gives `gemini`, with "5-hour" in the reason.
  - `test_fallback_to_gemini`: a fake Claude `run` that returns code 1 and a fake `gemini` that returns `"report"` gives
    `state == "done"`, with an engine string that starts `"gemini (fallback"`.
- [ ] **Step 2: FAIL. Step 3: Implement. Step 4: PASS. Step 5: Commit** `feat: engine picker with gemini fallback`

### Task 9: Gemini engine

**Files:**
- Create: `app/gemini_engine.py`
- Test: `tests/test_gemini_engine.py`

**Interfaces:**
- Consumes: `lorecheck.search`, `page`, `subpages`, `dialogue_pages`, `verify` and `read_input`; `config.json`
  `gemini_models`.
- Produces:
  - `extract_claims(text: str, call) -> list[dict]` returns `[{"line": int, "claim": str, "quote": str|None}]`, from one
    JSON-mode Gemini call.
  - `check_claim(game: str, claim: dict, call, max_tools=6) -> dict` returns
    `{"line", "claim", "verdict", "title", "quote", "tier", "url", "note"}`.
  - `gemini_check(src: str, game: str, say=print) -> Path` writes `lore-check-<date>.md` in the same layout as Task 6
    and returns its path.
  - `call(body: dict) -> dict` is the one HTTP function. It tries the models in order and skips one that answered
    429/5xx for 10 minutes, the same as `letters.py:221-260`. Tests inject a fake.

- [ ] **Step 1: Read Google's current Gemini function-calling docs** (`generateContent` with `tools.functionDeclarations`,
  and how a `functionResponse` turn is sent back) before writing `call` and the loop. Don't write field names from memory.
- [ ] **Step 2: Write failing tests** with a scripted fake `call`:
  - `test_guardrail_overrides_model`: the fake model returns `verdict: "confirmed"` with a quote that's NOT on the page.
    `check_claim` returns `"couldn't verify"`, with a `note` mentioning the failed quote check.
  - `test_tool_budget`: a fake model that asks for `search` forever stops after 6 tool calls and returns `"couldn't verify"`.
  - `test_near_quote_reported`: a model quote of `"releasing control of the form"` against the Battle Quotes fixture gives
    a `note` containing the real wording `"Releasing control of this form."`.
- [ ] **Step 3: FAIL. Step 4: Implement. Step 5: PASS.**
- [ ] **Step 6: Live run:** run `py -c "..."` or the app with engine `gemini` on Video 3 lines 176-183 (a copy).
  Expected: Javik flagged as contradicted. Note how long it took and how many calls it made, for the README.
- [ ] **Step 7: Commit** `feat: gemini engine with code-enforced quote check`

### Task 10: README, then going public (only on Greg's yes)

**Files:** Create `README.md`, `tests/acceptance/example-report.md` (the Task 6 report)

- [ ] **Step 1: Write the README.** Cover:
  - What it does, and the no-memory, quote-verified promise.
  - Install by copying `.claude/skills/lore-check/` to `~/.claude/skills/`.
  - The optional extras with their `pip install` lines.
  - How to add a game to `games.json`: wiki URL(s), codex prefix, dialogue and books categories.
  - Source tiers and the four verdicts.
  - The copyright rule: short excerpts with links, never bulk text.
  - Link the example report.
- [ ] **Step 2: Run all tests:** `py -m unittest discover tests -v`. Expected: all pass.
- [ ] **Step 3: Commit** `docs: readme and example report`
- [ ] **Step 4: Ask Greg before publishing.** Then `gh repo create gregman2121/lore-checker --public --source . --push`,
  then `gh repo view --json visibility,url` to confirm the commit is on the remote.
