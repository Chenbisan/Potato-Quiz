# Planning brief: topic slices for Potato Quiz writers

Potato Quiz is a multiple-choice trivia party game. Its bank (`potato-quiz-site/questions.json`, about 58,000 questions, one
JSON object per line: id, cat, tier, q, a, wrong[5], optional also[]) is about to grow. Most players were born
1990–2005 and play in groups.

You plan ONE family. Writers come after you. Your plan decides what each writer covers, so that:
- no two writers cover the same ground (cross-writer repeats were our biggest source of waste), and
- nobody writes about topics the bank already covers well.
The owner's main worry: don't produce thousands of questions only to throw 30% away as weak or repeated. Plan for
distinct, quality questions. **The ceiling is a maximum, not a target.** If a category has little good material
left, give it a small slice or none, and say why.

## Inputs
- `work/wave<N>/families.json` — your family: categories that move in (`regroup`, with their new names), new
  categories (`new`), existing ones (`existing`), related categories elsewhere, and the family's ceiling.
- `work/wave<N>/existing_<slice_prefix>.txt` — every bank question in your family's categories and related ones
  (`id | Family › Category | tier | question → answer`). Read it all: it shows what's covered and what's saturated.
- Search the whole bank too (`grep -i` on questions.json) for your topics' key names, because related questions live
  in other families (e.g. Percy Jackson in Books, The Expanse in Fantasy & Sci-Fi, FIFA in Video Games, Marvel's Thor
  in Superheroes). Don't plan slices that would repeat them.
- `tools/workshop/coverage.json` — topics earlier waves already searched (`python3 tools/workshop/coverage.py show
  --cat <cat>`). Skip exhausted topics, go light on thin ones; time-sensitive topics reopen only after `recheck`.
- The source library (`tools/workshop/SOURCES.md`): browse it for room (`S grep`, `S links "<hub>" --match "^List
  of"`) instead of web searching.

## Rules writers will follow (plan with them in mind)
- Era: focus on 1990–today. Pre-1990 things most people born 1990–2005 wouldn't know go in the hardest tier (t4).
  Timeless subjects (myths, astronomy facts, sports rules and records) follow ordinary difficulty.
- No divisive politics (partisan figures, elections, contested social issues). Neutral history and science are fine.
- Difficulty mix, roughly: t1 Easy 12%, t2 Medium 31%, t3 Hard 38%, t4 Obscure 19%.
- Foreign words in native script plus romanization, e.g. 須佐之男 (Susanoo); diacritics for Latin-script languages.
- Each question has one clearly right answer and 5 plausible wrong ones.

## What to produce
Write `work/wave<N>/plan_<slice_prefix>.json` (the family's `slice_prefix` in families.json, e.g. plan_fash.json):

```json
{
  "family": "Space",
  "summary": "two or three sentences: where the room is, what's saturated",
  "categories": {
    "cat_space_planets": {"ceiling": 300, "why": "what's covered, what room is left"}
  },
  "slices": [
    {
      "id": "space1",
      "cats": ["cat_space_planets"],
      "target": 220,
      "topics": ["Mercury: ...", "Venus: ...", "..."],
      "avoid": ["already in bank: Red Planet nickname, Olympus Mons height, ..."],
      "sources": ["Mercury (planet)", "Venus", "List of missions to Venus"],
      "notes": "anything the writer needs, e.g. tier hints"
    }
  ],
  "skipped": ["category or topic: reason"],
  "coverage": {
    "cat_space_planets": {"status": "open", "covered": {"Mars: surface, moons, rovers": 14, "Saturn: rings": 6}}
  }
}
```

- A slice is one writer's job: 150–250 questions, usually one category (two if they're thin and close). Write
  ids as `<slice_prefix><n>`: fash1…, tab1…, crime1…. If the family has `rules` in families.json, every slice
  follows them: repeat them in each slice's `notes`.
- `topics`: 15–40 specific, non-overlapping subtopics per slice, specific enough that a writer knows its lane
  (e.g. "Twitch: platform history, features, records — not individual streamers (net5)"). Each subtopic belongs to
  exactly one slice. When two slices touch, say who owns what.
- `sources`: 5–15 Wikipedia page titles that cover the slice's topics, list and overview pages first. Fetch them into
  the library (`S fetch … --tag <family>`) so the writer and checker start with them on disk.
- `avoid`: the facts the bank already asks in that lane (short phrases). Writers still run a duplicate checker,
  but this saves them from writing those at all.
- Sum of targets ≤ the family ceiling. Below it is fine. Never pad.
- Categories that move in already have questions: plan only what's missing there.
- Also note any existing bank questions that belong in your new categories (just category-level guidance in
  `summary`, e.g. "the 45 tennis questions in Olympics & Other Sports should move to Tennis"); a sorter handles moves.

- `coverage`: for EVERY category in your family (and moved-in ones), the topics the bank ALREADY covers, with a rough
  question count each, plus a status: "open" (lots of room), "thin" (some room) or "exhausted" (skip). This seeds a
  permanent coverage map so future rounds don't have to re-read the bank. Use the same topic names as your slices
  where they overlap, written "Subject: aspect".

Don't write questions. Reply with: slices count, total target, and the 3–5 biggest judgment calls you made.
