# Duplicate tool: ideas for later

Upgrades to `tools/dupes.py` that were agreed but are not built yet, each with the reason it waits and what should
trigger it. Move an item out of this file when it's done.

## Waiting for a trigger

### Faster search for a much bigger bank
- **What:** a nearest-neighbour index (hnswlib or faiss) instead of comparing every question with every other one.
- **Why it waits:** at 51,000 questions a scan of new questions takes seconds, and the index adds a package and a
  second cache to keep in step.
- **Trigger:** the bank reaches about 100,000 questions, or `scan --all` takes over ~5 minutes before reranking.
- **Where:** `neighbours()` in tools/dupes.py; keep its output (i, j, score) the same so nothing else changes.

### A "Duplicate" reason for 🚩 flags
- **What:** a 🔁 Repeat button next to Wrong answer, Confusing, and the others, so players can report repeats directly.
  `dupes.py flags` would then read the reason instead of guessing from the note's words.
- **Why it waits:** the Supabase table only accepts the six current reasons. Adding one needs SQL run in the Supabase
  dashboard (by you; the secret key stays out of this repo), plus `FLAG_REASONS` in index.html, `REASONS` in
  .github/scripts/question-flags.mjs and a release. Pick an emoji from Emoji 11 (2018) or earlier.
- **Trigger:** when we next touch the flag screen, or if players start mentioning repeats in notes.
- **SQL (for tools/supabase-flags.sql):** drop and re-add the `reason` check with `'repeat'` added to the list.

### Retrain and widen the learned rules
- **What:** run `uv run tools/dupes.py learn` after every review round; once there are about 5,000 labels, compare
  gradient boosting with today's logistic regression (they tied at 1,800 labels: 27% vs 28% to review).
- **Trigger:** each round (retrain); 5,000 labels (compare models).

### Answer groups that understand synonyms
- **What:** answer groups match normalized answers exactly, so "ALS" and "Lou Gehrig's disease" or "USA" and
  "United States" form separate groups. A small alias list, or grouping answers whose own vectors are very close,
  would join them.
- **Why it waits:** the exact groups already lift what a new-question scan finds from 80% to 88%, and loose
  groups would add many unrelated pairs.
- **Trigger:** a review round where several missed duplicates turn out to be synonym answers.

### A faster reranker
- **What:** the reranker (bge-reranker-v2-m3, ~0.6 GB) takes a few minutes per thousand pairs on this Mac. A full
  `scan --all` with answer groups can meet ~6,000 pairs. A smaller cross-encoder, or scoring only one order
  of each pair, would make full scans quicker.
- **Trigger:** if full scans become routine rather than a once-in-a-while job. Re-run `learn` and `eval` after any swap.
