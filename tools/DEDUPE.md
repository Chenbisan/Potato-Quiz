# Potato Quiz: decide which near-duplicate questions to remove

The trivia bank has pairs of questions that may ask the same thing. In a game, seeing both is boring, and one can hand over the other's answer. `tools/dupes.py scan` has already decided the obvious pairs; the ones left need a person's judgment. Your job is to decide each of them.

Your prompt gives you a batch number N. Read **every line** of `dedupe-work/pairs_N.jsonl`.
- Each line has two questions, `a` and `b`, each with an id, its categories (`cat` plus any `also`), a difficulty and the question with its answer.
- `score` is how similar a local language model found the two. `kind` says how their answers relate: `same_answer`, `mirror` (each names the other's answer), `oneway` (one names the other's answer) or `other`. **Expect many pairs to be keep_both**: same topic or same answer is not enough.
- `flag` says what's new: `new_vs_checked` (one question is new and the other was already checked: if they're duplicates, drop the new one unless it's clearly better), `both_new`, `both_checked`, or `changed_since_decided` (decided before, but one question has been edited since).
- Pairs that share a question sit next to each other. Decide them together, and don't keep a question in one pair that you drop in another.

## The rule

Drop one question when **both test the same fact**, so that knowing one answers the other:
- The same question, reworded.
- The same fact asked from the other side, such as "Who played Terence Fletcher in Whiplash?" (J.K. Simmons) and "What is J.K. Simmons's character in Whiplash called?" (Terence Fletcher).

**Keep both** when they test different facts:
- Same person, different roles: Mandy Patinkin in The Princess Bride, and his Criminal Minds role.
- Same topic, different detail: Blue Lock's sport, and Blue Lock's striker position.
- Same answer, unrelated questions.
- One question names the other's answer while asking about something else: "Which store did Rachel work at before Ralph Lauren?" and "Which company does Rachel work for from season 5?". In a bank this size they rarely meet, and each teaches something.

When you drop one, **keep the better question**: clearer wording, a more precise answer, and a better-fitting category. The kept question automatically gains the dropped one's categories, up to 3.

## Output

Write `dedupe-work/decisions_N.jsonl` with **one line for every pair**, in the same order:

```
{"a": "<id a>", "b": "<id b>", "decision": "keep_both"}
{"a": "<id a>", "b": "<id b>", "decision": "drop", "drop": "<id to remove>", "note": "same fact: actor ↔ role"}
```

Run `uv run tools/dupes.py validate N` until it reports 0 problems. Create only files with `_N` in their name, and keep any notes in `dedupe-work/notes_N/`.

## Final reply (short)

- How many pairs you dropped and how many you kept.
- Any pairs you weren't sure about.
