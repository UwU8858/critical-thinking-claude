#!/usr/bin/env python3
"""Combine the local critical-thinking data into one JSON document.

The report merges three things, all read from ``~/.critical-thinking/`` (override with
``CT_JOURNAL_DIR``):

* ``profile``         the journal summary (same payload as ``journal.py summary``)
* ``recommendations`` the latest recommendations stored by the critical-thinking skill
* ``scans``           the latest results recorded by ``scan_skill.py --record``
* ``comparisons``     the latest trials run by ``compare.py`` (compact summaries, no diffs)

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

SCHEMA_VERSION = 1


def newest(entries: list[dict], limit: int) -> list[dict]:
    """Most recent first. Entries are appended chronologically, so the file order is the time order."""
    return list(reversed(entries))[:limit]


def build_report(limit: int = 10, days: int | None = None, top: int = 10) -> dict:
    recommendations = journal.read_jsonl(journal.RECOMMENDATIONS_FILE)
    scans = journal.read_jsonl(journal.SCANS_FILE)
    comparisons = journal.read_jsonl(journal.COMPARISONS_FILE)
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
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="report.py",
        description="Print one JSON document with the profile summary, the latest recommendations, "
                    "the latest scan results and the latest comparison trials.",
        epilog="Data lives in ~/.critical-thinking/ (override: CT_JOURNAL_DIR). Read-only.",
    )
    parser.add_argument("--json", action="store_true", help="accepted for symmetry; output is always JSON")
    parser.add_argument("--limit", type=int, default=10, help="recommendations, scans and comparisons to include (default 10)")
    parser.add_argument("--days", type=int, default=None, help="limit the profile to the last N days")
    parser.add_argument("--top", type=int, default=10, help="items per profile list (default 10)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    json.dump(build_report(max(0, args.limit), args.days, max(1, args.top)), sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
