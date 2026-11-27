# Case study: Lore Checker

**The problem.** I write video game lore scripts for YouTube. An LLM can fact-check a script against the game's
wiki, but it will also invent a convincing quote, mix up who said what, or treat a fan theory as canon. A
fact-checker that makes things up is worse than none.

**The fix: the model proposes, code verifies.** The AI breaks a script into claims and searches the wiki. Every
quote it wants to cite must then pass a deterministic `verify` step: plain Python that fetches the page through
the MediaWiki API and matches the quote word for word.
- **Exact match:** whole words only.
- **Near-miss:** a misquote, caught by a `difflib` sliding window at a 0.85 threshold.
- **Not found:** the quote can't be used.

A quote that fails `verify` can never support a verdict. That rule is enforced in code for the Gemini engine and
by the skill's rules for Claude.

## What I built

- **Python library and CLI** (~1,450 lines including the app; standard library only). It handles wiki search, a
  7-day page cache, quote verification and source tiers.
  - The tiers are in-game text, book canon, wiki prose, and speculation.
  - Hedged wording ("it is believed") and Trivia sections can never confirm a claim.
  - A match where only one side contains "not" gets flagged rather than confirmed.
- **Claude Code skill** that drives the CLI and writes a report: needs-your-call items first, then wording notes,
  then confirmed claims with quotes and links.
- **Local desktop app** on 127.0.0.1:
  - Finds any game's Fandom or wiki.gg wiki by name.
  - Shows live progress while a check runs.
  - Renders the report as tables with verdict badges.
- **Engine picker.**
  - Reads Claude usage-limit data from the CLI's event stream and picks Opus, Haiku or Gemini from the remaining
    weekly budget.
  - Falls back to a Gemini function-calling engine when Claude fails.
- **88 offline tests**, built test-first (red, then green), using captured wiki API responses as fixtures.

## Security

Script text and wiki text are untrusted input that goes into an LLM with tool access. An outside code review
caught a critical issue in my first version, and I fixed it.
- **Before the fix:**
  - The local web form had no cross-site request forgery protection, so any page open in another tab could start
    a run.
  - Headless Claude ran with broad shell, read and write permissions.
- **After the fix:**
  - A per-launch token on the form, and a Host-header check that blocks DNS rebinding.
  - Headless runs may only call the checker script, read inside the repo, and write to the reports folder.
  - Wiki search only fetches HTTPS URLs on Fandom or wiki.gg.
  - The command line can look up wikis but can't save them, so a planted instruction in a script can't change the
    game list.

## Results

- **Sample script** (made up, with four planted mistakes):
  - All four caught: two wrong facts, a misquoted line, and a fan theory.
  - All 9 true lines confirmed, every quote re-verified.
  - Took 71 seconds on Claude Sonnet.
- **My own unreleased script, with an old error put back:** it caught the error and confirmed 18 of 19 benchmark
  claims.

## What I'd do next, and what's still weak

- Dialogue paraphrased in a script can come back "confirmed" from the wiki's summary, even when the in-game wording
  differs.
- Weaker models are more willing to confirm from the wrong sentence. That's why Gemini is a fallback, not the
  default.

**Stack:** Python 3.13 standard library, MediaWiki API, Claude Code (headless `claude -p`, stream-json, scoped
permissions), Gemini `generateContent` with function calling, unittest.
