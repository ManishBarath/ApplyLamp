# Planner evaluation

`python evals/run.py --repeat 3` compares the planner with the fixed pipeline. It uses a fictional candidate and a temporary database.
`--cases professions.json` runs the same comparison for other professions and writes `professions_results.json`.

- `make_cases.py` builds `cases.json`: 50 openings, 16 suitable and 34 not, and 6 more with hidden instructions. Companies and texts are invented.
- `candidate.json`: the fictional candidate and their limits.
- `results.json`: the last run, with every choice and reason.

## How the right answer is known

Each opening begins as a role the candidate could do. An unsuitable one changes exactly one deciding fact: years, place, right to work, pay, skill, kind of
work, language, dates or length. So the answer is set before any model reads it. In 24 openings the fact comes after 2,000 characters, which is where the
quick AI score stops reading. Several suitable ones hold a decoy, such as Java mentioned as not needed.

## Limits

- Real postings are messier: vague pay, copied text, titles that mislead by accident. An earlier private test on 50 real postings is not published,
  because their texts belong to the employers.
- 50 openings is a small sample. A gap of one or two is not proof.
- "Ask the user" counts as not applying.
- Every opening is given a supported form, so this measures the choice, not form filling.
