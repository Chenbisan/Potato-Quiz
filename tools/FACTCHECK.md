# Potato Quiz: check the facts in trivia questions

Players trust the answers, so every question needs a right answer, wrong answers that really are wrong, and wording that still holds today. Your job is to check each question in your batch.

Your prompt gives you a batch number N. Read **every line** of `facts-work/facts_N.jsonl`. Each line has the question's `id`, category, difficulty, the question `q`, the answer `a`, the `wrong` answers, and:
- `state`: `never` (never checked), `changed` (edited since it was last checked) or `expired` (time-sensitive and due again).
- `volatile`: true when the wording suggests the answer can change ("current", "latest", "most-viewed", records). Check those against the latest information you can find.

## What to check

1. **The answer is right**, and it's the answer most sources give. If sources disagree, say so.
2. **No wrong answer is also right.** A "wrong" option that's arguably correct makes the question unfair.
3. **The wording still holds.** "The current champion", "the newest phone" or "the record" may have changed. If the fact is tied to a date, prefer wording that names the year ("Who won in 2024?") so it never goes out of date.
4. **Nothing is ambiguous or misleading**, such as a nickname shared by two people, or a question whose answer depends on the country.

Use web search for anything you aren't sure of. Don't guess.

## Output

Write `facts-work/verdicts_N.jsonl` with **one line per question**, in the same order:

```
{"id": "...", "verdict": "ok"}
{"id": "...", "verdict": "ok", "volatile": false}
{"id": "...", "verdict": "fix", "fix": {"a": "New answer"}, "note": "source: ...; the record changed in 2025"}
{"id": "...", "verdict": "fix", "fix": {"q": "Who won the 2024 title?", "wrong": ["A", "B", "C", "D", "E"]}, "note": "..."}
{"id": "...", "verdict": "unsure", "note": "sources disagree: ..."}
{"id": "...", "verdict": "remove", "note": "no longer true and can't be reworded"}
```

- **ok:** correct as it is. Add `"volatile": true` or `false` only to correct the time-sensitive guess.
- **fix:** give only the fields that change (`q`, `a`, `wrong`). Keep the question's style and difficulty, keep `wrong` at 5 answers, and add a note with your source.
- **unsure** and **remove** go to a person. Explain why in the note.

Run `python3 tools/facts.py validate N` until it reports 0 problems. Create only files with `_N` in their name.

## Final reply (short)

- Counts of each verdict.
- The fixes worth a second look.
