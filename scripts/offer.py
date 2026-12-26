#!/usr/bin/env python3
"""Comparison offers: "I found this for your task; want to see the difference?"

An offer is a ready-to-run ``trial.json`` (baseline = plain Claude, plus one or more vetted candidates) stored in
``~/.critical-thinking/offers/<id>/`` and announced by one line in ``offers.jsonl``. Nothing runs until the user
says yes: ``offer.py run <id>`` only prints the estimate; ``offer.py run <id> --yes`` spends credit.

Subcommands (all print JSON)::

    offer.py create [--model haiku] [--repetitions 3] [--min-trust emerging]   JSON on stdin (see below)
    offer.py list [--status S] [--limit N]
    offer.py show ID
    offer.py dismiss ID
    offer.py run ID [--yes]                             runs compare.py on the offer's trial

``create`` reads::

    {"task": "one sentence", "prompt": "optional longer instruction for Claude",
     "verify": "python3 -m unittest", "seed_dir": "/path/to/small/seed"  (or "seed_files": {"a.py": "..."}),
     "kind": "code" | "design", "entry": "index.html" (design only),
     "candidates": [{"name": "...", "kind": "skill" | "plugin", "path": "/path/already/downloaded",
                     "source": "...", "url": "...", "repo": "owner/name" (optional, else taken from url/source),
                     "installed": true (already installed on this machine)}]}

Candidates are scanned with ``scan_skill.py``; a high-risk one never enters the offer. Since 0.4.0 each candidate also
gets its reputation (``reputation.py``): ``stars``, ``pushed_at``, ``license``, ``owner_type`` and ``trust``
(official, established, emerging, unknown, stale). Candidates below the minimum trust (``--min-trust``, ``CT_MIN_TRUST``
or ``config.json``; default ``emerging``) go to ``excluded`` with their reason and are never offered, unless they are
already installed on the machine (``"installed": true``) or come from the official marketplace. Statuses: ``pending``,
``running``, ``done``, ``dismissed``, ``failed``. ``offers.jsonl`` is an event log: every change appends the full
record again and the last line for an id wins.

Exit codes: 0 ok, 1 could not write, 2 bad input or state, 3 run needs ``--yes`` (estimate printed), 4 no
candidate left after the safety scan, and the exit codes of ``compare.py`` for ``run``.

Python 3.10+, standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare  # noqa: E402
import journal  # noqa: E402
import reputation  # noqa: E402
import safepath  # noqa: E402
import scan_skill  # noqa: E402

MAX_SEED_FILES = 200
MAX_SEED_BYTES = 2_000_000
MAX_CANDIDATES = 3
MAX_CANDIDATE_BYTES = 5_000_000
RUNNABLE_STATES = ("pending", "failed")


class OfferError(ValueError):
    pass


def new_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3)


def tree_size(root: Path) -> tuple[int, int]:
    files = size = 0
    for current, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in compare.IGNORED_NAMES and not Path(current, d).is_symlink()]
        for name in names:
            full = Path(current, name)
            if not full.is_symlink():
                files += 1
                size += full.stat().st_size
    return files, size


def write_seed(offer_dir: Path, data: dict) -> list[str]:
    """Write the starting project of the trial. Files that usually hold credentials (``.env``, private keys,
    ``.npmrc``) are left out, whether they come from a folder or from ``seed_files``; their names are returned."""
    seed = offer_dir / "seed"
    left_out: list[str] = []
    if isinstance(data.get("seed_files"), dict) and data["seed_files"]:
        total = 0
        if len(data["seed_files"]) > MAX_SEED_FILES:
            raise OfferError("too many seed files")
        for rel, text in data["seed_files"].items():
            if not isinstance(text, str):
                raise OfferError("seed_files values must be text")
            parts = str(rel).replace("\\", "/").split("/")
            if compare.is_secret_file(parts[-1]) or any(part in compare.SECRET_FOLDERS for part in parts[:-1]):
                left_out.append(journal.clean_text(str(rel), 200))
                continue
            total += len(text.encode("utf-8"))
            if total > MAX_SEED_BYTES:
                raise OfferError("the seed is too big")
            try:
                safepath.write_inside(seed, rel, text.encode("utf-8"))
            except safepath.UnsafePath as exc:
                raise OfferError(f"seed file '{rel}': {exc}") from exc
        return left_out
    source = data.get("seed_dir")
    if not isinstance(source, str) or not Path(source).expanduser().is_dir():
        raise OfferError("give 'seed_dir' (an existing folder) or 'seed_files' (a map of path to text)")
    source_path = Path(source).expanduser()
    count, size = tree_size(source_path)
    if count > MAX_SEED_FILES or size > MAX_SEED_BYTES:
        raise OfferError("the seed folder is too big for a small trial")
    return compare.copy_tree(source_path, seed, skip={".git"}, leave_secrets=True)


REPUTATION_FIELDS = ("stars", "pushed_at", "license", "owner_type", "trust")


def reputation_record(item: dict, min_trust: str) -> tuple[dict, str | None]:
    """Reputation fields for a candidate plus the reason to exclude it (None when it may be offered)."""
    installed = item.get("installed") is True
    ref = item.get("repo") or item.get("url") or item.get("source")
    source = item.get("marketplace") or item.get("source")
    info = reputation.lookup(ref, source, name=item.get("name"))
    record = {
        "repo": info.get("repo"),
        "stars": info.get("stars"),
        "pushed_at": info.get("pushed_at"),
        "license": info.get("license"),
        "owner_type": info.get("owner_type"),
        "trust": info.get("trust", "unknown"),
        "trust_reason": info.get("trust_reason"),
        "installed": installed,
    }
    if installed or reputation.meets_minimum(record["trust"], min_trust):
        return record, None
    return record, (
        f"trust is {record['trust']} ({record['trust_reason']}); the minimum to offer is {min_trust}. "
        "Ask for it explicitly to see it"
    )


def prepare_candidates(
    raw: object, offer_dir: Path, min_trust: str = reputation.DEFAULT_MIN_TRUST
) -> tuple[list[dict], list[dict], list[dict]]:
    """Returns (arms for trial.json, candidate records for the offer, excluded records)."""
    if not isinstance(raw, list) or not raw:
        raise OfferError("'candidates' must be a non-empty list")
    arms: list[dict] = []
    records: list[dict] = []
    excluded: list[dict] = []
    used: set[str] = {"baseline"}
    for item in raw[:MAX_CANDIDATES]:
        if not isinstance(item, dict):
            continue
        name = journal.clean_text(item.get("name"), 80) or "candidate"
        record = {
            "name": name,
            "kind": None,
            "source": journal.clean_text(item.get("source"), 200),
            "url": journal.clean_text(item.get("url"), 300),
            "risk": None,
            "score": None,
            "scanned": False,
        }  # null until scan_skill.py has really looked at it
        rep_fields, rep_reason = reputation_record(item, min_trust)
        record.update(rep_fields)
        path = Path(str(item.get("path", ""))).expanduser()
        if rep_reason:
            excluded.append({**record, "reason": rep_reason})
            continue
        if not path.is_dir():
            excluded.append({**record, "reason": "its folder was not found"})
            continue
        kind = item.get("kind")
        if kind == "repository":
            kind = "skill" if (path / "SKILL.md").is_file() else None
        if kind not in ("skill", "plugin"):
            excluded.append({**record, "reason": "only skills and plugins can be tested"})
            continue
        if kind == "skill" and not (path / "SKILL.md").is_file():
            excluded.append({**record, "reason": "a skill folder must contain SKILL.md"})
            continue
        if tree_size(path)[1] > MAX_CANDIDATE_BYTES:
            excluded.append({**record, "reason": "the candidate is too big for a small trial"})
            continue
        scan = scan_skill.scan_path(path)
        record.update(kind=kind, risk=scan["risk"], score=scan["score"], scanned=True)
        if scan["risk"] == "high":
            reason = "scan_skill.py reported high risk; it never enters an offer"
            if record.get("trust") == "official":
                reason += (
                    ". This one comes from an official source, so it is probably a false positive "
                    "(documentation or a code-review rule): read the findings before ruling it out"
                )
            excluded.append({**record, "reason": reason})
            continue
        folder = safepath.slug(name, used, "candidate")
        compare.copy_tree(path, offer_dir / "candidates" / folder, skip={".git"})
        arms.append({"name": folder, "kind": kind, "path": f"candidates/{folder}"})
        records.append({**record, "name": folder})
    if not arms:
        raise NoCandidate(excluded)
    return arms, records, excluded


class NoCandidate(Exception):
    def __init__(self, excluded: list[dict]):
        super().__init__("no candidate can be tested")
        self.excluded = excluded


def create(data: dict, model: str, repetitions: int, min_trust: str | None = None) -> dict:
    min_trust = min_trust or reputation.min_trust_setting()
    task = journal.clean_text(data.get("task"), 200)
    if not task:
        raise OfferError("'task' (one sentence) is required")
    raw_prompt = data.get("prompt")
    prompt = raw_prompt if isinstance(raw_prompt, str) and raw_prompt.strip() else data["task"]
    verify = data.get("verify")
    if not isinstance(verify, str) or not verify.strip():
        raise OfferError("'verify' is required: a command that fails on the seed and exits 0 when solved")
    kind = data.get("kind") or "code"
    if kind not in compare.TASK_KINDS:
        raise OfferError("'kind' must be code or design")

    offer_id = new_id()
    journal.ensure_root()
    offer_dir = journal.journal_dir() / journal.OFFERS_DIR / offer_id
    offer_dir.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    offer_dir.mkdir(mode=0o700)
    try:
        seed_left_out = write_seed(offer_dir, data)
        arms, records, excluded = prepare_candidates(data.get("candidates"), offer_dir, min_trust)
        trial = {
            "name": task[:80],
            "offer_id": offer_id,
            "task": journal.redact(prompt.strip()),  # the instruction for Claude, with anything secret-shaped cut out
            "kind": kind,
            "seed_dir": "seed",
            "verify": verify.strip(),
            "repetitions": repetitions,
            "model": model,
            "arms": [{"name": "baseline"}] + arms,
        }
        if kind == "design":
            trial["entry"] = data.get("entry")
        trial_path = offer_dir / "trial.json"
        trial_path.write_text(json.dumps(trial, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        loaded = compare.load_trial(trial_path)
        compare.vet_arms(loaded)
        estimate = compare.build_estimate(loaded)
        loaded_budget = round(max(0.5, 2 * estimate["approx_total_usd"]), 2)
        trial["budget_usd"] = loaded_budget
        trial_path.write_text(json.dumps(trial, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except BaseException:
        shutil.rmtree(offer_dir, ignore_errors=True)
        raise

    now = journal.now_iso()
    entry = {
        "v": journal.SCHEMA_VERSION,
        "ts": now,
        "type": "offer",
        "id": offer_id,
        "status": "pending",
        "created_at": now,
        "updated_at": now,
        "project": journal.project_name(data.get("project") or data.get("cwd")),
        "task": task,
        "task_kind": kind,
        "model": model,
        "repetitions": repetitions,
        "min_trust": min_trust,
        "candidates": records,
        "excluded": excluded,
        "seed_left_out": seed_left_out[:50],  # since 0.7.2: files of the seed that look like secrets and were not copied
        "estimate": {
            "runs": estimate["runs"],
            "approx_cost_per_run_usd": estimate["approx_cost_per_run_usd"],
            "approx_total_usd": estimate["approx_total_usd"],
        },
        "trial_path": journal.data_ref(trial_path),
        "results_path": None,
        "progress_path": None,
        "report_path": None,
        "measured_cost_usd": None,
        "error": None,
    }
    journal.append_jsonl(journal.OFFERS_FILE, entry)
    return entry


def candidate_label(candidate: dict) -> str:
    """``name (★ 1.2k, updated 2 weeks ago, MIT)``; offers written before 0.4.0 have no reputation: name only."""
    if "stars" not in candidate and "trust" not in candidate:
        return candidate["name"]
    return f"{candidate['name']} ({reputation.summary_line(candidate)})"


def offer_message(entry: dict) -> str:
    names = ", ".join(candidate_label(c) for c in entry["candidates"])
    return f"Found {names} for this. Want to see the difference? It costs about ${entry['estimate']['approx_total_usd']:.2f}"


def dump(obj: object) -> None:
    json.dump(obj, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


def find(offer_id: str) -> dict:
    if not journal.valid_offer_id(offer_id):
        raise OfferError("that is not an offer id")
    entry = journal.get_offer(offer_id)
    if entry is None:
        raise OfferError("unknown offer")
    return entry


def trial_file(entry: dict) -> Path:
    path = safepath.resolve_inside(journal.journal_dir(), f"{journal.OFFERS_DIR}/{entry['id']}/trial.json")
    if not path.is_file():
        raise OfferError("the offer's trial.json is missing")
    return path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="offer.py",
        description="Offers to compare a candidate against plain Claude.",
        epilog="Data lives in ~/.critical-thinking/ (override: CT_JOURNAL_DIR).",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    create_p = sub.add_parser("create", help="create an offer from JSON on stdin")
    create_p.add_argument("--model", default=compare.DEFAULT_MODEL, help="model for the trial (default: haiku)")
    create_p.add_argument(
        "--min-trust",
        choices=reputation.TRUST_LEVELS,
        default=None,
        help="lowest trust level that may be offered (default: CT_MIN_TRUST, config.json or 'emerging'); "
        "use 'stale' to offer everything",
    )
    create_p.add_argument("--repetitions", type=int, default=compare.DEFAULT_REPETITIONS, help="runs per option (default 3)")
    list_p = sub.add_parser("list", help="latest state of every offer, newest first")
    list_p.add_argument("--status", choices=journal.OFFER_STATUSES)
    list_p.add_argument("--limit", type=int, default=20)
    show = sub.add_parser("show", help="print one offer")
    show.add_argument("id")
    dismiss = sub.add_parser("dismiss", help="mark an offer as dismissed (nothing is deleted)")
    dismiss.add_argument("id")
    run = sub.add_parser("run", help="run the offer's trial: without --yes only prints the estimate")
    run.add_argument("id")
    run.add_argument("--yes", action="store_true", help="confirm and run (spends API credit)")
    run.add_argument(
        "--budget-per-run",
        type=float,
        default=None,
        help="hard cap per run, passed to claude --max-budget-usd (default: as compare.py)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "create":
            if not journal.journaling_enabled():
                dump({"ok": False, "disabled": True, "error": "journal is off (CT_JOURNAL=off): offers are not stored"})
                return 1
            if not 1 <= args.repetitions <= 50:
                raise OfferError("--repetitions must be between 1 and 50")
            entry = create(journal.read_stdin_json(), args.model, args.repetitions, args.min_trust)
            dump(
                {
                    "ok": True,
                    "kind": "comparison-offer",
                    "offer": entry,
                    "message": offer_message(entry),
                    "run_command": f"offer.py run {entry['id']} --yes",
                    "dismiss_command": f"offer.py dismiss {entry['id']}",
                }
            )
            return 0
        if args.command == "list":
            offers = [o for o in reversed(journal.read_offers()) if not args.status or o.get("status") == args.status]
            dump({"schema_version": 1, "kind": "offer-list", "total": len(offers), "offers": offers[: max(0, args.limit)]})
            return 0
        entry = find(args.id)
        if args.command == "show":
            dump({"ok": True, "offer": entry})
            return 0
        if args.command == "dismiss":
            if entry["status"] not in RUNNABLE_STATES:
                raise OfferError(f"an offer that is {entry['status']} cannot be dismissed")
            dump({"ok": True, "offer": journal.update_offer(entry["id"], status="dismissed")})
            return 0
        if args.command == "run":
            if entry["status"] not in RUNNABLE_STATES:
                raise OfferError(f"an offer that is {entry['status']} cannot be run")
            trial = trial_file(entry)
            out = trial.parent / "results"
            extra = ["--yes"] if args.yes else []
            if args.budget_per_run is not None:
                extra += ["--budget-per-run", str(args.budget_per_run)]
            return compare.main([str(trial), "--out", str(out)] + extra)
    except NoCandidate as exc:
        dump({"ok": False, "error": "no candidate left after the safety scan and the trust check", "excluded": exc.excluded})
        return 4
    except (OfferError, safepath.UnsafePath, compare.TrialError, ValueError) as exc:
        dump({"ok": False, "error": str(exc)})
        return 2
    except OSError as exc:
        dump({"ok": False, "error": f"could not write: {exc.__class__.__name__}"})
        return 1
    return 2


if __name__ == "__main__":
    import textio  # a sibling file; imported here so the module also loads on its own

    textio.utf8_stdout()
    sys.exit(main())
