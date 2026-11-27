# Lore Checker

Fact-checks a video game lore script against the game's own wiki, claim by claim. For each claim it says
**confirmed**, **contradicted**, **couldn't verify** or **quote real, context different**, with a short quote and a
link you can click.

The AI never answers from memory. Quotes are checked with `lorecheck.py verify`, plain code that checks the words
really are on the source page. You aren't trusting the AI; you're clicking the link. In the Gemini engine that check
is enforced in code. In the Claude skill it's a rule the skill must follow, so spot-check a quote or two with
`verify` yourself.

It's a [Claude Code](https://claude.com/claude-code) skill, plus an optional desktop app.

## Install the skill

Copy the `.claude/skills/lore-check/` folder to `~/.claude/skills/lore-check/` (or into a project's
`.claude/skills/`). Then ask Claude Code something like:

> lore check my-script.md

Python 3.10 or newer is all it needs. Nothing to `pip install` for text, Markdown and Word (.docx) scripts.

### Optional extras

| For | Install |
|---|---|
| PDF scripts | `pip install pypdf` |
| Checking a YouTube video's transcript | `pip install youtube-transcript-api` |

Without them, those inputs say which package turns them on.

## What a report looks like

[`tests/acceptance/sample-script.md`](tests/acceptance/sample-script.md) is a short made-up Mass Effect script with
four planted mistakes; [`expected.md`](tests/acceptance/expected.md) says what a good report must catch.
[`example-report.md`](tests/acceptance/example-report.md) is a real run on it (Claude Sonnet through the desktop
app, 1 minute 11 seconds): all four mistakes flagged, and the 9 true lines confirmed with quotes that pass `verify`.

Known weak spot: a line the script paraphrases from dialogue can come back confirmed from the wiki's own summary,
even when the real in-game wording differs. The report adds a wording note, but treat confirmed dialogue as worth a
second look.

## Research briefs

Writing a new script? Ask for a brief instead of a check: type a topic in the app ("the fall of Thessia"), or say
"lore brief: <topic>" to the skill. You get a fact sheet built from the wiki: a summary, a facts table where every
fact has a short quote that passed `verify`, a timeline, in-game lines worth quoting, fan theories kept apart, and the
pages it read. It's saved as `reports/lore-brief-<topic>-<date>.md`. Briefs need Claude; the Gemini engine only checks
scripts. The Thessia brief took about 90 seconds on Sonnet, and every quote I spot-checked passed `verify`.

## For the video itself

- **Sources block.** Under every finished report or brief, the app shows a plain-text Sources section for the video
  description: each wiki page used, once, with its URL, plus the wiki's license credit read from the wiki itself.
  It's built by code, not the model. On the command line: `lorecheck.py sources <report.md>`.
- **Footage.** Reports and briefs end with a shot list: what to show for each confirmed claim, and the game and
  mission, taken only from the pages read. If no page says, it says "not on the pages read" instead of guessing.
- **Shorts ideas.** Briefs pick the 5 most surprising facts and draft a spoken hook for each. A hook may only say
  what its fact's quote says, but read it against the quote before you record.

## Source tiers

Every verdict names where its quote came from:

| Tier | What it is |
|---|---|
| `in-game` | codex entries and dialogue pages: what the game itself says |
| `book` | the novels and comics; labelled book canon, never game canon |
| `wiki` | the wiki's own summary |
| `speculation` | Trivia and Speculation sections, and hedged wiki wording ("it is believed", "suggesting"). It can only mark a claim as a fan theory; it never confirms anything |

## Add a game

Search for it in the app's "Find wiki" box (`lorecheck.py find "Elden Ring"` shows the same results). It guesses
the game's Fandom and wiki.gg addresses, asks each one for its name and size, and lists the biggest first. You can
also paste a wiki's `https://….fandom.com` or `https://….wiki.gg` address.

Press **Save** on a result to keep it in your list (running a check with it saves it too); the **×** on a saved game
removes it. The list lives in `.claude/skills/lore-check/games.json`, which git ignores.

A found game gets plain wiki tiers only: no codex, dialogue or book categories, so nothing from it is marked in-game
or book canon. Hand-tuned settings live in `presets.json` (Mass Effect ships there). A preset comes back with its
settings whenever you search for or save that wiki, even after you remove it from your list, and the command line
can always use a preset game.

To tune a game, or to add any other MediaWiki site, add an entry to `presets.json` (or your `games.json`):

```json
"my-game": {"name": "My Game",
  "wikis": ["https://mygame.fandom.com"],
  "codex_prefix": "<prefix of in-game text pages, or empty>",
  "dialogue_category": "<category that holds dialogue pages>",
  "books_category": "<category that holds novel and comic pages>",
  "speculation_sections": ["Trivia", "Speculation"]}
```

- `wikis`: one or more wiki base URLs (each must answer `<url>/api.php`). They're searched in order.
- `codex_prefix`: page titles that start with this are in-game text (Mass Effect uses `Codex/`).
- `dialogue_category`: the category holding dialogue pages. Its pages with a `/` in the title count as in-game.
- `books_category`: the category holding the novel and comic pages. Sections named after them are book canon.
- `speculation_sections`: section headings that hold fan theories.

Look the category names up on the wiki itself (its `Special:Categories` page). Only `mass-effect` ships tuned and tested.

## The command line

The skill drives `lorecheck.py`, and you can run it yourself:

```
py .claude/skills/lore-check/lorecheck.py verify mass-effect "Harbinger (Collector)/Battle Quotes" "Releasing control of this form."
```

`games`, `find`, `read`, `search`, `page --grep`, `subpages`, `dialogue`, `tier` and `verify` (exit 0 exact, 2 near, 1 not
found). Pages are cached for 7 days in `.cache/`; `--fresh` refetches.

## Being a good guest

- It only uses each wiki's API (`api.php`), one request at a time, with a User-Agent, and caches every page.
- Reports quote one or two sentences with a link. It never copies whole codex entries, pages or book text.

## Desktop app (Windows, needs Claude Code)

`app\lorecheck_app.py` is a small page on `http://127.0.0.1:4190` (your PC only): search for the game, paste text
or choose a file, press Check. It runs the skill through `claude -p` on your own Claude plan. While it runs, the
page shows the stage (reading, checking claims, writing the report), each wiki lookup as it happens, and the time
so far. Gemini runs also show "claim N of M". Run `app\make-shortcut.ps1` once for a desktop shortcut.

The engine menu offers Auto, opus, sonnet, haiku and gemini. Auto picks a Claude model from how much of your weekly
limit is left. If a Claude run fails, it falls back to Gemini, which needs `GEMINI_API_KEY` set (Gemini's free tier
works). The job page says which engine ran and why.

The Gemini engine re-runs `verify` on every quote in code, so every quote it shows is really on the page. Its
judgment is weaker than Claude's, though. On the 8-line Javik test (5 claims, about 3 minutes, 48 calls on the free
tier), it confirmed "he isn't angry" from the wrong sentence. Use it as a rough pass, not the final word.

## Tests

```
py -m unittest discover tests -v
```

They run offline from saved wiki pages in `tests/fixtures/`. Those pages, and the short quotes in reports, come from
the [Mass Effect Wiki](https://masseffect.fandom.com) on Fandom, under
[CC BY-SA](https://www.fandom.com/licensing); credit goes to the wiki's contributors.

## License

The code is MIT (see [LICENSE](LICENSE)). The wiki text in `tests/fixtures/` and the quotes in reports are not
covered by it: they stay CC BY-SA, as above.
