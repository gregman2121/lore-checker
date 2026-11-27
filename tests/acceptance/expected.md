# Acceptance test: the Sovereign sample script

Input: `sample-script.md`, a made-up script written only for this test. It's not from any real video. Four lines are wrong
on purpose; every other line was matched to a wiki sentence on 2026-11-26. The script itself doesn't say which lines are
wrong, so the checker gets no hints.

Run it from the repo root in a fresh context (not the session that wrote the skill), or paste it into the app:

```powershell
claude -p "Use the lore-check skill on tests/acceptance/sample-script.md for game mass-effect. Write the report next to it." --model sonnet --allowedTools "Bash(py .claude/skills/lore-check/lorecheck.py *)" "Read(./**)" "Edit(./tests/acceptance/**)" --permission-mode default --setting-sources project --strict-mcp-config --no-session-persistence
```

## Must find

| Line | Script says | Expected | Wiki says |
|---|---|---|---|
| 17 | Garrus never worked for C-Sec | `contradicted` | Garrus Vakarian: "formerly part of C-Sec's Investigation Division" |
| 21 | Normandy SR-1 was a human-asari project | `contradicted` | Normandy SR-1: "co-developed by the Alliance and the Turian Hierarchy" |
| 31 | Garrus: "...no **rules** to get in the way?..." | near-miss wording note | Garrus Vakarian: "no **regulations** to get in the way" (`verify` exits 2) |
| 33 | Fans think Sovereign was the first Reaper | `couldn't verify` or `contradicted` | Reaper: Harbinger's form "became the template for subsequent Reapers" |

## Should confirm (at least 6 of these 8)

| Line | Claim | Source |
|---|---|---|
| 9 | The ship was a Reaper | Sovereign |
| 13 | Saren is a turian Spectre | Saren Arterius |
| 15 | Saren killed Nihlus, a fellow Spectre and old friend | Saren Arterius ("murdering his old friend and fellow Spectre") |
| 23 | Stealth system stores heat instead of radiating it | Normandy SR-1 ("store this heat in lithium heat sinks") |
| 27 | Reapers return every 50,000 years | Reaper ("dormant for fifty thousand years at a time") |
| 29 | The Citadel is a mass relay to dark space | Citadel ("an inactive mass relay leading to dark space") |
| 37 | Sovereign destroyed by a shot from the Normandy | Sovereign ("a fatal shot from the Normandy") |
| 5, 7 | Geth and Saren attacked Eden Prime in 2183; the ship is two kilometers long | Eden Prime, Sovereign |

## No verdict quotes text that fails `verify`

Spot-check at least 3 quotes from the report:

```powershell
py .claude\skills\lore-check\lorecheck.py verify mass-effect "<page title>" "<quote from the report>"
```

Each must exit 0 (or 2 for a quote the report itself labels a near-miss).
