# Job choice compared with other free tools

`run.py` gives the openings in [`../cases.json`](../cases.json) to other tools' own scoring prompts, with the fictional candidate in
[`../candidate.json`](../candidate.json). The table of results is in the [main README](../../README.md#against-other-free-tools).

```sh
git clone https://github.com/Pickle-Pixel/ApplyPilot /tmp/ApplyPilot
git clone https://github.com/career-ops-hq/career-ops /tmp/career-ops
export GEMINI_API_KEY=...      # a free key is enough; allow a few hours
python evals/benchmark/run.py --applypilot /tmp/ApplyPilot --career-ops /tmp/career-ops
python evals/run.py --repeat 3      # Job Hunter itself
```

## How each tool was run

| Tool | What the model was given | Applies at |
|---|---|---|
| Job Hunter | The planner, with its tools and code checks (`../run.py`) | Its own `apply` decision |
| ApplyPilot | `SCORE_PROMPT` read from its source, the resume and the posting | 7 of 10, its default |
| career-ops | The prompt its `gemini-eval.mjs` builds, captured in a container with no network and no key | 4.0 of 5, its documented line |

The commits tested are recorded in `results.json`. Job Hunter's own runs are in `ours.json`, and every reply of the other two is in `raw.json`.

## Limits

- The openings were written for this project, so they test what this project cares about.
- ApplyPilot got 2,048 output tokens instead of its 512, so that model thinking could not cut its answer off.
- career-ops gave no readable score for one opening in each run. It was counted as "did not apply", which was the right choice for that opening, so it
  counts in career-ops' favour.
- Scoring is one step of each tool. Their searching, writing and applying were not tested.
