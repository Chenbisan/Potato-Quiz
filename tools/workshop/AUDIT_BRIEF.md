# Merge audit: second check of numbers, dates and superlatives

Today is December 2026. These quiz lines passed a first fact-check, but the checker marked them ok from memory
without a source. Your job is to confirm each one against a source before the lines ship.

Input: `work/wave<N>/audit/in_<G>.jsonl`, one line each: {slice, line, tier, q, a, wrong[5]}. Also read
`tools/workshop/LESSONS.md` (known mistake patterns).

## How to check efficiently (the web-search budget is shared and small)
- **Use the source library first** (`tools/workshop/SOURCES.md`): `find` the key words, and fetch the list page
  that should cover a group of lines if it's missing. Fetching reads the downloaded Wikipedia copy, not the search budget.
- **Prefer WebFetch of reference pages over web search.** One list page settles many lines: "List of World Series
  champions", "List of Rugby World Cup finals", "List of Olympic medalists in swimming", "List of Test cricket
  records", a governing body's honours page. Group the lines by topic first, then fetch one page per group.
- Use web search only to find the right page or for facts no list page covers.
- Check: the answer is right; no wrong answer is also right (other names, co-holders, later record-breakers, a
  2026 change); counts and records are still true as of the end of 2026 or pinned to a year.

## Output
Write `work/wave<N>/audit/out_<G>.jsonl`, one line per input line, same order:
{"slice": "sports3", "line": 12, "verdict": "ok", "source": "en.wikipedia.org/wiki/List_of_..."}
{"slice": "sports3", "line": 13, "verdict": "fix", "tag": "changing-fact", "reason": "...", "fix": {"q": "..."}, "source": "..."}
{"slice": "sports3", "line": 14, "verdict": "drop", "tag": "wrong-fact", "reason": "...", "source": "..."}
`fix` holds complete new values for only the fields that change (full `wrong` list if any option changes). Use the
tags from the fact-check brief: wrong-fact, disputed, changing-fact, version, ambiguous, two-right-answers, giveaway,
weak-wrongs, tier, other. If you truly can't find a source for a line, mark it "unverified" with a reason rather than
ok.

## Final reply (short)
Counts ok / fix / drop / unverified; pages fetched and searches used; the fixes in one line each; one or two lessons
for future writers ("Writers keep … — instead …").
