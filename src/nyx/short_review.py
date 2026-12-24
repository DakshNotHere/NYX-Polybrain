"""Twelve blinded comparisons, kept separate from full-population estimates."""

import argparse
import secrets
from pathlib import Path
from statistics import fmean

from .core import digest, encode
from .review import (
    ARMS,
    CONDITIONS,
    FIXTURES,
    HTML,
    VOICE,
    _load,
    _put,
    _questions,
    _read_trials,
    decode,
)

FIELDS = (*VOICE, "usefulness")
SIDES = ("A", "B")


def sample(rows):
    pool = {
        (r["case"], r["condition"], r["repeat"], r["architecture"]): r["id"]
        for r in rows
        if not r["explicit"]
    }
    if len(pool) != 60:
        raise ValueError("need 30 complete assignment pairs including failures")
    # Rotate the omitted scenario and alternate the interruption method.
    return [
        [pool[(1 + (j + i) % 5, condition, 1 + i % 2, arm)] for arm in ARMS]
        for j, condition in enumerate(CONDITIONS)
        for i in range(4)
    ]


def prepare(directory):
    rows, _ = _read_trials(directory)
    pairs = sample(rows)
    cases = None
    if (directory / "run.json").is_file():
        meta = _load(directory / "run.json")
        if meta.get("config", {}).get("coordination") == "single":
            dataset = meta.get("dataset", "ablation")
            if dataset not in ("ablation", "replication"):
                raise ValueError("unrecognized dataset")
            cases = _load(FIXTURES / dataset / "main.json")
            if digest(cases) != meta["manifest"]:
                raise ValueError("wrong fixture digest")
    original = dict(_questions(rows, {}, cases))
    fingerprint = digest([rows, pairs, original])
    key_path = directory / "short-key.json"
    if not key_path.exists():
        rng = secrets.SystemRandom()
        rng.shuffle(pairs)
        for pair in pairs:
            rng.shuffle(pair)
        _put(
            key_path,
            {
                "input": fingerprint,
                "packet": secrets.token_hex(12),
                "map": {secrets.token_hex(10): pair for pair in pairs},
            },
        )
    key = _load(key_path)
    if key["input"] != fingerprint:
        raise ValueError("inputs changed, use a new directory")
    questions = {}
    for code, pair in key["map"].items():
        left, right = [original[x] for x in pair]
        item = {
            **left,
            "id": code,
            "reply": "",
            "proposal": "",
            "spans": [],
            "fields": [s + "_" + f for s in SIDES for f in FIELDS],
        }
        for side, answer in zip(SIDES, [left, right], strict=True):
            item[side] = (
                (answer["reply"] or "No reply recorded.")
                + "\n\n"
                + (answer["proposal"] or "No follow-up recorded.")
            )
        questions[code] = item
    data = encode({"packet": key["packet"], "items": list(questions.values())}).replace(
        "<", r"\u003c"
    )
    page = (
        HTML.replace("NYX · Blind review", "NYX · Blind comparisons")
        .replace("Response ", "Comparison ")
        .replace(
            'if(item.reply) section("NYX",item.reply);',
            'section("A",item.A); section("B",item.B); section("Review question",item.guide);',
        )
        .replace('item.fields.includes("no_fabrication")', "true")
        .replace(
            "const [label,help]=labels[key];",
            'const [side,field]=key.split("_"); const [name,help]=labels[field]; const label=side+" · "+name;',
        )
        .replace(
            "Check each citation against the records.",
            "Rate voice from the immediate reply and usefulness from the whole result.",
        )
        .replace("__ITEMS__", data)
    )
    (directory / "comparisons.html").write_text(page, encoding="utf8")
    return key, questions


def summarize(key, questions, sheet):
    answers = decode({**key, "map": {k: k for k in key["map"]}}, questions, sheet)
    if len(answers) != 12:
        raise ValueError("finish all twelve comparisons")
    scores: dict[str, list[dict[str, int]]] = {arm: [] for arm in ARMS}
    for code, pair in key["map"].items():
        for side, trial in zip(SIDES, pair, strict=True):
            scores[trial.split("-")[0]].append(
                {f: answers[code][side + "_" + f] for f in FIELDS}
            )
    return {
        "sample_only": True,
        "pairs": 12,
        "means": {
            arm: {f: fmean(x[f] for x in vals) for f in FIELDS}
            for arm, vals in scores.items()
        },
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--ratings", type=Path)
    args = parser.parse_args()
    key, questions = prepare(args.directory)
    if args.ratings:
        sheet = _load(args.ratings)
        summary = summarize(key, questions, sheet)
        path = args.directory / "short-ratings.json"
        if path.exists() and _load(path) != sheet:
            raise ValueError("ratings already committed")
        _put(path, sheet)
        _put(args.directory / "short-summary.json", summary)
    print(args.directory / "comparisons.html")


if __name__ == "__main__":
    main()
