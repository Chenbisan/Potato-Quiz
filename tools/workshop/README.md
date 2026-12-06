# Question workshop

Reusable pipeline for adding questions in waves without repeats or wasted searching. First used for wave 1
(December 2026: Internet Culture, Mythology & Folklore, Space, Sports, about 6,900 questions, 0.6% dropped at
fact-check and 9.8% fixed). Work happens in a wave folder outside the repo (`work/wave<N>/`); only these tools,
the briefs and `coverage.json` live here.

## Steps
1. **Plan.** Pick families and categories (`families.json` in the wave folder). Read `coverage.json` with
   `coverage.py show --cat <cat>` first: skip exhausted topics, go light on thin ones, and reopen time-sensitive
   ones only after their recheck date. Planners follow `PLAN_BRIEF.md` and write `plan_<family>.json` (one slice
   per writer, with topics). `mkjobs.py <wave>` builds `jobs.json`.
2. **Checker server.** `uv run tools/workshop/qserver.py --port 8790 --pool <wave>/pool.json` holds the embedding
   models and bank in memory so many writers can check at once (`tools/dupes.py` rules).
3. **Write, facts first.** Writers follow `WRITE_BRIEF.md` and `LESSONS.md`: list facts, check them
   (`check.py <wave> <slice> --facts`), then write full questions and check again (`check.py <wave> <slice>`).
   Every check is logged to `<wave>/attempts.jsonl`. Run about 10 writers at once: web search is shared.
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
