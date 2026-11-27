---
name: lore-check
description: Fact-check a video game lore script, or anyone's lore claims, against the game's own wiki, claim by claim, with quotes that code has verified are really on the source page. Also writes a research brief on a lore topic from the wiki, every fact backed by a verified quote. Use when the user says "lore check", "fact-check this script", "verify this lore", "is this video accurate", pastes a YouTube lore video link to check, or says "lore brief", "research <topic>", "what does the wiki say about".
---

# Lore check

You check lore claims against the game's wiki and write a report. For each claim, the verdict is **confirmed**,
**contradicted**, **couldn't verify** or **quote real, context different**, with a short quote and a link.

The point of this tool is that nobody has to trust you. **Never use your own memory of the game.** Every verdict
rests on a quote that `lorecheck.py verify` has checked against the real page. If you remember a fact but can't find
it on a page, the verdict is couldn't verify.

## The tool

`lorecheck.py` sits in the same folder as this SKILL.md. Call it by its full path, from the Bash tool:
`py "<this skill's folder>/lorecheck.py" <command> ...`. Below, `LC` stands for that whole prefix. Wrap arguments in
single quotes, so an exact-phrase search keeps its inner double quotes: `'"releasing control of this form"'`.

| Command | What it gives you |
|---|---|
| `LC games` | the known games and their wikis |
| `LC read <file-or-YouTube-URL>` | the text with line numbers |
| `LC search <game> '<terms>'` | top page titles and snippets. Put a phrase in double quotes for an exact-phrase search |
| `LC page <game> '<title>' --grep '<words>'` | only the sentences containing every word, each with `section`, `tier`, `hedged`, and the sentences `before` and `after` it |
| `LC page <game> '<title>'` | the whole page (big; prefer `--grep`) |
| `LC subpages <game> '<title>'` | a page's subpages, such as `Harbinger (Collector)/Battle Quotes` |
| `LC dialogue <game>` | every dialogue page on the wiki (in-game tier) |
| `LC tier <game> '<title>' '<section>'` | `in-game`, `book`, `wiki` or `speculation` |
| `LC verify <game> '<title>' '<quote>'` | **the guardrail.** Exit 0 = exact, 2 = near (and `match` is the real wording), 1 = not on the page |

Add `--fresh` to skip the 7-day cache. Exit 3 means the wiki or the file failed: say so and stop, don't guess.

## Steps

1. **Game.** Work out the game from the text or the user, and run `LC games`. If the game is missing, offer to add it
   to `games.json` from a wiki URL (a MediaWiki site with `/api.php`); don't check without it.
2. **Claims.** Run `LC read` on the input. Split it into numbered factual claims, each with its line numbers. Skip
   opinion, jokes, stage directions, recaps and gameplay talk ("you killed hundreds of them"), and list what you
   skipped. A sentence often holds two claims (who did it, and how they reacted): split those.
   **Every factual claim gets checked.** "Not checked" is only for the skip types above, never for running out of
   time or searches. A long script takes many tool calls; that's expected. Work down the list in order and don't
   write the report until every claim has a verdict.
3. **Search.** At most **3 searches per claim** (each claim gets its own 3; `page --grep`, `subpages` and `verify`
   don't count as searches). Read the best one or two pages with `--grep` (2-4 distinctive words, not the whole
   claim). If a search misses, try other words: a character's name, the place, the mission. One page often covers
   many claims, so `--grep` pages you've already used before searching again. Mission pages (an event's mission
   name) usually hold what happens in a scene.
   - **Dialogue is checked on dialogue pages.** This covers anything a character says: in quotes, or reported
     ("she says it's...", "he tells them..."). A wiki article that mentions or paraphrases the line (`states that
     he is "leaving"`) is not the source and can't confirm it. Always take the route below, even when an article
     already seemed to match. Only if no dialogue page or codex has the line can the article count, and then the
     verdict covers the event, not the wording.
   - The route: first an exact-phrase search on
     the words as the script has them; then `LC subpages` of the speaker (try the speaker's page title and its
     variants, like `Harbinger (Collector)`); then `LC dialogue` and the speaker's dialogue page. No exact-phrase hit
     is a clue, not an answer: `verify` the script's wording against the speaker's dialogue pages, because a near
     match gives you the real wording.
   - Always `verify` **the script's own wording** of a line, not the page's wording that you found. If it comes back
     near (exit 2), the script misquotes: that's a near-miss with the real wording in Wording notes, even when the
     line itself is real.
4. **Verdict.** Only with a quote you ran through `LC verify`:
   - exit 0: you may use it for **confirmed** or **contradicted**.
   - exit 2: report it as a **near-miss** and give the page's real wording (`match`). It still counts as finding the
     source, with the wording difference noted. If `negation_differs` is true, the page says the **opposite**
     (one side has "not", "never" or "wasn't"): that can never confirm the claim.
   - exit 1: you can't use that quote. Find another, or the verdict is **couldn't verify**.
   - **Before you confirm, read the hit's `before` and `after` sentences.** The sentence next to the one you quote
     often holds the reaction or the "at first ... but" that changes the meaning.
   - **contradicted** means the page says something that can't be true at the same time as the claim. Check what
     the claim says happened, and also how someone reacted or felt: "she wasn't surprised" is contradicted by a
     page saying she was "shocked at first", even though the rest of the scene matches.
   - A claim that something **didn't** happen ("he isn't...", "she never...") can't be confirmed by a page that's
     silent on it, or by a sentence about what happened next. Grep the page for the opposite (the feeling or act
     the script denies) before you give a verdict.
   - **quote real, context different** means the quote verifies, but the page puts it in a different moment than
     the script does. For every dialogue line, read where the page says it's spoken (the page's intro and the
     section heading, such as random combat barks, a codex entry or a specific mission) and compare that with the
     scene the script puts it in. If they differ (for example, a line from a merchant's idle chatter that the
     script places in a boss fight), the verdict is quote real, context different, not confirmed. A line can be both
     a near-miss and context different: report both.
   - Label every verdict with its tier from the `verify` result: **in-game** (codex, dialogue pages), **book**,
     **wiki** or **speculation**. Book-only facts are "book canon", never "game canon".
   - A **speculation** tier passage, or a sentence with `hedged: true` ("suggesting", "it is believed"), can never
     confirm anything. It can only add "fan theory, not canon" to a claim.
5. **Report.** Write it next to the input as `lore-check-<YYYY-MM-DD>.md` (today's date; add `-2`, `-3` if that file
   exists). For pasted text, write it in `reports/`. Layout:

   ```
   # Lore check: <input name>, <date>
   One line on what was checked against which wiki.

   ## Needs your call (N)
   | Line | Script says | Source says | Verdict | Tier | Link | Suggested fix |

   ## Wording notes
   - Line N: near-misses and small precision fixes (not wrong).

   ## Confirmed (N)
   | Line | Claim | Quote | Tier | Link |

   ## Not checked
   - Line N: what was skipped and why.

   ## Footage
   | Line | What to show | Game | Where in the game | Source |

   <N> confirmed, <N> contradicted, <N> context, <N> unverified
   ```

   **Footage** is a shot list for the video's editor: one row per confirmed claim that shows something on screen
   (a scene, a place, a character, a fight), in script order. "Game" and "Where in the game" (mission, location,
   codex entry) come only from the pages you read: the mission page, the section heading (such as "Mass Effect 2"),
   or the sentence itself. If no page you read says where it happens, write "not on the pages read". Never fill it
   from memory. "Source" is the same `[Page title](url)` link as the claim.

   "Needs your call" holds every contradicted, quote real context different and couldn't verify claim. Links are the
   `url` from `verify`, written as `[Page title](url)`. Quotes stay short: one or two sentences, never whole codex
   entries or book passages. Then print the one-line summary.
6. **Never edit the script or the input file.** Offer the suggested fixes and wait for a yes.

## Research mode: a lore brief

When asked for a brief or research on a topic ("lore brief: the fall of Thessia"), you write a fact sheet to write a
script from, instead of checking one. The same rules hold: **no memory, every fact rests on a quote that `LC verify`
passed (exit 0)**, and every fact carries its tier and link.

1. **Game**, as in step 1 above.
2. **Find the pages.** Search the topic, its main characters, places and missions (at most **12 searches** in all).
   Pick the 3 to 8 pages that matter most and read them with `--grep` on the topic's key words. **Always** run
   `LC dialogue` too and grep the dialogue pages of the topic's 1 or 2 main characters, so "Lines worth quoting"
   has spoken lines whenever the wiki has them; look at their `subpages` as well.
3. **Collect facts.** Take 15 to 40 facts, each one sentence in your own words plus a short quote that `verify`
   passed. Use exit 0 quotes only; drop any fact whose quote won't verify. Read `before` and `after` so a fact isn't
   torn out of its context. Hedged or speculation-tier sentences go only under Fan theories, never under Facts.
4. **Write the brief** to `reports/lore-brief-<topic-slug>-<YYYY-MM-DD>.md` (add `-2`, `-3` if that file exists):

   ```
   # Lore brief: <topic>, <date>
   One line on which wiki and how many pages were read.

   ## Summary
   A short paragraph, built only from the facts below.

   ## Facts
   | # | Fact | Quote | Tier | Link |

   ## Timeline
   - <when>: <what happened> (fact #N). Only when the facts give an order or dates.

   ## Lines worth quoting
   | Speaker | Line | Where | Link |   (dialogue or codex text that verified, in-game tier only)

   ## Fan theories and open questions
   - What the wiki hedges or puts under Speculation/Trivia, labelled "fan theory, not canon".

   ## Where the wiki disagrees with itself
   - Two pages that say different things, both quoted. Leave the section out if there are none.

   ## Shorts ideas
   | # | Hook (spoken, 15 words or fewer) | Fact # | Why it works |

   ## Footage
   | Fact # | What to show | Game | Where in the game | Source |

   ## Pages read
   - [Title](url) for every page used.
   ```

   **Shorts ideas**: the 5 facts from the table that would surprise a fan most (a little-known codex detail, a
   reversal, a number), each with a hook line a narrator would open a 30-60 second Short with. The hook may only
   say what its fact's quote says: no extra detail, no "the real reason", no speculation sold as fact.
   **Footage**: what to capture for each fact that can be shown, with Game and Where in the game taken only from the
   pages you read ("not on the pages read" otherwise; never from memory).

   Book-only facts say "book canon" in the Fact column. Quotes stay short: one or two sentences, never whole codex
   entries or book passages. Count the rows of the Facts table before writing the header line: the numbers in
   it must match the tables. Then print one line: how many facts, how many pages.
