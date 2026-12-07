# Which model, how many at once

Quality is the point of every wave, so jobs that decide what a player reads get the strongest model. Cheaper models
take the jobs with a clear right answer that a later step checks anyway. Scripts do everything mechanical: no agent
should be counting, formatting or matching strings.

| Job | Brief | Model | At once | Why |
|---|---|---|---|---|
| Plan a family | `PLAN_BRIEF.md` | opus | 1 per family | Picks topics, tiers and source pages; mistakes here multiply. |
| Seed the source library | `SOURCES.md` | sonnet | 1–3 | Picks hub and list pages; the tool does the fetching. |
| Write a slice | `WRITE_BRIEF.md` | opus | about 10 | Facts, wording and fair wrong answers are the product. |
| Fact-check a slice | `VERIFY_BRIEF.md` | opus | about 10 | The quality gate; catches about 1 in 10 lines. |
| Audit unsourced numbers | `AUDIT_BRIEF.md` | opus | 2–4 | Second look at the riskiest lines; small batches. |
| Fix player flags | `VERIFY_BRIEF.md` on `feedback.py flags` output | opus | 1 | Few lines, each a real complaint. |
| Sort existing questions into new categories | `SORT_BRIEF.md` | sonnet | 5–10 | Clear rules; `build_bank.py` and a spot check catch slips. |
| Re-tier or calibrate | (in the job prompt) | sonnet | 2–5 | Judgement against a fixed scale and player data. |
| Validate near-duplicate batches | `tools/DEDUPE.md` | sonnet | 2–5 | Pair-by-pair yes/no; the user reviews the result. |

Haiku isn't used: every agent job above needs judgement, and the mechanical ones are scripts.

## Why about 10 at once
- **Fetches.** The source library reads a downloaded Wikipedia copy, so fetches no longer limit how many agents run.
- **The checker server.** One `qserver.py` holds the models and bank in memory for every writer; wave 1 ran about
  10 writers against it.
- **Web search.** Shared by everyone and still limited (about 200 a turn). With the library it's for the last few
  facts only, but 20+ agents would run it dry again.
- **Review.** A batch of 10 finishes close together, so problems in a brief show up before the next batch repeats them.
  Read the first batch's check logs and fact-check results before starting the second.

Pass the model to the Agent tool (`model: "opus"` or `"sonnet"`). Each agent's prompt names its brief, its slice id
and `export PQ_AGENT=<slice id>`, so library lookups are logged per agent.
