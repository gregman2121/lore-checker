# Lore Checker: design (draft for Greg's approval, 2026-11-25)

## Intent and the why

Lore videos live or die on getting canon right: fans catch mistakes and say so in the comments. The tool checks a
script (or anyone's lore claims) against the game's own sources and returns a report. For each claim it says
**confirmed**, **contradicted** or **couldn't verify**, with the exact quote and a link.

The AI never writes anything and never uses its own memory. Every verdict has to carry a quote that the code
confirms really appears on the source page. That makes it trustworthy to people who dislike AI: you aren't
trusting the AI, you're clicking the link.

- **Who it's for first:** Greg's Codex After Dark scripts (Mass Effect), starting with Video 4 (Thessia).
- **Who it's for next:** anyone who writes scripts with Claude (the skill is shared publicly). After that, everyday
  viewers and fans checking someone else's video (Phase 2 web page).
- **Proof it works:** the hand-run test on 2026-11-25 (`CodexAfterDark/videos/03-what-happened-to-the-protheans/lore-check-2026-11-25.md`)
  found the Javik error that three earlier passes missed.

## Goals

- Phase 1 (this design): a Claude Code skill, `lore-check`, that Greg runs on a script file and that produces the
  same kind of report as the 11/25 test, in minutes instead of an hour.
- It works for Mass Effect out of the box, and for any other game whose wiki runs MediaWiki (most Fandom and wiki.gg
  wikis), by adding one entry to a games list.
- It ranks sources: **in-game** (codex, item text, dialogue) > **books/comics** > **wiki summary** > **speculation**
  (fan theory: it labels claims, never confirms them). Every verdict
  names its tier, and book canon is labelled as book canon.
- It's published as a public GitHub repo, so other Claude users can install it by copying one folder.

## Non-goals (for Phase 1)

- No web page, no hosting, no Gemini. That's Phase 2 (sketched below).
- No browser extension. That's Phase 3, someday.
- No rewriting the script. It reports; Greg decides. (The 11/25 Javik fix was applied only on Greg's yes.)
- No hosting or bulk-copying codex or book text. It fetches on demand and quotes short excerpts with links.

## Anti-goals (a failure even if it "works")

- A verdict whose quote isn't really on the page. This is the hallucination the tool exists to prevent.
- "Confirmed" based on the model's memory, with no source.
- Calling book-only lore "game canon", or wiki speculation ("it is believed...") fact.
- Hammering a wiki with requests. It caches pages, sends a User-Agent and makes one request at a time.

## Constraints

- Windows 11, PowerShell 5.1, Python 3.13. **The default is standard library only** (Greg, 11/25): plain `py lorecheck.py`
  works with nothing installed, on any Python 3.10+. Each extra is optional. The code tries the import, and if it
  fails, says which feature is off and how to turn it on (`pip install <x>`, or run it through `uv run`).
- Works with the standard library alone:
  - Text, .md and .txt input.
  - **.docx**: a .docx file is a zip of XML, so `zipfile` reads it.
  - **Near-misquote matching**: `difflib`. On 11/25, "releasing control of the form" vs "of this form" scored **0.95**.
  - Basic wiki-markup cleanup with `re`.
- Optional extras:
  - `pypdf`: PDF input.
  - `youtube-transcript-api`: YouTube link input, for checking someone else's video.
  - `mwparserfromhell`: cleaner markup parsing than the regex fallback.
- $0 to run. In Phase 1, the Claude session running the skill does all the reading and judging, on Greg's subscription.
- Wiki access goes only through the MediaWiki API (`<wiki>/api.php`), never through page scraping.

## Approaches (picked in conversation 2026-11-25)

| | Approach | Trade-off |
|---|---|---|
| **1 (picked first)** | Claude Code skill | $0, fastest to build, Greg is the first user. Only Claude Code users can run it |
| **2 (picked second)** | Simple web page: paste box, file upload, YouTube link; hosted on Cloudflare like Dealt Golf; AI on Gemini's free tier with a daily cap | Reaches everyday people. Free-tier limits need checking; per-check AI cost has to stay at $0 or be capped |
| 3 (later, "side get") | YouTube browser extension with a "check this video" button | The coolest, but needs Phase 2's backend anyway |

Greg picked 1, then 2, with 3 as an eventual option. Building the engine first means the web page is a thin layer
over something already proven.

## How Phase 1 works

**Folder (the public repo):** `Personal\lore-checker\`
```
.claude/skills/lore-check/SKILL.md       the instructions Claude follows
.claude/skills/lore-check/lorecheck.py   the deterministic tools (no AI inside)
.claude/skills/lore-check/games.json     game -> wiki API URL(s) + source-tier rules
app/                                     the desktop app (local page + desktop shortcut)
tests/                          the Video 3 test case and its expected results
README.md                       what it is, how to install, an example report
```
Greg's copy is installed into `CodexAfterDark\.claude\skills\lore-check\`, the same place as his `yt-*` skills.
Other users copy it to `~/.claude/skills/`.

**`lorecheck.py` commands (all print JSON or plain text for Claude to read):**
- `games`: list known games.
- `read <file-or-YouTube-URL>`: turn a .md/.txt/.pdf/.docx file or a YouTube transcript into plain text with line numbers.
- `subpages <game> "<title>"`: list a page's subpages (dialogue, battle quotes).
- `search <game> "<terms>"`: wiki search; returns the top page titles and snippets.
- `page <game> "<title>" [--grep "<words>"]`: fetch (and cache) a page's text. With `--grep`, return only the
  matching passages and the section heading each one sits under.
- `tier <game> "<title>" "<section>"`: in-game / book / wiki, from the rules in `games.json`. For example, a title that
  starts with `Codex/` is in-game; a section named after a book in the game's book list is book canon.
- `verify <game> "<title>" "<quote>"`: **the guardrail.** Exits non-zero unless the quote appears on the cached page,
  after normalizing whitespace and quote marks. Claude must pass this before a verdict can say confirmed or contradicted.
- Cache: `.cache/<game>/<title>.txt`. It refetches after 7 days or with `--fresh`.

**The skill's steps (`SKILL.md`):**
1. Work out the game (ask if unclear) and check that it's in `games.json`. If it isn't, offer to add it from a wiki URL.
2. Split the text into numbered factual claims with line references. Skip opinion, jokes and gameplay talk, and list
   what was skipped.
3. For each claim, search, read the best one or two pages with `--grep`, and try other search terms if the first try
   misses (at most 3 searches per claim).
4. Give a verdict only with a quote that passed `verify`, and label its tier. If no quote is found, the verdict is
   couldn't verify, never a guess.
5. Write the report next to the script as `lore-check-<date>.md`, in the 11/25 layout: needs your call, wording
   notes, confirmed, not checked. Then print a one-line summary.
6. Never edit the script. Offer the fixes and wait for a yes.

**`games.json` starting entries:** `mass-effect` (masseffect.fandom.com; codex prefix `Codex/`; book titles taken
from the wiki's `Books` category, which the novel pages carry, rather than typed in by hand). Phase 1 ships with that one entry.
**Dialogue (found 11/25 by Greg):** the ME wiki has dialogue subpages, like `Harbinger (Collector)/Battle Quotes` and
`Garrus Vakarian/Unique dialogue`. There are 29 pages in `Category:Unique dialogue`. These count as **in-game** tier. On
11/25 they verified the Harbinger quote, which the first pass missed because it never looked at subpages. So the
skill must look up a character's subpages (`list=allpages` with the character name as prefix), not just their main page.

**How it makes sure it finds every subpage (three nets, each tested 11/25):**
1. **Every subpage of a page:** `list=allpages` with prefix `<Title>/` returns all of them. A prefix of `Harbinger`
   returned `Harbinger`, `Harbinger (Collector)` and `Harbinger (Collector)/Battle Quotes`.
2. **Every dialogue page:** `list=categorymembers` on `Category:Unique dialogue` (29 pages on the ME wiki). This catches
   pages that aren't named after the character.
3. **Exact-phrase search across the whole wiki**, for any claim that quotes someone. `"releasing control of this form"`
   went straight to the Battle Quotes page. The script's wording, `"...of the form"`, found nothing. **Nothing found is
   itself a clue:** the tool then fuzzy-matches against the nearest pages and reports the real wording.

**New verdict, "quote real, context different":** the Harbinger line is a real battle quote, but the script puts it at
the base ending. The report needs this fourth verdict next to confirmed, contradicted and couldn't verify.

**More than one wiki per game:** Fextralife also runs MediaWiki (1.43.1, checked 11/25) and answers the same `api.php`
calls. The Elden Ring Fextralife wiki returned a full page through the API, and it has 4,608 articles versus 5,007 on
Elden Ring Fandom. So `games.json` lists one or more wikis per game, in order, and `search` checks each in turn. There's
no Mass Effect wiki on Fextralife (`masseffect.wiki.fextralife.com` doesn't resolve), so ME stays Fandom only.

**Test fixture:** `script.md` is already fixed, so the test input is a copy of it with the old, wrong Javik
reaction put back (the script said he isn't angry; the wiki says he's "initially unhappy"). Adding Elden Ring or
The Witcher is a data change, not a code change.

## Fan theories (Greg, 11/25)

Scripts often present a fan theory as fact. So the tool adds a 4th source tier, **speculation**, which never confirms
anything. It only labels a claim: "this is a fan theory, not canon".
- **Phase 1 (free, default):** the wiki's own "Trivia" and "Speculation" sections, plus hedged wiki wording ("it is
  believed", "suggesting"). Example: the Collector General page says the General's eyes dimming is "suggesting it was
  always under Harbinger's control".
- **Later (optional):** Reddit and lore forums. These need either Reddit's API (an account and key, with usage rules to
  check first) or Firecrawl/ScrapeCreators credits, so the cost per check has to be stated before it's added. Not in
  Phase 1.

## Done means

- `tests/`: run on the **pre-fix** Video 3 lines, it flags the Javik reaction as contradicted, flags the Harbinger
  line as "quote real, context different" and as a near-misquote ("the form" vs "this form"), and confirms at least 15 of the 19 claims the 11/25 run confirmed.
- `verify` has its own unit test: a real quote passes, a made-up quote fails, and a one-word-off quote comes back as a
  near-miss with the real wording.
- Greg runs it on his next script and reads the report.
- The repo is public on GitHub with a README and an example report.

## Desktop app (Greg, 11/25: "make it an app on my desktop too")

This is part of Phase 1. It's a thin window over the skill, not a second engine.
- **What it is:** a small local web page (standard-library `http.server` on 127.0.0.1, the same pattern as the
  job-finder dashboard and Tee Watch's GUI), opened from a **desktop shortcut** that starts it and opens the browser.
- **The page:** pick the game, then paste text or choose a file, then press Check. It shows progress, then the report
  rendered with clickable source links, and saves the report next to the input file (or in `reports\` for pasted text).
- **How it checks:** it runs headless Claude, `claude -p`, in the lore-checker folder, so the `lore-check` skill does
  the work. That's $0 on Greg's subscription, and the same approach as job-finder's `letters.py`. It allows only the
  tools the skill needs: `py lorecheck.py`, plus reading and writing the report.
- **Engine picker, like job-finder's letter writer (Greg, 11/25):**
  - A dropdown offers Auto, opus, sonnet, haiku and gemini.
  - Auto uses the same rules as `letters.py` `pick_model`: % of the weekly Claude limit left per day decides
    opus ≥ 25, sonnet ≥ 12, haiku ≥ 5, otherwise gemini, and a 5-hour window at ≥ 95% means gemini.
  - The usage numbers come from Claude's own `rate_limit_event` in `--output-format stream-json`, saved to a usage file.
    Greg's local config points it at job-finder's `claude_usage.json`, so both tools share one budget.
  - If a Claude run fails (limit hit, error), it falls back to Gemini automatically.
  - The page says which engine ran and why.
- **The Gemini engine:** Gemini can't run a Claude Code skill, so it gets its own small loop, one claim at a time.
  - Gemini (function calling) is given `search`, `page --grep`, `subpages`, `dialogue` and `verify` as tools, with at
    most 6 tool calls per claim. It returns a verdict as JSON: `{verdict, title, quote, tier}`.
  - **The code re-runs `verify` on every quote.** If it fails, the verdict becomes couldn't verify. The guardrail is
    enforced in code here, not just in instructions.
  - It uses `GEMINI_API_KEY` (already set for job-finder) and the models `gemini-3.6-flash`, `gemini-3.5-flash` and
    `gemini-3.5-flash-lite`, in order, skipping a busy one, the same as `letters.py`.
  - It's $0 on the free tier, but probably slower on a long script because of per-minute limits (estimate, unmeasured).
  - It's also most of the Phase 2 web engine, done early.
- **Local only:** it binds to 127.0.0.1, with no Tailscale and no phone access in this version.
- **Not for other users yet:** everyone else gets the skill or, later, the Phase 2 web page. The desktop app needs
  Claude Code installed, which is fine for Greg.

## Phase 2 sketch (designed later, not now)

The same `lorecheck.py` logic, ported to a Cloudflare Worker (Dealt Golf already deploys that way). A page with a paste
box, a file upload and a YouTube link, which pulls the video's transcript. AI on Gemini's free tier with a per-day cap.
The report page shows quotes and links. A real design session happens once Phase 1 is proven.

## Left to the builder

- The exact report wording and how the claims get grouped.
- How `--grep` scores and orders passages.
- The cache file naming.
- How to normalize text for `verify` (curly quotes, the wiki's `''italics''` and link markup).

## Calls I made (Greg didn't decide these; check them)

1. Standard library is the default; PDF, YouTube and better markup parsing switch on only when their package is installed.
2. Phase 1 takes text, .md/.txt and .docx by default, plus PDF and YouTube with the extras.
3. The `verify` guardrail is in the code, not just in the instructions. It's what makes the no-memory promise real.
4. It lives in `Personal\lore-checker\` as its own public repo, and the skill is installed into `CodexAfterDark`.
5. At most 3 searches per claim, which keeps a 25-claim script to a few minutes and spares the wiki.
6. It never edits the script, the same rule as tonight's Javik fix.
