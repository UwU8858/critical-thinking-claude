#!/usr/bin/env python3
"""Measurement half of comparison mode: what a run changed and whether it worked.

Pure helpers with no Claude involved: take a snapshot of a project folder, diff two snapshots (files and
lines changed, unified diff, stored patch), run the verification command, and read test counts out of its
output. ``compare.py`` does the execution (arms, repetitions, ``claude -p``) and re-exports these names, so
``compare.snapshot`` and friends keep working.

Python 3.10+, standard library only.
"""

from __future__ import annotations

import difflib
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_results import visible_files  # noqa: E402

MAX_DIFF_CHARS = 30_000
MAX_SEED_FILE_BYTES = 1_000_000
MAX_PATCH_BYTES = 200 * 1024  # the stored diff of one run; longer ones are cut and marked truncated


def snapshot(root: Path) -> dict[str, bytes | None]:
    shot: dict[str, bytes | None] = {}
    for rel, full in visible_files(root).items():
        try:
            shot[rel] = full.read_bytes() if full.stat().st_size <= MAX_SEED_FILE_BYTES else None
        except OSError:
            shot[rel] = None
    return shot


def diff_snapshots(before: dict[str, bytes | None], after: dict[str, bytes | None]) -> dict:
    """Files and lines changed between two snapshots, plus unified diffs.

    ``diff`` is the short version kept inside results.json (30 000 characters). ``patch`` is the stored one
    (at most 200 KB; ``patch_truncated`` says when it was cut). ``files`` lists every changed path.
    """
    chunks: list[str] = []
    changed: list[dict] = []
    files = added = removed = 0
    for rel in sorted(set(before) | set(after)):
        old, new = before.get(rel, b""), after.get(rel, b"")
        if rel in before and rel in after and old == new:
            continue
        files += 1
        status = "added" if rel not in before else "deleted" if rel not in after else "modified"
        if (
            (old is None and rel in before)
            or (new is None and rel in after)
            or b"\x00" in (old or b"")[:4096]
            or b"\x00" in (new or b"")[:4096]
        ):
            changed.append({"path": rel, "status": status, "binary": True})
            chunks.append(f"Binary or large file changed: {rel}\n")
            continue
        changed.append({"path": rel, "status": status, "binary": False})
        old_lines = (old or b"").decode("utf-8", errors="replace").splitlines(keepends=True)
        new_lines = (new or b"").decode("utf-8", errors="replace").splitlines(keepends=True)
        header_old = f"a/{rel}" if rel in before else "/dev/null"
        header_new = f"b/{rel}" if rel in after else "/dev/null"
        diff = list(difflib.unified_diff(old_lines, new_lines, header_old, header_new, n=2))
        for line in diff:
            if line.startswith("+") and not line.startswith("+++"):
                added += 1
            elif line.startswith("-") and not line.startswith("---"):
                removed += 1
        for line in diff:
            chunks.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    text = "".join(chunks)
    patch, patch_truncated = text, False
    if len(patch.encode("utf-8")) > MAX_PATCH_BYTES:
        patch = (
            patch.encode("utf-8")[:MAX_PATCH_BYTES].decode("utf-8", errors="ignore")
            + f"\n... patch truncated at {MAX_PATCH_BYTES // 1024} KB ...\n"
        )
        patch_truncated = True
    short = text
    if len(short) > MAX_DIFF_CHARS:
        short = short[:MAX_DIFF_CHARS] + "\n... diff truncated ...\n"
    return {
        "files_changed": files,
        "lines_added": added,
        "lines_removed": removed,
        "diff": short,
        "patch": patch,
        "patch_truncated": patch_truncated,
        "patch_total_bytes": len(text.encode("utf-8")),
        "files": changed,
    }


def parse_test_counts(output: str) -> dict:
    """Passed and failed tests from the output of unittest or pytest. ``None`` when it cannot tell."""
    passed = failed = total = None
    ran = re.search(r"^Ran (\d+) tests?", output, re.M)  # unittest
    if ran:
        total = int(ran.group(1))
        bad = re.search(r"FAILED \(([^)]*)\)", output)
        failed = sum(int(n) for n in re.findall(r"(?:failures|errors)=(\d+)", bad.group(1))) if bad else 0
        passed = max(0, total - failed)
    else:  # pytest summary line
        summary = re.findall(r"(\d+) (passed|failed|errors?)\b", output.splitlines()[-1] if output.strip() else "")
        if summary:
            counts = {"passed": 0, "failed": 0}
            for number, word in summary:
                counts["passed" if word == "passed" else "failed"] += int(number)
            passed, failed = counts["passed"], counts["failed"]
            total = passed + failed
    return {"passed": passed, "failed": failed, "total": total}


def run_verification_full(
    trial: dict, project: Path, timeout: float = 300, env: dict[str, str] | None = None
) -> tuple[int, str, str]:
    """Exit code, a short tail for results.json and the last 20 000 characters of output (for counting tests).

    ``env`` is the environment of the command; compare.py passes a short allow-list, without your tokens."""
    env = dict(os.environ if env is None else env, PYTHONDONTWRITEBYTECODE="1")
    try:
        done = subprocess.run(trial["verify_argv"], cwd=project, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return (-9, "verification timed out", "")
    except OSError as exc:
        message = f"verification command could not start: {exc.__class__.__name__}"
        return (127, message, "")
    output = (done.stdout + done.stderr).strip()
    tail = "\n".join(output.splitlines()[-15:])
    return (done.returncode, tail[-1500:], output[-20_000:])


def run_verification(trial: dict, project: Path, timeout: float = 300, env: dict[str, str] | None = None) -> tuple[int, str]:
    code, tail, _ = run_verification_full(trial, project, timeout, env)
    return (code, tail)
