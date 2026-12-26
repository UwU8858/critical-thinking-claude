#!/usr/bin/env python3
"""Combine the local critical-thinking data into one JSON document.

The report merges three things, all read from ``~/.critical-thinking/`` (override with
``CT_JOURNAL_DIR``):

* ``profile``         the journal summary (same payload as ``journal.py summary``)
* ``recommendations`` the latest recommendations stored by the critical-thinking skill
* ``scans``           the latest results recorded by ``scan_skill.py --record``
* ``comparisons``     the latest trials run by ``compare.py`` (compact summaries, no diffs); each one carries
                      ``results_path`` and ``progress_path`` so a viewer can open the full detail
* ``offers``          the latest comparison offers (since 0.3.0), newest first, one record per offer; since 0.4.0 each
                      candidate carries ``stars``, ``pushed_at``, ``license``, ``owner_type`` and ``trust`` (null on
                      offers written before 0.4.0)
* ``trust_policy``    (since 0.4.0) the minimum trust offers accept and the thresholds behind the trust levels

The schema is versioned: see ``docs/integration.md``. Read-only; nothing is written or sent.

Python 3.10+, standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import journal  # noqa: E402  (sibling module)
import reputation  # noqa: E402

SCHEMA_VERSION = 1


def newest(entries: list[dict], limit: int) -> list[dict]:
    """Most recent first. Entries are appended chronologically, so the file order is the time order."""
    return list(reversed(entries))[:limit]


def with_reputation(offer: dict) -> dict:
    """Old offers have no reputation fields: show them as null instead of making them up."""
    fixed = dict(offer)
    for key in ("candidates", "excluded"):
        items = []
        for candidate in offer.get(key) or []:
            if isinstance(candidate, dict):
                candidate = {**{f: None for f in ("stars", "pushed_at", "license", "owner_type", "trust")}, **candidate}
            items.append(candidate)
        fixed[key] = items
    fixed.setdefault("min_trust", None)
    return fixed


def trust_policy() -> dict:
    return {
        "min_trust": reputation.min_trust_setting(),
        "levels": list(reversed(reputation.TRUST_LEVELS)),
        "thresholds": {
            "established_min_stars": reputation.ESTABLISHED_MIN_STARS,
            "emerging_min_stars": reputation.EMERGING_MIN_STARS,
            "active_days": reputation.ACTIVE_DAYS,
            "stale_days": reputation.STALE_DAYS,
        },
    }


def build_report(limit: int = 10, days: int | None = None, top: int = 10) -> dict:
    recommendations = journal.read_jsonl(journal.RECOMMENDATIONS_FILE)
    scans = journal.read_jsonl(journal.SCANS_FILE)
    comparisons = journal.read_jsonl(journal.COMPARISONS_FILE)
    for entry in comparisons:  # entries written before 0.3.0 have no stored results
        entry.setdefault("results_path", None)
        entry.setdefault("progress_path", None)
    offers = journal.read_offers()
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "critical-thinking-report",
        "generated_at": journal.now_iso(),
        "journal_enabled": journal.journaling_enabled(),
        "data_dir": journal.display_path(journal.journal_dir()),
        "profile": journal.summarize(journal.read_jsonl(journal.JOURNAL_FILE), days=days, top=top),
        "recommendations": {"total": len(recommendations), "latest": newest(recommendations, limit)},
        "scans": {"total": len(scans), "latest": newest(scans, limit)},
        "comparisons": {"total": len(comparisons), "latest": newest(comparisons, limit)},
        "offers": {
            "total": len(offers),
            "pending": sum(1 for o in offers if o.get("status") == "pending"),
            "latest": [
                with_reputation(o)
                for o in sorted(offers, key=lambda o: (str(o.get("created_at") or ""), o["id"]), reverse=True)[:limit]
            ],
        },
        "trust_policy": trust_policy(),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="report.py",
        description="Print one JSON document with the profile summary, the latest recommendations, "
        "the latest scan results and the latest comparison trials.",
        epilog="Data lives in ~/.critical-thinking/ (override: CT_JOURNAL_DIR). Read-only.",
    )
    parser.add_argument("--json", action="store_true", help="accepted for symmetry; output is always JSON")
    parser.add_argument(
        "--limit", type=int, default=10, help="recommendations, scans, comparisons and offers to include (default 10)"
    )
    parser.add_argument(
        "--days", type=journal.positive_days, default=None, help="limit the profile to the last N days (1 or more)"
    )
    parser.add_argument("--top", type=int, default=10, help="items per profile list (default 10)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    json.dump(build_report(max(0, args.limit), args.days, max(1, args.top)), sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    import textio  # a sibling file; imported here so the module also loads on its own

    textio.utf8_stdout()
    sys.exit(main())
