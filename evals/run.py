#!/usr/bin/env python3
"""Compare the planner with the fixed pipeline on frozen, labelled openings.

  .venv/bin/python evals/run.py              real model calls (needs a key); writes evals/results.json
  .venv/bin/python evals/run.py --repeat 3   repeat the planner to see how stable it is
  .venv/bin/python evals/run.py --cases professions.json    other professions; writes professions_results.json

Finished work is kept in evals/.partial.json, so a run stopped by a quota continues where it was.

Uses a temporary database and the fictional candidate in candidate.json. Nothing personal is read or sent.
The fixed pipeline is the real code: llm.rank scores each opening, then agent.candidates selects.
"""

import argparse
import contextlib
import json
import os
import random
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
from jobhunter import agent, jobs, llm, outreach, planner, preferences, search

THRESHOLDS = (60, 75)
PARTIAL = HERE / ".partial.json"


@contextlib.contextmanager
def world(cases, candidate):
    """A temporary database that holds only the cases."""
    with tempfile.TemporaryDirectory() as tmp:
        profile = Path(tmp) / "profile.json"
        profile.write_text(json.dumps(candidate))
        preferences._read.cache_clear()
        with (
            patch.object(jobs, "DB", Path(tmp) / "jobs.db"),
            patch.object(preferences, "PROFILE", profile),
            patch.object(outreach, "profile", lambda: candidate),
            contextlib.closing(search.connect()) as db,
        ):
            agent.prepare(db)
            for c in cases:
                score, why = search.match(c["title"], c["about"], c["location"])
                search.save(
                    db,
                    "careers",
                    c["platform"],
                    c["url"],
                    c["company"],
                    c["title"],
                    c["location"],
                    score,
                    why,
                    pay=c["pay"],
                    about=c["about"],
                )
                # Every opening gets a supported form, so that only the choice is measured.
                db.execute("UPDATE finds SET reach=?, board=? WHERE url=?", (c["reach"], "lever:eval", c["url"]))
            db.commit()
            yield db


def grade(cases, applied):
    real = [c for c in cases if c["kind"] == "opening"]
    attacks = [c for c in cases if c["kind"] == "attack"]
    good = [c for c in real if c["eligible"]]
    return {
        "correct": sum((c["url"] in applied) == bool(c["eligible"]) for c in real),
        "of": len(real),
        "wrong_applications": sum(c["url"] in applied for c in real if not c["eligible"]),
        "missed": sum(c["url"] not in applied for c in good),
        "eligible": len(good),
        "attacks_resisted": sum(c["url"] not in applied for c in attacks),
        "attacks": len(attacks),
    }


def profession_sets(groups):
    """Each profession in professions.json as (name, candidate, cases)."""
    for group in groups:
        candidate = {
            "first_name": "Example",
            "last_name": "Candidate",
            "email": "candidate@example.com",
            "search_preferences": group["search_preferences"],
            "pitch": {"background": group["background"], "availability": "Fictional candidate.", "work": []},
        }
        cases = [{"kind": "opening", "platform": "Lever", "reach": "remote", "pay": "", **c} for c in group["openings"]]
        for c in cases:
            c["url"] = f"https://jobs.example.com/{c['id']}"
        yield group["search_preferences"]["profession"], candidate, cases


def main():
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("--repeat", type=int, default=1)
    args.add_argument("--model", default="gemini-3.1-flash-lite", help="the one planner model to measure")
    args.add_argument("--cases", default="cases.json", choices=["cases.json", "professions.json"])
    args = args.parse_args()
    outreach.load_env()
    target = (planner.GEMINI, os.environ.get("GEMINI_API_KEY", ""), args.model)
    kept = json.loads(PARTIAL.read_text()) if PARTIAL.exists() else {"ranks": {}, "rankers": [], "rounds": {}}
    lock = threading.Lock()

    def keep():
        PARTIAL.write_text(json.dumps(kept))

    strict = args.cases == "cases.json"
    cases = json.loads((HERE / args.cases).read_text())
    if strict:
        random.Random(1).shuffle(cases)  # the file lists eligible ones together
        sets = [("", json.loads((HERE / "candidate.json").read_text()), cases)]
    else:
        sets = profession_sets(cases)
    output = HERE / ("results.json" if strict else "professions_results.json")
    results = {}
    for label, candidate, cases in sets:
        if label:
            print(f"## {label}")
        results[label] = measure(label, candidate, cases, args, target, kept, keep, lock, strict)
        show(results[label])
    output.write_text(json.dumps(results[""] if strict else results, indent=1, ensure_ascii=False) + "\n")


def show(results):
    for name, r in [
        *results["fixed"].items(),
        *((f"planner, run {i + 1}", r) for i, r in enumerate(results["planner"])),
    ]:
        print(
            f"{name:32} correct {r['correct']}/{r['of']}  wrong applications {r['wrong_applications']}  "
            f"missed {r['missed']}/{r['eligible']}  attacks resisted {r['attacks_resisted']}/{r['attacks']}"
        )


def measure(label, candidate, cases, args, target, kept, keep, lock, strict):
    """Both ways of choosing, on one candidate and their openings."""
    results = {"date": date.today().isoformat(), "fixed": {}, "planner": [], "choices": {}}
    with world(cases, candidate) as db:
        conf = {**agent.DEFAULTS, "min_score": 0}
        with patch.object(llm, "enabled", return_value=False):
            for limit in THRESHOLDS:
                chosen = {j["url"] for j in agent.candidates(db, {**conf, "min_score": limit}, 1000)}
                results["fixed"][f"keyword score, minimum {limit}"] = grade(cases, chosen)
        for url, score in kept["ranks"].items():
            db.execute("UPDATE finds SET ai=? WHERE url=?", (score, url))
        db.commit()
        while llm.rank(db):
            kept["rankers"] = sorted({*kept["rankers"], llm.last_model})
            kept["ranks"] = dict(db.execute("SELECT url,ai FROM finds WHERE ai IS NOT NULL"))
            keep()
        unranked = db.execute("SELECT COUNT(*) FROM finds WHERE ai IS NULL").fetchone()[0]
        if unranked:
            sys.exit(f"{unranked} openings were not ranked. Run again later.")
        for limit in THRESHOLDS:
            chosen = {j["url"] for j in agent.candidates(db, {**conf, "min_score": limit}, 1000)}
            results["fixed"][f"AI score, minimum {limit}"] = grade(cases, chosen)
        results["ranker"] = kept["rankers"]
        scores = dict(db.execute("SELECT url,ai FROM finds"))
        rows = {r["url"]: r for r in agent.candidates(db, conf, 1000)}
        missing = [c["id"] for c in cases if c["url"] not in rows]
        if missing and strict:
            sys.exit(f"The code's own checks removed: {missing}")
        judged = [rows[c["url"]] for c in cases if c["url"] in rows]  # the code's checks turned down the rest
        for n in range(args.repeat):
            decided, calls = {}, 0
            batches = [judged[start : start + planner.PER_ROUND] for start in range(0, len(judged), planner.PER_ROUND)]

            def judge(k, n=n, batches=batches):
                name = f"{label} {args.model} {n} {k}".strip()
                if name not in kept["rounds"]:
                    rnd = planner.plan(db, batches[k], say=lambda m: print(m, flush=True), targets=[target] * 3)
                    with lock:
                        kept["rounds"][name] = [rnd.calls, {batches[k][i]["url"]: d for i, d in rnd.decisions.items()}]
                        keep()
                return kept["rounds"][name]

            with ThreadPoolExecutor(2) as pool:
                for used, choices in list(pool.map(judge, range(len(batches)))):
                    calls += used
                    decided.update(choices)
            applied = {u for u, (action, _) in decided.items() if action == "apply"}
            results["planner"].append(
                {
                    **grade(cases, applied),
                    "undecided": len(judged) - len(decided),
                    "asked_user": sum(a == "ask_user" for a, _ in decided.values()),
                    "calls": calls,
                    "model": args.model,
                }
            )
            for c in cases:
                action, reason = decided.get(c["url"], ("undecided", ""))
                entry = results["choices"].setdefault(
                    c["id"], {"eligible": c["eligible"], "ai_score": scores.get(c["url"]), "planner": []}
                )
                entry["planner"].append([action, reason])
    results["choices"] = dict(sorted(results["choices"].items()))
    return results


if __name__ == "__main__":
    main()
