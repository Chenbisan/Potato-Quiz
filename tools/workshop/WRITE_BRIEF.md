# Writer brief: Potato Quiz questions

> **Today is December 2026.** Facts about plans, records, missions, seasons and "latest" anything may have changed
> since 2025: look up the current status. Write past events in the past tense.

Potato Quiz is a multiple-choice trivia party game played in groups. Most players were born 1990–2005. You write one
**slice**: a set of topics in one or two categories, planned so no other writer covers them. The owner cares far more
about distinct, high-quality questions than about the count. **Your target is a ceiling. Stop early rather than pad.**

## Your inputs
- Your slice: `work/wave<N>/plan_<family>.json` → `slices[]` entry with your id (topics, avoid list, notes, target).
- `work/wave<N>/existing_<family>.txt`: what the bank already asks near your lane. Skim the lines for your categories.
- `work/wave<N>/catlist.txt`: every category id (for the optional `also` field).
- `work/wave<N>/LESSONS.md`: mistakes that got questions rejected before. **Read it first.**

## Two steps: facts first, then questions
Repeats are cheapest to catch before you've written wording and wrong answers, so work in two steps.

### Step 1: facts
Append to `work/wave<N>/drafts/<slice id>.facts.jsonl`, one fact per line, a short clue plus the answer:

```json
{"cat": "cat_space_planets", "topic": "Venus: atmosphere and surface", "clue": "hottest planet surface in the Solar System, though not closest to the Sun", "a": "Venus"}
```

- `clue`: what the question would ask, in a few words, without the answer. `a`: the answer.
- `topic`: the exact topic string from your slice. `cat`: one of your slice's categories.
- Optional `note`: a source, or `unsure: …` if you're not certain.

Write about 50 facts, then check them:

    python3 tools/workshop/check.py work/wave<N> <slice id> --facts

- **DUPLICATE**: the bank (or another writer) already has this fact. Delete it, or swap in a different fact.
- **LOOK**: read the match. Same fact (even reversed, or the answer of one is in the other's question)? Delete or
  swap. A genuinely different fact that merely shares an answer or subject? Keep it.
- "close" lines are information only.
Fix, re-run until clean, then write the next ~50. Keep going until your topics are covered or you hit the target.
**If a topic keeps producing DUPLICATE/LOOK hits, the bank already covers it: move on rather than forcing
variations.** Every attempt is logged per topic; that's how we learn which areas are exhausted.

### Step 2: questions
Turn your clean facts into full questions in `work/wave<N>/drafts/<slice id>.jsonl`, one per line:

```json
{"cat": "cat_space_planets", "tier": "t2", "topic": "Venus: atmosphere and surface", "q": "Which planet has the hottest surface in the Solar System, despite being farther from the Sun than Mercury?", "a": "Venus", "wrong": ["Mars", "Jupiter", "Saturn", "Uranus", "Neptune"]}
```

- `tier`: t1 Easy (most players get it), t2 Medium, t3 Hard (fans/keen players), t4 Obscure (experts). Aim for
  roughly t1 12%, t2 31%, t3 38%, t4 19%.
- `wrong`: exactly 5 wrong answers, all plausible.
- Optional `also`: up to 2 other category ids where the question genuinely fits too (e.g. a mythology question about a
  constellation → `cat_space_sky`). Leave it out when unsure.
- Optional `note`: a short source or reason for any fact a fact-checker might doubt. Start it with `unsure:` if you're
  not certain; those get checked first. Never guess silently.
- Drop a fact at this step if it won't make a good question (no fair wrong answers, too dull, ambiguous).

Check every ~40 questions with the same command without `--facts`:

    python3 tools/workshop/check.py work/wave<N> <slice id>

and fix as above. Wording can create new overlaps, so don't skip this.

## What makes a good question
- One clearly right answer, true today. Prefer settled facts over ones that change (current champions,
  "latest" anything, moon counts). If something can change, pin it: "as of 2026", "in 2019".
- Interesting: a fact people enjoy learning or love knowing, not a dry lookup. Vary the forms (who/what/which year/
  how many/finish the phrase/which is NOT…). Don't open many questions the same way.
- Short and clear; no trick wording; no double negatives; no "all/none of the above".
- Don't give the answer away in the question (also no near-giveaways like "Which Titan…" → Titan).
- Wrong answers: the same type as the answer (5 planets, 5 years, 5 players), realistic, similar in length and style,
  none arguably correct. The right answer must not stand out (not always the longest, most specific or most famous).
  Numbers: spread them sensibly around the right one.
- Era: focus on 1990–today. Pre-1990 people/events that someone born 1990–2005 wouldn't know → t4. Timeless facts
  (myths, astronomy, rules of a sport) follow normal difficulty.
- No divisive politics: no partisan figures, elections, or contested social issues; no questions centred on crimes,
  abuse allegations or tragedies of private people.
- Foreign names in native script plus romanization, e.g. "須佐之男 (Susanoo)"; keep diacritics (Ragnarǫk is fine as
  Ragnarök). Use the common English name when there is one (Thor, not Þórr).
- No quoting song lyrics or long passages from books/films.

## Rules
- **Helper scripts go in your own folder:** `<your scratchpad>/<slice id>/`. Many writers run at once and share the
  scratchpad, and generic names like `q.py` get overwritten by other writers. Never run a script you didn't just
  write there. Before finishing, confirm every line of your drafts files has your slice's categories and topics.
- The existing_<family>.txt file only covers your family's categories. Related questions live in other families
  too (e.g. Books › Classics has many Greek myth and Odyssey questions), so `grep -i` questions.json for key names
  before writing a topic. The checker will catch repeats anyway, but this saves wasted facts.
- Only write your own two drafts files. Don't edit any other file.
- Stay in your slice's topics. If you notice a great topic outside your slice, mention it in your reply instead.
- Accuracy over count. If you're unsure and can't pin it down, leave the question out.

## Final reply (short)
Facts tried and kept; questions written; tier counts; topics that ran dry (lots of checker hits, or too little good material); topics you
skipped; how many lines carry `unsure:` notes.
