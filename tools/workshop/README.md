# Question workshop

Reusable pipeline for adding questions in waves without repeats or wasted searching. First used for wave 1
(December 2026: Internet Culture, Mythology & Folklore, Space, Sports, about 6,900 questions, 0.6% dropped at
fact-check and 9.8% fixed). Work happens in a wave folder outside the repo (`work/wave<N>/`); only these tools,
the briefs and `coverage.json` live here.

## Setting up a new machine
Every machine writes and checks questions against the same Wikipedia copy (1 December 2026, listed in `dump.json`),
so a page cited on one machine reads the same on another. The copy is too big for git; each machine downloads it once.

**You need:** Python 3.10+, `curl`, [`uv`](https://docs.astral.sh/uv/) (runs the checker server and `tools/dupes.py`
with their own packages), and about **32 GB free disk** for the copy and its title index.

**Folder layout.** Wave folders, the source library and the copy live in a `work/` folder *beside* the repo, never
inside it (GitHub Pages publishes everything committed):
```
<parent>/
  potato-quiz-site/      this repo
  work/dump/             the Wikipedia copy (setup_dump.py)
  work/sources/          the source library (pages pulled from the copy)
  work/wave<N>/          one folder per wave
```

**Steps** (from the repo folder):
1. Download, check and index the copy. It resumes if interrupted, so it's safe to run again:
   ```bash
   python3 tools/workshop/setup_dump.py
   ```
   It installs one Python package (`mwparserfromhell`), downloads about 27 GB (1–2 hours on a fast connection),
   checks each file's SHA-1 against `dump.json`, and builds `titles.db` (a few minutes). To keep the copy elsewhere,
   pass `--dump <folder>` and set `PQ_DUMP=<folder>` for every later command.
2. Check that pages come from the copy:
   ```bash
   python3 tools/workshop/sources.py fetch "Catan"
   ```
   It should print `fetched 1 from the Wikipedia copy of 2026-12-01`.
3. Run the tests (offline, a few seconds):
   ```bash
   for t in tools/workshop/test_*.py; do python3 $t; done
   ```
4. Start a wave with the Steps below. The source library fills itself as agents fetch pages, so a new machine needs
   nothing copied from another one. Waves in progress elsewhere stay on that machine: finish a wave where it started.

**Rules for every machine:**
- Don't add contact details to download or fetch requests (no email or name in the User-Agent).
- Facts newer than the copy are out of scope: write them "as of December 2026" (`SOURCES.md`). `sources.py fetch --live`
  reads Wikipedia's servers instead of the copy; use it only for a page the copy lacks, never for newer news.
- Moving to a newer copy is a decision for everyone: update `dump.json` (date, files, SHA-1s from that copy's
  `dumpstatus.json`) in one commit, then rerun `setup_dump.py` on each machine.
- If Wikimedia no longer offers the 2026-12-01 files, `setup_dump.py` tries the mirrors in `dump.json`; failing those,
  see its `note` (Internet Archive). The SHA-1 check makes any source safe.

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
