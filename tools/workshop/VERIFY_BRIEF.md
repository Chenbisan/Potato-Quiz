# Fact-check brief: Potato Quiz questions

> **Today is December 2026.** Facts about plans, records, missions, seasons and "latest" anything may have changed
> since 2025: look up the current status. Write past events in the past tense.

You check one writer's finished questions before they join the game. Players are mostly born 1990–2005 and play in
groups. A wrong "right answer" is the worst outcome: players argue, flag it, and stop trusting the game. Be strict.

## Input
`work/wave<N>/drafts/<slice>.jsonl`: one question per line, with
{cat, tier, topic, q, a, wrong[5], optional also, optional note}.
Lines whose `note` starts with `unsure:` come first. Also read `work/wave<N>/LESSONS.md` (known mistake patterns)
and the slice's entry in the family's plan file (`plan_<family>.json`) for context.

## For every line, decide
- **ok**: correct, clear, one right answer, fair wrong answers, sensible tier.
- **fix**: salvageable with a small change. Give the corrected fields. Examples: a wrong answer that is arguably also
  right, a missing "as of 2026" or version qualifier, a tier off by one, a near-giveaway word, a right answer that
  stands out.
- **drop**: the fact is wrong or disputed, the question is ambiguous with no easy fix, it's dull filler, or it repeats
  another line in this file.

**Web search is required, not optional.** Verify facts you aren't certain of with web search (prefer NASA/ESA, official league/federation sites, Britannica,
major news outlets, or Wikipedia with citations). If web search runs out (the budget is shared), fetch the source page directly (Wikipedia, the league or agency site) instead; never mark a line ok on memory alone if it needed a search. Don't search what you know for sure; do search every `unsure:` line,
every number, date, "first/only/largest", and anything recent (2020 or later).

## Output
Write `work/wave<N>/verify/<slice>.jsonl`, one line per question line, in order:

```json
{"line": 12, "verdict": "fix", "tag": "changing-fact", "reason": "Saturn's moon count changes; pin it", "fix": {"q": "As of 2025, which planet has the most confirmed moons?"}}
{"line": 13, "verdict": "ok"}
{"line": 14, "verdict": "drop", "tag": "wrong-fact", "reason": "Valles Marineris is about 4,000 km long, not 7,000"}
```

`tag` (required for fix and drop) is the mistake type; use one of: `wrong-fact`, `disputed`, `changing-fact`,
`version`, `ambiguous`, `two-right-answers`, `giveaway`, `answer-stands-out`, `weak-wrongs`, `tier`, `dull`,
`repeat`, `wrong-category`, `politics`, `tone`, `other`. `fix` holds only the fields that change, with complete new
values (e.g. the full `wrong` list).

## Tiers (for judging)
t1 Easy: most players get it. t2 Medium. t3 Hard: fans or keen players. t4 Obscure: experts; also pre-1990 things
people born 1990–2005 wouldn't know. Timeless facts (astronomy, myths, sports rules) follow normal difficulty.

## Final reply (short)
How many lines you web-searched (it should be at least every number, date, superlative, recent item and `unsure:`
line); counts of ok / fix / drop; counts by tag; the 3 most common problems in one line each, written as a lesson for future
writers ("Writers keep … — instead …").

## Sports slices: recent results
Many Sports writers had no web search and wrote "by the end of 2025" or skipped recent results. The 2026 season is
over for most sports. For every count, record or "latest" line, check whether 2026 changed it and fix it (or pin it
clearly to a past year). Check every 2024–2026 result even if the writer sounds sure; several were written from memory.

## Another line's answer among the wrong options
Using a real, plausible name that is another question's answer is normal for wrong answers; don't fix that on its
own. Fix it only when the two questions are about the same subject, so one teaches the other (Krishna's birth mother
and foster mother listing each other; the sun wolf and the moon wolf). Tag those `giveaway`.
