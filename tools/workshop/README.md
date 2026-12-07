# Question workshop

Reusable pipeline for adding questions in waves without repeats or wasted searching. First used for wave 1
(December 2026: Internet Culture, Mythology & Folklore, Space, Sports, about 6,900 questions, 0.6% dropped at
fact-check and 9.8% fixed). Work happens in a wave folder outside the repo (`work/wave<N>/`); only these tools,
the briefs and `coverage.json` live here.

## Steps
0. **Source library.** `sources.py` keeps a searchable local copy of Wikipedia pages in `work/sources/`, so writers
   and checkers look facts up on disk instead of using the shared web-search budget (`SOURCES.md` says how). Seed it
   per family from a few hub pages and their linked "List of …" pages (`sources.py links "<hub>" --match "^List of"`,
   filter, then `fetch-list`). Agents fetch more as they go; pages come from the downloaded Wikipedia copy (`setup_dump.py` sets one up on a new machine).
1. **Plan.** Pick families and categories (`families.json` in the wave folder). Read `coverage.json` with
   `coverage.py show --cat <cat>` first: skip exhausted topics, go light on thin ones, and reopen time-sensitive
   ones only after their recheck date. Planners follow `PLAN_BRIEF.md` and write `plan_<family>.json` (one slice
   per writer, with topics and the source pages that cover them, fetched into the library). `mkjobs.py <wave>` builds `jobs.json`.
2. **Checker server.** `uv run tools/workshop/qserver.py --port 8790 --pool <wave>/pool.json` holds the embedding
   models and bank in memory so many writers can check at once (`tools/dupes.py` rules).
   It logs every check to `attempts.jsonl` beside the pool file, so start it with the pool of the wave being written
   (never test against a finished wave's server: the test checks land in that wave's log).
3. **Write, facts first.** Writers follow `WRITE_BRIEF.md` and `LESSONS.md`: list facts, check them
   (`check.py <wave> <slice> --facts`), then write full questions and check again (`check.py <wave> <slice>`).
   Every check is logged to `<wave>/attempts.jsonl`. The check also warns about SISTER lines (`sisters.py`) and ODD
   answers that stand out from their options (`pools.py`); `pools.py like "<answer>"` suggests wrong answers from the
   bank. Run about 10 writers at once (`AGENTS.md`: which model for which job, and why 10).
4. **Fact-check.** One checker per slice with `VERIFY_BRIEF.md` writes `<wave>/verify/<slice>.jsonl`.
   `crossans.py <wave>` lists wrong answers that are another line's answer (giveaways between sister lines).
5. **Audit.** Lines with numbers, dates or superlatives that a checker passed without a source get a second check
   (`AUDIT_BRIEF.md`, results in `<wave>/audit/out_*.jsonl`).
6. **Apply.** `apply_verify.py <wave> [--drop slice:line …]` applies verdicts and audit results, writes
   `<wave>/final/`, and prints fix and drop rates by family.
7. **Sort existing questions** into any new categories (`SORT_BRIEF.md`, results in `<wave>/sort/out_*.jsonl`).
8. **Build.** `build_bank.py <wave> questions.json <version>` adds the new questions with ids and `since`, applies
   the sort, and writes `<wave>/final/ids.tsv`. Then `tools/dupes.py scan` on the merged bank.
9. **Ledger.** `coverage.py add <wave> --wave N --date YYYY-MM-DD` records every searched topic with its bounce rate,
   status and shipped question ids. `exhaust.py <wave>` shows the same by topic or category for one wave.
10. **Learn.** Add each new mistake pattern from fact-check and audit reports to `LESSONS.md`.

**Between waves: player data.** `feedback.py flags` turns open 🚩 flag issues into a fact-check job (close each issue
once fixed). `feedback.py tiers <exports>` compares right-answer rates from analytics exports with each tier.

Tests: `for t in tools/workshop/test_*.py; do python3 $t; done` (offline).
