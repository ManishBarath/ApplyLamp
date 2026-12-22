"""Summarize a paired dry-run benchmark from reviewer-scored CSV rows."""

import argparse
import csv
import statistics
from collections import defaultdict


def compare(rows):
    tools = defaultdict(dict)
    truth = {}
    for row in rows:
        tool, posting = row["tool"].strip(), row["posting"].strip()
        flags = [row[key] for key in ("eligible", "selected", "ready")]
        if not tool or not posting or any(v not in {"0", "1"} for v in flags):
            raise ValueError("Every row needs a tool, posting and three binary flags.")
        eligible, selected, ready = map(int, flags)
        minutes, errors = float(row["review_minutes"]), int(row["wrong_answers"])
        if not 0 <= minutes < float("inf") or errors < 0 or ready > selected:
            raise ValueError("Invalid review time, error count or ready flag.")
        if posting in tools[tool] or truth.setdefault(posting, eligible) != eligible:
            raise ValueError("Duplicate run or inconsistent eligibility label.")
        tools[tool][posting] = (eligible, selected, ready, minutes, errors)
    if not tools or any(set(results) != set(truth) for results in tools.values()):
        raise ValueError("Every tool must be scored on the same nonempty set of postings.")
    for tool, results in sorted(tools.items()):
        runs = list(results.values())
        yield [
            tool,
            len(runs),
            sum(r[0] for r in runs),
            sum(e and ready and not errors for e, _, ready, _, errors in runs),
            sum(selected and not e for e, selected, *_ in runs),
            sum(r[-1] for r in runs),
            round(statistics.median(r[3] for r in runs), 2),
        ]


if __name__ == "__main__":
    import sys

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv")
    args = parser.parse_args()
    with open(args.csv, newline="") as source:
        scores = list(compare(csv.DictReader(source)))
    writer = csv.writer(sys.stdout)
    writer.writerow(
        [
            "tool",
            "postings",
            "eligible",
            "correct_ready",
            "ineligible_selected",
            "wrong_answers",
            "median_review_minutes",
        ]
    )
    writer.writerows(scores)
