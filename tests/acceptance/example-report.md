# Lore check: 2026-11-26-1704-sample-script.md, 2026-11-26
Checked against the Mass Effect wiki (masseffect.fandom.com). Every quote below was run through `lorecheck.py verify`.

## Needs your call (4)
| Line | Script says | Source says | Verdict | Tier | Link | Suggested fix |
|---|---|---|---|---|---|---|
| 17 | Garrus "never worked for C-Sec. He hunted Saren on his own from day one." | "Garrus Vakarian is a turian, formerly part of C-Sec's Investigation Division." Also: "he is leaving C-Sec", after which "he is determined to take Saren down." | contradicted | wiki | [Garrus Vakarian](https://masseffect.fandom.com/wiki/Garrus_Vakarian) | "Garrus was a C-Sec investigator who quit in frustration and went after Saren on his own." |
| 21 | The Normandy SR-1 "was a joint project between humans and the asari." | "co-developed by the Alliance and the Turian Hierarchy" | contradicted | wiki | [SSV Normandy](https://masseffect.fandom.com/wiki/SSV_Normandy) | Change "asari" to "turians." |
| 31 | Garrus, on joining the crew, says: "...no rules to get in the way? I'd say that beats C-Sec." | The line is real and is Garrus's, but the wiki words it "no regulations." I found no dialogue page for it and no page that says when he says it. | couldn't verify (where he says it) | wiki | [Garrus Vakarian](https://masseffect.fandom.com/wiki/Garrus_Vakarian) | Use "no regulations." Check in-game that he says it on joining the crew before keeping "When Garrus joins the crew." |
| 33 | "Some fans think Sovereign was the very first Reaper ever built." | The wiki says Harbinger was "the very first true Reaper." It doesn't mention this fan theory. | contradicted (fan theory, not canon) | wiki | [Reaper](https://masseffect.fandom.com/wiki/Reaper) | Say it's a fan theory the wiki contradicts, or cut it. |

## Wording notes
- Line 31: near-miss. The wiki has "no regulations to get in the way," and the script has "no rules." Everything else matches.
- Line 29: the wiki says the Citadel is "actually an *inactive* mass relay leading to dark space," built as a trap. "Giant mass relay" is fine, but "inactive" is the precise word.
- Line 5: the wiki doesn't say the ship was above the colony, only that geth under Saren attacked it. That part is covered under Line 7.

## Confirmed (9)
| Line | Claim | Quote | Tier | Link |
|---|---|---|---|---|
| 5 | Eden Prime, 2183, attacked by geth and Saren | "In 2183, Eden Prime was attacked by a geth force led by the rogue Spectre Saren Arterius." | wiki | [Eden Prime](https://masseffect.fandom.com/wiki/Eden_Prime) |
| 7 | The ship was two kilometers long | "At two kilometers long, its spinal-mounted main gun" | wiki | [Sovereign](https://masseffect.fandom.com/wiki/Sovereign) |
| 9 | It was a Reaper | "A vanguard of the Reapers left behind to instigate their eventual return" | wiki | [Sovereign](https://masseffect.fandom.com/wiki/Sovereign) |
| 13 | Saren was a turian Spectre | "longest serving turian member of the Spectres," | wiki | [Saren Arterius](https://masseffect.fandom.com/wiki/Saren_Arterius) |
| 15 | Saren met Nihlus, a Spectre and old friend, and shot him dead | "even murdering his old friend and fellow Spectre, Nihlus Kryik." / "Saren shoots him in the back of the head." | wiki | [Saren Arterius](https://masseffect.fandom.com/wiki/Saren_Arterius), [Nihlus Kryik](https://masseffect.fandom.com/wiki/Nihlus_Kryik) |
| 23 | The stealth system stores heat instead of radiating it | "temporarily "store" this heat in lithium heat sinks" | wiki | [SSV Normandy](https://masseffect.fandom.com/wiki/SSV_Normandy) |
| 27 | Reapers return every fifty thousand years | "dormant for fifty thousand years at a time, before returning to the galaxy." | wiki | [Reaper](https://masseffect.fandom.com/wiki/Reaper) |
| 29 | The Citadel is a mass relay built to bring the Reapers back | "The station is actually an inactive mass relay leading to dark space," / "It, and the mass relays, are the creations of the Reapers," | wiki | [Citadel](https://masseffect.fandom.com/wiki/Citadel) |
| 37 | Sovereign was destroyed at the Battle of the Citadel by a shot from the Normandy | "Sovereign is finally destroyed by a fatal shot from the Normandy," | wiki | [Sovereign](https://masseffect.fandom.com/wiki/Sovereign) |

## Not checked
- Lines 1, 3, 11, 19, 25, 35: title and headings.
- Line 7 ("Nobody on that colony knew what it really was"): narration, not a lore fact.

9 confirmed, 3 contradicted, 0 context, 1 unverified
