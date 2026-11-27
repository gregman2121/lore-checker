# Lore checker: idea notes (brainstorm, not a design yet)

Started 2026-11-25. Nothing is built. The design doc comes next, after Greg picks an approach.

## What it is
Paste in a lore video script. The tool splits it into claims and checks each one against the game's own sources.
Each claim comes back **confirmed** (with a quote and link), **contradicted** (with what the source says) or
**couldn't verify**. It never guesses.

## Proof it works (2026-11-25 test)
I checked the Codex After Dark Video 3 script by hand against 16 Mass Effect Wiki pages, using the free MediaWiki API
(masseffect.fandom.com/api.php). It cost $0.
- 19 claims confirmed.
- 1 real error found: Javik's reaction. Greg, Gemini and an earlier pass had all missed it.
- 1 quote couldn't be verified (a Harbinger line), which shows the tool needs dialogue as a source.
- Report: `CodexAfterDark/videos/03-what-happened-to-the-protheans/lore-check-2026-11-25.md`

## Source tiers (Greg, 11/25: rank by how close the source is to the game)
1. In-game text: codex entries and dialogue. The ME wiki has 31 `Codex/` pages holding the actual codex text.
2. Official books and comics. They're canon, but they can contradict the games. ME: Deception had so many errors that
   BioWare and Del Rey publicly apologized (wiki "Controversy" section). The report must say "book canon" vs "game canon".
3. Wiki articles. These are fan summaries; label them "the wiki says".

## Wiki facts checked
- ME wiki covers the novels (Revelation, Ascension, Retribution, Deception, each with a "Story" section), and character
  pages tag sections by source (e.g. Saren has "Mass Effect: Revelation" and "Mass Effect: Ascension" sections). So one
  wiki can supply both tiers, if the tool reads the section headings.
- Witcher wiki: Geralt's page has the book biography first, then separate sections for The Witcher, The Witcher 2 and
  The Witcher 3 (with journal entries). The books and games are separate canons there, so a claim must name which one.

## Rules
- Fetch on demand and quote short excerpts with links. Never host or republish a game's codex or book text (it's copyrighted).
- Use the wiki APIs (`api.php`), not scraping. They're free and polite. Send a User-Agent string.

## Open questions
- Who it's for first: Greg's Video 4 (Thessia) script, then other lore creators.
- Form: a Claude Code skill vs a small web app vs a CLI.
- Where to find dialogue sources for quote checks.
