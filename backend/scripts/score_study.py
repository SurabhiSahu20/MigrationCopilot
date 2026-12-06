"""Summarize blinded reviewer ratings and paired participant timings."""

import argparse
from collections import defaultdict
import csv
import json
from statistics import mean, median
from pathlib import Path

TASKS = {"mapping", "vin", "duplicates", "reconciliation"}
CONDITIONS = {"spreadsheet", "tool", "with_assist", "without_assist"}


def read(path):
    with Path(path).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def review_scores(rows):
    ratings = defaultdict(dict)
    for row in rows:
        score = int(row["clarity_1_to_5"])
        correct = int(row["suggestion_correct_0_or_1"])
        key = row["item"]
        if not 1 <= score <= 5 or correct not in (0, 1) or row["rater"] in ratings[key]:
            raise ValueError("Review ratings must be unique per rater and item and within the rubric.")
        ratings[key][row["rater"]] = (score, correct)
    paired = [list(group.values()) for group in ratings.values() if len(group) == 2]
    return {"items_rated": len(ratings), "two_rater_items": len(paired),
            "mean_clarity": mean(score for group in paired for score, _ in group) if paired else None,
            "suggestion_correctness_agreement": mean(group[0][1] == group[1][1] for group in paired) if paired else None,
            "jointly_correct_rate": mean(all(correct for _, correct in group) for group in paired) if paired else None}


def timing_scores(rows):
    times = defaultdict(dict)
    for row in rows:
        task, condition = row["task"], row["condition"]
        key = row["participant"], task, row["item"]
        seconds = float(row["seconds"])
        if task not in TASKS or condition not in CONDITIONS or condition in times[key] or not 0 < seconds < float("inf"):
            raise ValueError("Enter one positive timing per participant, task, item and condition.")
        times[key][condition] = seconds

    def comparison(a, b):
        paired = [(key, values[a], values[b]) for key, values in times.items() if {a, b} <= values.keys()]
        return {"paired_items": len(paired), "participants": len({key[0] for key, _, _ in paired}),
                "median_seconds_saved": median(first - second for _, first, second in paired) if paired else None,
                "fraction_of_total_time_saved": 1 - sum(second for _, _, second in paired)
                / sum(first for _, first, _ in paired) if paired else None}

    return {"spreadsheet_vs_tool": comparison("spreadsheet", "tool"),
            "review_assistance": comparison("without_assist", "with_assist")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ratings", help="CSV columns item,rater,clarity_1_to_5,suggestion_correct_0_or_1")
    parser.add_argument("--timings", help="CSV columns participant,task,item,condition,seconds")
    args = parser.parse_args()
    if not args.ratings and not args.timings:
        parser.error("provide one or both study CSV files")
    result = {}
    if args.ratings:
        result["ratings"] = review_scores(read(args.ratings))
    if args.timings:
        result["timings"] = timing_scores(read(args.timings))
    print(json.dumps(result, indent=2))
