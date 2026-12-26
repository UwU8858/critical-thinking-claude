#!/usr/bin/env python3
"""Measure the task classifier (``journal.categorize``) against ``tests/data/prompts_eval.jsonl``.

Each line of the dataset is ``{"id", "text", "categories": [...], "split": "dev" | "test" | "external"}``. The prompts
are all invented. ``dev`` is for tuning the rules; ``test`` is only for the final number, so avoid reading its
mistakes: ``--errors`` refuses to list them. ``external`` (added in 0.6.0) was written and labeled by someone who
never saw the rules, in other voices (terse engineers, non-technical owners, long messages with context, goals
described without the obvious keyword); it is never used for tuning either. Since 0.6.0 ``dev`` also holds a
second set by another outside writer.

Per category: precision, recall and F1 (a prompt may carry several categories; "other" counts as a category).
The macro average is the plain mean of the per-category F1 over every category present in the split.

    python3 scripts/eval_categorize.py                 table for dev and test
    python3 scripts/eval_categorize.py --split dev --errors
    python3 scripts/eval_categorize.py --json
    python3 scripts/eval_categorize.py --split external --min-f1 0.7     (CI: exit 1 below the minimum)
    python3 scripts/eval_categorize.py --split external --predictions tests/data/claude_categories_external.jsonl

``--predictions`` scores categories chosen by someone else instead of the rules: a JSONL file of ``{"id",
"categories"}`` (since 0.7.0, the categories Claude chose under the skill's step 2, recorded once).

Python 3.10+, standard library only.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA = ROOT / "tests" / "data" / "prompts_eval.jsonl"
sys.path.insert(0, str(Path(__file__).resolve().parent))


def load_dataset(path: Path = DEFAULT_DATA) -> list[dict]:
    rows = []
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def load_categorizer(journal_path: str | None = None):
    """``journal.categorize`` of this checkout, or of another copy of journal.py (to measure an older version)."""
    if journal_path:
        path = Path(journal_path).resolve()
        spec = importlib.util.spec_from_file_location("journal_under_test", path)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load {path} as a Python module")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module.categorize
    import journal

    return journal.categorize


def prf(tp: int, fp: int, fn: int) -> dict:
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3), "tp": tp, "fp": fp, "fn": fn}


def evaluate(rows: list[dict], categorize) -> dict:
    counts: dict[str, list[int]] = {}
    errors = []
    exact = 0
    for row in rows:
        expected = set(row["categories"])
        predicted = set(categorize(row["text"]))
        exact += expected == predicted
        for cat in expected | predicted:
            counts.setdefault(cat, [0, 0, 0])
        for cat in expected & predicted:
            counts[cat][0] += 1
        for cat in predicted - expected:
            counts[cat][1] += 1
        for cat in expected - predicted:
            counts[cat][2] += 1
        if expected != predicted:
            errors.append({"id": row["id"], "text": row["text"], "expected": sorted(expected), "predicted": sorted(predicted)})
    per_category = {cat: prf(*c) for cat, c in sorted(counts.items())}
    present = {cat for row in rows for cat in row["categories"]}
    macro = sum(per_category[c]["f1"] for c in present) / len(present) if present else 0.0
    micro = prf(sum(c[0] for c in counts.values()), sum(c[1] for c in counts.values()), sum(c[2] for c in counts.values()))
    return {
        "n": len(rows),
        "exact_match": round(exact / len(rows), 3) if rows else 0.0,
        "macro_f1": round(macro, 3),
        "micro_f1": micro["f1"],
        "per_category": per_category,
        "errors": errors,
    }


def format_table(name: str, result: dict) -> str:
    lines = [
        f"[{name}] {result['n']} prompts   macro F1 {result['macro_f1']:.3f}   micro F1 {result['micro_f1']:.3f}"
        f"   exact match {result['exact_match']:.3f}",
        f"  {'category':<16}{'precision':>10}{'recall':>9}{'F1':>7}{'TP':>5}{'FP':>5}{'FN':>5}",
    ]
    for cat, m in result["per_category"].items():
        lines.append(f"  {cat:<16}{m['precision']:>10.3f}{m['recall']:>9.3f}{m['f1']:>7.3f}{m['tp']:>5}{m['fp']:>5}{m['fn']:>5}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="eval_categorize.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--data", default=str(DEFAULT_DATA), help="dataset (default: tests/data/prompts_eval.jsonl)")
    parser.add_argument(
        "--split",
        choices=("dev", "test", "external", "all"),
        default=None,
        help="evaluate one split (default: dev, test and external, shown separately)",
    )
    parser.add_argument("--journal", help="path to another journal.py, to measure an older version")
    parser.add_argument("--predictions", help="JSONL of {id, categories} to score instead of the rules")
    parser.add_argument("--errors", action="store_true", help="list the mistakes (dev split only)")
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    parser.add_argument("--min-f1", type=float, help="exit 1 if the macro F1 of a chosen split is below this")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    rows = load_dataset(Path(args.data))
    categorize = load_categorizer(args.journal)
    if args.predictions:
        chosen = {row["id"]: list(row.get("categories") or []) for row in load_dataset(Path(args.predictions))}
        by_text = {row["text"]: row["id"] for row in rows}
        missing = [
            row["id"]
            for row in rows
            if row["id"] not in chosen and (args.split in (None, "all") or row.get("split") == args.split)
        ]
        if missing:
            print(f"--predictions has no categories for {len(missing)} prompts of the chosen split(s)", file=sys.stderr)
            return 2

        def categorize(text: str) -> list[str]:
            return chosen[by_text[text]] or ["other"]

    splits = [args.split] if args.split else ["dev", "test", "external"]
    if args.errors and any(s != "dev" for s in splits):
        print("--errors is only allowed with --split dev: the test split is not for tuning.", file=sys.stderr)
        return 2
    results = {}
    for split in splits:
        subset = rows if split == "all" else [r for r in rows if r.get("split") == split]
        results[split] = evaluate(subset, categorize)
    if args.json:
        payload = {k: {kk: vv for kk, vv in v.items() if args.errors or kk != "errors"} for k, v in results.items()}
        json.dump({"schema_version": 1, "kind": "categorize-eval", "splits": payload}, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return 0
    for split, result in results.items():
        print(format_table(split, result))
        if args.errors:
            for err in result["errors"]:
                print(f"    #{err['id']} expected {err['expected']} got {err['predicted']}: {err['text'][:90]}")
        print()
    low = [s for s, r in results.items() if args.min_f1 is not None and r["macro_f1"] < args.min_f1]
    if low:
        print(f"FAIL: macro F1 below {args.min_f1} in {', '.join(low)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    import textio  # a sibling file; imported here so the module also loads on its own

    textio.utf8_stdout()
    sys.exit(main())
