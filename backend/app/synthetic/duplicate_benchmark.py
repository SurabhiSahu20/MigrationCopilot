"""Train and compare duplicate scorers on independently seeded, graded pairs."""

import asyncio
import csv
from importlib.util import find_spec
from pathlib import Path
from random import Random

import numpy as np

from app.services.duplicate_adjudicator import adjudicate, describe_pair, weighted_score
from app.synthetic.evaluator import classification_metrics


def graded_cases(seed, pairs):
    rng = Random(seed)
    first_names = [("William", "Bill"), ("Elizabeth", "Liz"), ("Robert", "Bob"), ("Katherine", "Kate")]
    surnames = [("Harper", "Harpre"), ("Blake", "Balke"), ("Mason", "Maosn"), ("Rivera", "Rivear")]
    cases = []
    for i in range(pairs):
        first, nickname = rng.choice(first_names)
        last, typo = rng.choice(surnames)
        phone = f"512{rng.randrange(10_000_00):07}"
        a = {"fname": first, "lname": last, "phone": phone, "email": f"{i}@example.invalid",
             "address": f"{100+i} Main Street", "dept": "SALES", "vins": {f"VIN-{i}"}}
        b = {**a, "dept": "SERVICE"}
        variation = i % 6
        if variation in (0, 3):
            b.update(fname=nickname, address=f"{100+i} Main St")
            if i % 4 < 2:
                b.update(phone="737000"+phone[-4:])
        elif variation in (1, 4):
            b.update(lname=typo, email="", address=f"{100+i} Main St")
        else:
            b.update(fname=nickname, lname=typo, email="", phone="737000"+phone[-4:])
            if i % 4 < 2:
                b.update(vins=set())
        cases.append((a, b, True, ("nickname", "transposition", "compound")[variation % 3]))
        if variation % 2 == 0:
            neutral = {**b, "lname": last + " Jr", "vins": set()}
            negative = "suffix_conflict"
        else:
            neutral = {**b, "fname": rng.choice(("George", "Rita", "Martin")), "lname": last,
                       "vins": set(), "phone": "737000"+phone[-4:], "email": f"alt-{i}@example.invalid"}
            negative = "same_surname_last_four"
        cases.append((a, neutral, False, negative))
    return cases


def febrl_cases():
    installed = find_spec("recordlinkage")
    if installed is None:
        raise RuntimeError("Install the optional recordlinkage package to use its bundled Febrl CSV files.")
    directory = Path(next(iter(installed.submodule_search_locations))) / "datasets" / "febrl"

    def load(file, department):
        with (directory / file).open(newline="", encoding="utf-8") as handle:
            return {
                row["rec_id"]: {"fname": row["given_name"], "lname": row["surname"], "email": "", "phone": "",
                               "address": f'{row["street_number"]} {row["address_1"]}'.strip(), "dept": department}
                for row in csv.DictReader(handle, skipinitialspace=True)
            }

    a = load("dataset4a.csv", "SALES")
    b = load("dataset4b.csv", "SERVICE")
    # Febrl's published links pair rec-N-org with rec-N-dup-0.
    pairs = sorted((identifier, identifier.removesuffix("-org") + "-dup-0") for identifier in a)
    return [(a[x], b[y], True, "labelled_pair") for x, y in pairs] + [
        (a[x], b[pairs[(i + 1) % len(pairs)][1]], False, "sampled_nonmatch")
        for i, (x, _) in enumerate(pairs)
    ]


def vectors(cases):
    evidence = [describe_pair(a, b) for a, b, _, _ in cases]
    features = np.array([
        [item.surname_edit_distance, item.surname_transposition, item.nickname_equivalent,
         item.address_abbreviation_only, item.phone_exact, item.phone_last_four_only, item.email_exact,
         item.suffix_mismatch, item.shared_vin_count]
        for item in evidence
    ], dtype=float)
    return evidence, features


def sigmoid(value):
    return 1 / (1 + np.exp(-np.clip(value, -40, 40)))


def fit_logistic(features, labels):
    features = np.column_stack((np.ones(len(features)), features))
    weights = np.zeros(features.shape[1])
    for _ in range(800):
        errors = sigmoid(features @ weights) - labels
        weights -= 0.15 * (features.T @ errors / len(features) + 0.01 * weights)
    return weights


def calibration(probabilities, labels):
    return [
        {"lower": edge / 10, "count": len(selected), "mean_confidence": float(np.mean(selected)) if len(selected) else None,
         "observed_rate": float(np.mean(labels[mask])) if len(selected) else None}
        for edge in range(10)
        for mask in [(np.minimum((probabilities * 10).astype(int), 9)) == edge]
        for selected in [probabilities[mask]]
    ]


def assess(cases, accepted, confidences=None):
    truth = {i for i, (_, _, label, _) in enumerate(cases) if label}
    metrics = classification_metrics(truth, accepted)
    negatives = len(cases) - len(truth)
    metrics["false_merge_rate"] = metrics["false_positives"] / negatives if negatives else None
    metrics["hard_negative_pass_rate"] = 1 - metrics["false_merge_rate"] if negatives else None
    metrics["by_variation"] = {
        kind: {"count": len(group), "correct": sum((i in accepted) == cases[i][2] for i in group)}
        for kind in sorted({case[3] for case in cases})
        for group in [[i for i, case in enumerate(cases) if case[3] == kind]]
    }
    if confidences is not None:
        metrics["calibration"] = calibration(confidences, np.array([case[2] for case in cases]))
    return metrics


async def compare_duplicates(cases, *, live_limit=0):
    train = graded_cases(14, 360)
    validate = graded_cases(24, 360)
    weights = fit_logistic(vectors(train)[1], np.array([case[2] for case in train]))
    valid_x = vectors(validate)[1]
    valid_y = np.array([case[2] for case in validate])
    valid_raw = np.column_stack((np.ones(len(valid_x)), valid_x)) @ weights
    # Fit a separate sigmoid calibrator on held-out data.
    scale = fit_logistic(valid_raw[:, None], valid_y)
    evidence, features = vectors(cases)
    raw = np.column_stack((np.ones(len(features)), features)) @ weights
    probabilities = sigmoid(scale[0] + scale[1] * raw)
    scores = [weighted_score(a, b) for a, b, _, _ in cases]
    weighted = {i for i, score in enumerate(scores) if score >= 75 and not evidence[i].suffix_mismatch}
    logistic = {i for i, probability in enumerate(probabilities) if probability >= 0.5 and not evidence[i].suffix_mismatch}
    outcome = {
        "weighted": assess(cases, weighted),
        "logistic": assess(cases, logistic, probabilities),
        "tier3_queue_reduction": 0,  # Advice leaves deterministic routing and decisions intact.
        "live": None,
    }
    candidates = [i for i, score in enumerate(scores) if 75 <= score < 90][:live_limit]
    if candidates:
        # Local names and contact values remain canaries and never enter request scope.
        raw_tokens = {part.lower() for a, b, _, _ in cases for record in (a, b)
                      for field in ("fname", "lname", "address", "email", "phone")
                      for part in record[field].split() if len(part) >= 4}
        observations = []
        for start in range(0, len(candidates), 5):
            observations.extend(await asyncio.gather(*(
                adjudicate(evidence[i], raw_tokens) for i in candidates[start:start+5]
            )))
        paired = [(index, advice) for index, (advice, source) in zip(candidates, observations) if source in {"live", "guard"}]
        if any(source == "live" for _, source in observations):
            selected = [cases[i] for i, _ in paired]
            outcome["live"] = {
                "requested": len(candidates), "scored": len(paired), "escalations": sum(a.decision == "escalate" for _, a in paired),
                "llm": assess(selected, {j for j, (_, advice) in enumerate(paired) if advice.decision == "merge"}),
                "weighted": assess(selected, {j for j, (i, _) in enumerate(paired) if i in weighted}),
                "logistic": assess(selected, {j for j, (i, _) in enumerate(paired) if i in logistic}),
            }
    return outcome
