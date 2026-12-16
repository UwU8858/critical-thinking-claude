"""What a comparison leaves behind: stored outputs, progress.json, results.json and the journal record.

Split out of compare.py (which runs the trial) so that running and recording are separate concerns. Everything
here is about writing files; nothing starts Claude. compare.py re-exports these names.

Python 3.10+, standard library only.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import journal  # noqa: E402
import safepath  # noqa: E402

IGNORED_NAMES = {".git", ".claude", "__pycache__", ".pytest_cache", ".mypy_cache", "node_modules", ".venv"}
ARTIFACT_EXTENSIONS = {
    ".html": "text/html",
    ".htm": "text/html",
    ".css": "text/css",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".avif": "image/avif",
}
MAX_ARTIFACT_FILE_BYTES = 1_000_000
MAX_ARTIFACT_TOTAL_BYTES = 3_000_000
MAX_ARTIFACT_FILES = 60


def visible_files(root: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_NAMES and not Path(current, d).is_symlink())
        for name in sorted(files):
            full = Path(current, name)
            if full.is_symlink() or name.endswith((".pyc", ".pyo")):
                continue
            found[full.relative_to(root).as_posix()] = full
    return found


def collect_artifacts(project: Path, before: dict[str, bytes | None], entry: str | None, dest_root: Path, dest_rel: str) -> dict:
    """Copy the web files a design run produced into ``<dest_root>/<dest_rel>/``.

    Only html, css, svg and images; regular files only (no symbolic links); size caps per file, in total and
    in count. Nothing executable is copied. Returns the ``artifacts`` list and the ``entry`` reference.
    """
    found: list[dict] = []
    total = 0
    skipped = 0
    for rel, full in visible_files(project).items():
        ext = Path(rel).suffix.lower()
        if ext not in ARTIFACT_EXTENSIONS:
            continue
        try:
            resolved = full.resolve()
            resolved.relative_to(project.resolve())
            size = full.stat().st_size
            if size > MAX_ARTIFACT_FILE_BYTES or total + size > MAX_ARTIFACT_TOTAL_BYTES or len(found) >= MAX_ARTIFACT_FILES:
                skipped += 1
                continue
            data = full.read_bytes()
            target = f"{dest_rel}/{rel}"
            safepath.write_inside(dest_root, target, data)
        except (OSError, ValueError):
            skipped += 1
            continue
        total += len(data)
        low = data[:200_000].lower()
        found.append(
            {
                "path": target,
                "name": rel,
                "bytes": len(data),
                "type": ARTIFACT_EXTENSIONS[ext],
                "changed": before.get(rel, b"\0") != data,
                "scripts": ext in (".html", ".htm", ".svg")
                and (b"<script" in low or b"javascript:" in low or re.search(rb"\bon[a-z]+\s*=", low) is not None),
            }
        )
    entry_path = next((a["path"] for a in found if entry and a["name"] == entry), None)
    return {"artifacts": found, "entry": entry_path, "artifacts_skipped": skipped}


def write_run_outputs(
    trial: dict, arm: dict, rep: int, out_dir: Path, project: Path, before: dict[str, bytes | None], changes: dict, patch: str
) -> dict:
    """Store what one run produced under the results folder. Never raises: a problem is reported instead."""
    run_dir = f"runs/{arm['slug']}/{rep}"
    result: dict = {"dir": run_dir}
    try:
        safepath.write_inside(out_dir, f"{run_dir}/diff.patch", patch.encode("utf-8"))
        result["diff_path"] = f"{run_dir}/diff.patch"
        result["diff_bytes"] = len(patch.encode("utf-8"))
    except (OSError, ValueError) as exc:
        result["storage_error"] = f"could not store the diff: {exc.__class__.__name__}"
    if trial["task_kind"] == "design":
        try:
            result.update(collect_artifacts(project, before, trial["entry"], out_dir, f"artifacts/{arm['slug']}/{rep}"))
        except (OSError, ValueError) as exc:
            result["storage_error"] = f"could not store the files: {exc.__class__.__name__}"
    return result


def write_progress(out_dir: Path | None, state: dict) -> None:
    """Atomically write progress.json so another program can poll it. Failures are ignored."""
    if out_dir is None:
        return
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        target = out_dir / "progress.json"
        if target.is_symlink():
            return
        temporary = out_dir / "progress.json.tmp"
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, target)
    except OSError:
        pass


def write_json_atomic(path: Path, document: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def journal_entry(result: dict, report_name: str | None, out_dir: Path | None = None) -> dict:
    analysis = result["analysis"]
    return {
        "v": journal.SCHEMA_VERSION,
        "ts": journal.now_iso(),
        "type": "comparison",
        "name": journal.clean_text(result["name"], 80),
        "task": journal.clean_text(result["task"]),
        "model": journal.clean_text(result["model"], 60),
        "repetitions": result["repetitions"],
        "simulated": bool(result.get("simulated")),
        "arms": [
            {
                "name": journal.clean_text(arm["name"], 80),
                "kind": journal.clean_text(arm.get("kind"), 20),
                "risk": journal.clean_text(arm.get("risk"), 20),
                "runs": summary["n"],
                "successes": summary["successes"],
                "success_rate": summary["rate"],
                "mean_cost_usd": (summary["cost"] or {}).get("mean"),
                "mean_duration_s": (summary["duration"] or {}).get("mean"),
            }
            for arm in result["arms"]
            for summary in [analysis["arms"][arm["name"]]]
        ],
        "verdicts": {c["name"]: c["verdict"] for c in analysis["comparisons"]},
        "recommendation": journal.clean_text(analysis["recommendation"]["text"], 400),
        "report": report_name,
        "task_kind": result.get("task_kind", "code"),
        "offer_id": result.get("offer_id"),
        "results_path": journal.data_ref(out_dir / "results.json") if out_dir else None,
        "progress_path": journal.data_ref(out_dir / "progress.json") if out_dir else None,
    }
