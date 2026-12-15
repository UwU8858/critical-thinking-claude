#!/usr/bin/env python3
"""Comparison mode: measure what a skill or plugin changes against using nothing.

Reads a ``trial.json`` (a small representative task, a seed project, a verification command that defines
success, and the arms to compare: ``baseline`` plus candidates). Every run copies the seed to an isolated
temporary folder, installs the candidate, runs ``claude -p`` with a small tool set, then runs the
verification command and records success, duration, cost or tokens, and the diff.

Safety, in this order:

1. Every candidate is scanned with ``scan_skill.py`` first. A ``high`` risk candidate is never run.
2. Nothing runs without ``--yes``. Without it the script prints the estimate (runs x approximate cost)
   and exits with code 3.
3. Claude gets only Read, Edit, Write, Skill and Bash restricted to the verification command, and
   ``--permission-mode dontAsk`` denies everything else. The verification command and the candidate's
   own hooks and scripts still execute on this machine: **a scan is not a guarantee.** Use a container
   or a throw-away VM for candidates you do not trust.

The Claude command is injectable for tests: set ``CT_CLAUDE_BIN`` (a command line, for example
``python3 fake_claude.py``) or pass ``claude_cmd`` / ``runner`` to :func:`run_trial`.

Exit codes: 0 done, 2 bad trial or usage, 3 needs ``--yes`` (estimate printed), 4 nothing to compare,
5 estimate above the trial budget, 6 Claude binary not found.

Python 3.10+, standard library only.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import journal  # noqa: E402
import safepath  # noqa: E402
import scan_skill  # noqa: E402
import stats  # noqa: E402

SCHEMA_VERSION = 1
DEFAULT_REPETITIONS = 3
DEFAULT_MODEL = "haiku"  # the cheapest model that can solve a small task
DEFAULT_TIMEOUT_S = 600
CLAUDE_TOOLS = ("Read", "Edit", "Write", "Skill")  # Bash is added, limited to the verification command
IGNORED_NAMES = {".git", ".claude", "__pycache__", ".pytest_cache", ".mypy_cache", "node_modules", ".venv"}
MAX_DIFF_CHARS = 30_000
MAX_SEED_FILE_BYTES = 1_000_000
MAX_PATCH_BYTES = 200 * 1024            # the stored diff of one run; longer ones are cut and marked truncated
MAX_CHANGED_FILES_LISTED = 500
ARTIFACT_EXTENSIONS = {".html": "text/html", ".htm": "text/html", ".css": "text/css", ".svg": "image/svg+xml",
                       ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
                       ".webp": "image/webp", ".ico": "image/x-icon", ".avif": "image/avif"}
ENTRY_EXTENSIONS = (".html", ".htm", ".svg")
MAX_ARTIFACT_FILE_BYTES = 1_000_000
MAX_ARTIFACT_TOTAL_BYTES = 3_000_000
MAX_ARTIFACT_FILES = 60
TASK_KINDS = ("code", "design")

# Rough dollars per run for a small task (about 5 to 10 turns, a few small files). A planning number, not a
# quote: the haiku figure is rounded up from measured runs (about 0.004 each), the others are scaled by price
# and meant as generous upper bounds. The real cost is always measured and reported afterwards.
RUN_COST_ESTIMATE_USD = {"haiku": 0.02, "sonnet": 0.08, "opus": 0.40, "fable": 0.60}
UNKNOWN_MODEL_ESTIMATE_USD = 0.30

EXIT_NEEDS_YES, EXIT_NOTHING_TO_COMPARE, EXIT_OVER_BUDGET, EXIT_NO_CLAUDE = 3, 4, 5, 6


class TrialError(ValueError):
    """The trial file or one of its folders is not usable."""


# --------------------------------------------------------------------------- trial file


def load_trial(path: str | Path) -> dict:
    path = Path(path).expanduser().resolve()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TrialError(f"cannot read trial file: {exc}") from exc
    if not isinstance(data, dict):
        raise TrialError("trial.json must contain a JSON object")
    base = path.parent

    task = data.get("task")
    if not isinstance(task, str) or not task.strip():
        raise TrialError("'task' must be a non-empty prompt")
    verify = data.get("verify")
    if not isinstance(verify, str) or not verify.strip():
        raise TrialError("'verify' must be a command such as \"python3 -m unittest\" (exit code 0 = success)")
    try:
        verify_argv = shlex.split(verify)
    except ValueError as exc:
        raise TrialError(f"'verify' cannot be parsed: {exc}") from exc
    if not verify_argv:
        raise TrialError("'verify' is empty")

    task_kind = data.get("kind") or "code"
    if task_kind not in TASK_KINDS:
        raise TrialError("'kind' must be \"code\" or \"design\"")
    entry = data.get("entry")
    if task_kind == "design":
        if not isinstance(entry, str) or not safepath.is_safe(base, entry) \
                or not entry.lower().endswith(ENTRY_EXTENSIONS):
            raise TrialError("a design trial needs 'entry': a relative .html, .htm or .svg path such as index.html")
    else:
        entry = None
    offer_id = data.get("offer_id")
    if offer_id is not None and not journal.valid_offer_id(offer_id):
        raise TrialError("'offer_id' is not a valid offer id")

    seed = (base / str(data.get("seed_dir", ""))).resolve()
    if not data.get("seed_dir") or not seed.is_dir():
        raise TrialError("'seed_dir' must be an existing folder (relative to trial.json)")

    repetitions = data.get("repetitions", DEFAULT_REPETITIONS)
    if not isinstance(repetitions, int) or isinstance(repetitions, bool) or not 1 <= repetitions <= 50:
        raise TrialError("'repetitions' must be an integer between 1 and 50")
    model = data.get("model") or DEFAULT_MODEL
    if not isinstance(model, str):
        raise TrialError("'model' must be a string")
    timeout = data.get("timeout_s", DEFAULT_TIMEOUT_S)
    if not isinstance(timeout, (int, float)) or timeout <= 0:
        raise TrialError("'timeout_s' must be a positive number")
    budget = data.get("budget_usd")
    if budget is not None and (not isinstance(budget, (int, float)) or budget <= 0):
        raise TrialError("'budget_usd' must be a positive number")

    raw_arms = data.get("arms")
    if not isinstance(raw_arms, list) or not raw_arms:
        raise TrialError("'arms' must be a list that starts with the baseline")
    arms: list[dict] = []
    seen: set[str] = set()
    for raw in raw_arms:
        if not isinstance(raw, dict) or not isinstance(raw.get("name"), str) or not raw["name"].strip():
            raise TrialError("every arm needs a 'name'")
        name = raw["name"].strip()
        kind = raw.get("kind") or ("baseline" if name == "baseline" else None)
        if kind not in ("baseline", "skill", "plugin"):
            raise TrialError(f"arm '{name}': 'kind' must be baseline, skill or plugin")
        if name in seen:
            raise TrialError(f"duplicate arm name '{name}'")
        seen.add(name)
        arm = {"name": name, "kind": kind, "path": None}
        if kind != "baseline":
            target = (base / str(raw.get("path", ""))).resolve()
            if not raw.get("path") or not target.is_dir():
                raise TrialError(f"arm '{name}': 'path' must be an existing folder (relative to trial.json)")
            if kind == "skill" and not (target / "SKILL.md").is_file():
                raise TrialError(f"arm '{name}': a skill folder must contain SKILL.md")
            arm["path"] = target
        arms.append(arm)
    if "baseline" not in seen or arms[0]["name"] != "baseline" or arms[0]["kind"] != "baseline":
        raise TrialError("the first arm must be the baseline: {\"name\": \"baseline\"}")
    if len(arms) < 2:
        raise TrialError("add at least one candidate arm besides the baseline")

    return {
        "name": str(data.get("name") or path.parent.name or "trial")[:80],
        "task": task.strip(),
        "verify": verify.strip(),
        "verify_argv": verify_argv,
        "seed_dir": seed,
        "repetitions": repetitions,
        "model": model,
        "timeout_s": float(timeout),
        "budget_usd": float(budget) if budget is not None else None,
        "arms": arms,
        "simulated": bool(data.get("simulated", False)),
        "task_kind": task_kind,
        "entry": entry,
        "offer_id": offer_id,
        "lang": data.get("lang") if data.get("lang") in stats.TEXT else "en",
    }


# --------------------------------------------------------------------------- safety and estimate


def vet_arms(trial: dict) -> list[dict]:
    """Scan every candidate. Sets ``risk``, ``score`` and ``blocked`` on the arm (high risk is blocked)."""
    for arm in trial["arms"]:
        arm["risk"], arm["score"], arm["blocked"], arm["block_reason"] = "none", 0, False, ""
        if arm["kind"] == "baseline":
            continue
        result = scan_skill.scan_path(arm["path"])
        arm["risk"], arm["score"] = result["risk"], result["score"]
        arm["scan_counts"] = result["counts"]
        if result["risk"] == "high":
            arm["blocked"] = True
            arm["block_reason"] = "scan_skill.py reported high risk; the candidate was not run"
    return trial["arms"]


def cost_per_run_estimate(model: str, override: float | None = None) -> float:
    if override is not None:
        return override
    lowered = model.lower()
    for key, value in RUN_COST_ESTIMATE_USD.items():
        if key in lowered:
            return value
    return UNKNOWN_MODEL_ESTIMATE_USD


def build_estimate(trial: dict, cost_override: float | None = None) -> dict:
    per_run = cost_per_run_estimate(trial["model"], cost_override)
    runnable = [a for a in trial["arms"] if not a["blocked"]]
    runs = len(runnable) * trial["repetitions"]
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "comparison-estimate",
        "name": trial["name"],
        "model": trial["model"],
        "repetitions": trial["repetitions"],
        "arms": [{"name": a["name"], "kind": a["kind"], "risk": a["risk"], "blocked": a["blocked"]}
                 for a in trial["arms"]],
        "runs": runs,
        "approx_cost_per_run_usd": per_run,
        "approx_total_usd": round(runs * per_run, 2),
        "budget_usd": trial["budget_usd"],
        "note": "Rough planning number for a small task; the real cost is measured and reported afterwards.",
    }


# --------------------------------------------------------------------------- files and diffs


def _visible_files(root: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_NAMES and not Path(current, d).is_symlink())
        for name in sorted(files):
            full = Path(current, name)
            if full.is_symlink() or name.endswith((".pyc", ".pyo")):
                continue
            found[full.relative_to(root).as_posix()] = full
    return found


def copy_tree(source: Path, destination: Path, skip: set[str] | None = None) -> None:
    """Copy regular files only. Symbolic links are skipped so a candidate cannot point outside its folder."""
    skip = skip or set()
    destination.mkdir(parents=True, exist_ok=True)
    for current, dirs, files in os.walk(source):
        dirs[:] = sorted(d for d in dirs if d not in skip and not Path(current, d).is_symlink())
        target_dir = destination / Path(current).relative_to(source)
        target_dir.mkdir(parents=True, exist_ok=True)
        for name in files:
            full = Path(current, name)
            if full.is_symlink() or name in skip:
                continue
            shutil.copy2(full, target_dir / name)


def snapshot(root: Path) -> dict[str, bytes | None]:
    shot: dict[str, bytes | None] = {}
    for rel, full in _visible_files(root).items():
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
        if (old is None and rel in before) or (new is None and rel in after) or b"\x00" in (old or b"")[:4096] \
                or b"\x00" in (new or b"")[:4096]:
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
        patch = patch.encode("utf-8")[:MAX_PATCH_BYTES].decode("utf-8", errors="ignore") \
            + f"\n... patch truncated at {MAX_PATCH_BYTES // 1024} KB ...\n"
        patch_truncated = True
    short = text
    if len(short) > MAX_DIFF_CHARS:
        short = short[:MAX_DIFF_CHARS] + "\n... diff truncated ...\n"
    return {"files_changed": files, "lines_added": added, "lines_removed": removed, "diff": short,
            "patch": patch, "patch_truncated": patch_truncated, "patch_total_bytes": len(text.encode("utf-8")),
            "files": changed}


def parse_test_counts(output: str) -> dict:
    """Passed and failed tests from the output of unittest or pytest. ``None`` when it cannot tell."""
    passed = failed = total = None
    ran = re.search(r"^Ran (\d+) tests?", output, re.M)                      # unittest
    if ran:
        total = int(ran.group(1))
        bad = re.search(r"FAILED \(([^)]*)\)", output)
        failed = sum(int(n) for n in re.findall(r"(?:failures|errors)=(\d+)", bad.group(1))) if bad else 0
        passed = max(0, total - failed)
    else:                                                                       # pytest summary line
        summary = re.findall(r"(\d+) (passed|failed|errors?)\b", output.splitlines()[-1] if output.strip() else "")
        if summary:
            counts = {"passed": 0, "failed": 0}
            for number, word in summary:
                counts["passed" if word == "passed" else "failed"] += int(number)
            passed, failed = counts["passed"], counts["failed"]
            total = passed + failed
    return {"passed": passed, "failed": failed, "total": total}


def scrub(text: str, *secrets: object) -> str:
    """Remove local folder names from text that ends up in a result file."""
    for secret in secrets:
        if secret:
            text = text.replace(str(secret), "<dir>")
    home = str(Path.home())
    return text.replace(home, "~") if home and home != "/" else text


# --------------------------------------------------------------------------- Claude


def claude_command() -> list[str]:
    """The command that starts Claude. Override with ``CT_CLAUDE_BIN`` (a command line)."""
    override = os.environ.get("CT_CLAUDE_BIN", "").strip()
    return shlex.split(override) if override else ["claude"]


def build_claude_args(trial: dict, arm: dict, budget_cap: float) -> list[str]:
    """Arguments after the binary name. The prompt goes on stdin (the tool lists are variadic)."""
    verify = trial["verify"]
    bash_rules = [f"Bash({verify})", f"Bash({verify} *)"]
    args = [
        "-p", "--output-format", "json",
        "--model", trial["model"],
        "--tools", ",".join(CLAUDE_TOOLS + ("Bash",)),
        "--allowedTools", ",".join(list(CLAUDE_TOOLS) + bash_rules),
        "--permission-mode", "dontAsk",          # anything not allowed above is denied, never asked
        "--setting-sources", "project",          # ignore the user's own settings, hooks, skills and plugins
        "--strict-mcp-config",                   # no MCP servers (and so no network tools)
        "--no-session-persistence",
        "--max-budget-usd", f"{budget_cap:g}",
    ]
    if arm["kind"] == "plugin":
        args += ["--plugin-dir", str(arm["path"])]
    return args


def build_prompt(trial: dict) -> str:
    return (f"{trial['task']}\n\nCheck your work by running exactly this command: {trial['verify']}\n"
            "It is the only shell command you can run. You have no network access.")


Runner = Callable[[list[str], str, Path, dict, float], "tuple[int, str, str]"]


def default_runner(command: list[str], prompt: str, cwd: Path, env: dict, timeout: float) -> tuple[int, str, str]:
    try:
        done = subprocess.run(command, input=prompt, cwd=cwd, env=env, capture_output=True, text=True,
                              timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        return (-9, out, "timeout")
    return (done.returncode, done.stdout, done.stderr)


def parse_claude_output(stdout: str) -> dict:
    """Metrics from ``--output-format json``. Missing fields stay ``None``; never raises."""
    try:
        data = json.loads(stdout)
    except ValueError:
        return {"parsed": False}
    if isinstance(data, list):  # some versions print the event list; the result is the last item
        data = next((x for x in reversed(data) if isinstance(x, dict) and x.get("type") == "result"), {})
    if not isinstance(data, dict):
        return {"parsed": False}
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}

    def number(value: object) -> float | None:
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    inputs = sum(number(usage.get(k)) or 0 for k in
                 ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    return {
        "parsed": True,
        "cost_usd": number(data.get("total_cost_usd")),
        "api_duration_s": (number(data.get("duration_api_ms")) or 0) / 1000 if data.get("duration_api_ms") else None,
        "num_turns": data.get("num_turns") if isinstance(data.get("num_turns"), int) else None,
        "input_tokens": int(inputs) if usage else None,
        "output_tokens": int(number(usage.get("output_tokens")) or 0) if usage else None,
        "is_error": bool(data.get("is_error")),
        "subtype": data.get("subtype") if isinstance(data.get("subtype"), str) else None,
    }


def run_verification_full(trial: dict, project: Path, timeout: float = 300) -> tuple[int, str, str]:
    """Exit code, a short tail for results.json and the last 20 000 characters of output (for counting tests)."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    try:
        done = subprocess.run(trial["verify_argv"], cwd=project, env=env, capture_output=True, text=True,
                              timeout=timeout)
    except subprocess.TimeoutExpired:
        return (-9, "verification timed out", "")
    except OSError as exc:
        message = f"verification command could not start: {exc.__class__.__name__}"
        return (127, message, "")
    output = (done.stdout + done.stderr).strip()
    tail = "\n".join(output.splitlines()[-15:])
    return (done.returncode, tail[-1500:], output[-20_000:])


def run_verification(trial: dict, project: Path, timeout: float = 300) -> tuple[int, str]:
    code, tail, _ = run_verification_full(trial, project, timeout)
    return (code, tail)


def collect_artifacts(project: Path, before: dict[str, bytes | None], entry: str | None,
                      dest_root: Path, dest_rel: str) -> dict:
    """Copy the web files a design run produced into ``<dest_root>/<dest_rel>/``.

    Only html, css, svg and images; regular files only (no symbolic links); size caps per file, in total and
    in count. Nothing executable is copied. Returns the ``artifacts`` list and the ``entry`` reference.
    """
    found: list[dict] = []
    total = 0
    skipped = 0
    for rel, full in _visible_files(project).items():
        ext = Path(rel).suffix.lower()
        if ext not in ARTIFACT_EXTENSIONS:
            continue
        try:
            resolved = full.resolve()
            resolved.relative_to(project.resolve())
            size = full.stat().st_size
            if size > MAX_ARTIFACT_FILE_BYTES or total + size > MAX_ARTIFACT_TOTAL_BYTES \
                    or len(found) >= MAX_ARTIFACT_FILES:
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
        found.append({"path": target, "name": rel, "bytes": len(data), "type": ARTIFACT_EXTENSIONS[ext],
                      "changed": before.get(rel, b"\0") != data,
                      "scripts": ext in (".html", ".htm", ".svg") and (b"<script" in low or b"javascript:" in low
                                                                          or re.search(rb"\bon[a-z]+\s*=", low) is not None)})
    entry_path = next((a["path"] for a in found if entry and a["name"] == entry), None)
    return {"artifacts": found, "entry": entry_path, "artifacts_skipped": skipped}


def install_arm(arm: dict, project: Path) -> None:
    if arm["kind"] == "skill":
        name = "".join(c if c.isalnum() or c in "-_" else "-" for c in arm["path"].name) or "candidate-skill"
        copy_tree(arm["path"], project / ".claude" / "skills" / name, skip={".git"})


def run_one(trial: dict, arm: dict, rep: int, scratch: Path, claude_cmd: list[str], runner: Runner,
            budget_cap: float, journal_dir: Path, out_dir: Path | None = None) -> dict:
    project = scratch / f"{arm['slug']}-{rep}" / "project"
    copy_tree(trial["seed_dir"], project, skip={".git"})
    install_arm(arm, project)
    before = snapshot(project)

    env = dict(os.environ, CT_JOURNAL_DIR=str(journal_dir))  # a candidate's hooks must not write to the real journal
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    started = time.monotonic()
    code, out, err = runner(claude_cmd + build_claude_args(trial, arm, budget_cap), build_prompt(trial),
                            project, env, trial["timeout_s"])
    duration = time.monotonic() - started

    metrics = parse_claude_output(out)
    after = snapshot(project)
    changes = diff_snapshots(before, after)
    verify_code, verify_tail, verify_full = run_verification_full(trial, project)

    error = None
    if err == "timeout" and code == -9:
        error = "claude timed out"
    elif code != 0 and not metrics.get("parsed"):
        error = f"claude exited with code {code}: {scrub(err.strip()[-300:], scratch)}"
    elif metrics.get("is_error"):
        error = f"claude reported an error ({metrics.get('subtype') or 'unknown'})"

    outputs = {"dir": None, "diff_path": None, "diff_truncated": changes["patch_truncated"], "diff_bytes": 0,
               "changed_files": [{"path": f["path"], "status": f["status"]}
                                 for f in changes["files"][:MAX_CHANGED_FILES_LISTED]],
               "changed_files_truncated": len(changes["files"]) > MAX_CHANGED_FILES_LISTED,
               "tests": {"command": trial["verify"], **parse_test_counts(scrub(verify_full, project, scratch))},
               "artifacts": [], "entry": None}
    if out_dir is not None:
        outputs.update(write_run_outputs(trial, arm, rep, out_dir, project, before, changes,
                                         scrub(changes["patch"], project, scratch)))

    return {
        "rep": rep,
        "success": verify_code == 0,
        "verify_exit": verify_code,
        "verify_tail": scrub(verify_tail, project, scratch),
        "duration_s": round(duration, 3),
        "api_duration_s": metrics.get("api_duration_s"),
        "cost_usd": metrics.get("cost_usd"),
        "input_tokens": metrics.get("input_tokens"),
        "output_tokens": metrics.get("output_tokens"),
        "num_turns": metrics.get("num_turns"),
        "files_changed": changes["files_changed"],
        "lines_added": changes["lines_added"],
        "lines_removed": changes["lines_removed"],
        "diff": scrub(changes["diff"], project, scratch),
        "outputs": outputs,
        "claude_exit": code,
        "error": error,
    }


def write_run_outputs(trial: dict, arm: dict, rep: int, out_dir: Path, project: Path,
                      before: dict[str, bytes | None], changes: dict, patch: str) -> dict:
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


def run_trial(trial: dict, claude_cmd: list[str] | None = None, runner: Runner | None = None,
              budget_cap: float | None = None, keep: bool = False, progress: Callable[[str], None] | None = None,
              out_dir: Path | None = None) -> dict:
    """Run every non-blocked arm ``repetitions`` times (interleaved) and return a ``comparison-result``.

    With ``out_dir`` it also stores each run's outputs there and keeps ``progress.json`` up to date.
    """
    claude_cmd = claude_cmd or claude_command()
    runner = runner or default_runner
    note = progress or (lambda message: None)
    if budget_cap is None:
        budget_cap = max(0.25, round(5 * cost_per_run_estimate(trial["model"]), 2))
    used_slugs: set[str] = set()
    for arm in trial["arms"]:
        arm["slug"] = safepath.slug(arm["name"], used_slugs, "arm")

    runnable = [a for a in trial["arms"] if not a["blocked"]]
    state = {
        "schema_version": SCHEMA_VERSION, "kind": "comparison-progress", "state": "running",
        "offer_id": trial.get("offer_id"), "name": trial["name"], "started_at": journal.now_iso(),
        "updated_at": journal.now_iso(), "elapsed_s": 0.0, "runs_total": len(runnable) * trial["repetitions"],
        "runs_done": 0, "current": None, "cost_usd_so_far": 0.0, "runs": [],
    }
    clock = time.monotonic()

    def publish(**changes: object) -> None:
        state.update(changes)
        state["updated_at"] = journal.now_iso()
        state["elapsed_s"] = round(time.monotonic() - clock, 2)
        write_progress(out_dir, state)

    publish()
    scratch = Path(tempfile.mkdtemp(prefix="ct-compare-"))
    journal_dir = scratch / "journal"
    journal_dir.mkdir()
    results = {a["name"]: [] for a in trial["arms"]}
    try:
        seed_code, _ = run_verification(trial, _fresh_copy(trial, scratch))
        warnings = []
        if seed_code == 0:
            warnings.append("The verification command already passes on the seed project: the task cannot "
                            "show any difference.")
        for rep in range(1, trial["repetitions"] + 1):
            for arm in trial["arms"]:
                if arm["blocked"]:
                    continue
                note(f"run {arm['name']} #{rep}")
                publish(current={"arm": arm["name"], "rep": rep, "status": "running"})
                run = run_one(trial, arm, rep, scratch, claude_cmd, runner, budget_cap, journal_dir, out_dir)
                results[arm["name"]].append(run)
                state["runs"].append({"arm": arm["name"], "rep": rep, "status": "error" if run["error"] else "done",
                                      "success": run["success"], "duration_s": run["duration_s"],
                                      "cost_usd": run["cost_usd"]})
                publish(runs_done=state["runs_done"] + 1, current=None,
                        cost_usd_so_far=round(state["cost_usd_so_far"] + (run["cost_usd"] or 0), 6))
    except BaseException:
        publish(state="failed", current=None)
        raise
    finally:
        if not keep:
            shutil.rmtree(scratch, ignore_errors=True)

    document = {
        "schema_version": SCHEMA_VERSION,
        "kind": "comparison-result",
        "generated_at": journal.now_iso(),
        "name": trial["name"],
        "task": trial["task"],
        "task_kind": trial["task_kind"],
        "entry": trial["entry"],
        "offer_id": trial.get("offer_id"),
        "verify": trial["verify"],
        "model": trial["model"],
        "repetitions": trial["repetitions"],
        "simulated": trial["simulated"],
        "lang": trial["lang"],
        "warnings": warnings,
        "arms": [{
            "name": a["name"], "kind": a["kind"], "folder": a["path"].name if a["path"] else None,
            "dir": a["slug"],
            "risk": a["risk"], "score": a["score"], "blocked": a["blocked"], "block_reason": a["block_reason"],
            "runs": results[a["name"]],
        } for a in trial["arms"]],
    }
    document["analysis"] = stats.analyze(document)
    if out_dir is not None:  # results first, then "done": a reader that sees "done" can open results.json
        write_json_atomic(out_dir / "results.json", document)
    publish(state="done", current=None)
    return document


def write_json_atomic(path: Path, document: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _fresh_copy(trial: dict, scratch: Path) -> Path:
    project = scratch / "preflight" / "project"
    copy_tree(trial["seed_dir"], project, skip={".git"})
    return project


# --------------------------------------------------------------------------- journal record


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
        "arms": [{
            "name": journal.clean_text(arm["name"], 80),
            "kind": journal.clean_text(arm.get("kind"), 20),
            "risk": journal.clean_text(arm.get("risk"), 20),
            "runs": summary["n"],
            "successes": summary["successes"],
            "success_rate": summary["rate"],
            "mean_cost_usd": (summary["cost"] or {}).get("mean"),
            "mean_duration_s": (summary["duration"] or {}).get("mean"),
        } for arm in result["arms"] for summary in [analysis["arms"][arm["name"]]]],
        "verdicts": {c["name"]: c["verdict"] for c in analysis["comparisons"]},
        "recommendation": journal.clean_text(analysis["recommendation"]["text"], 400),
        "report": report_name,
        "task_kind": result.get("task_kind", "code"),
        "offer_id": result.get("offer_id"),
        "results_path": journal.data_ref(out_dir / "results.json") if out_dir else None,
        "progress_path": journal.data_ref(out_dir / "progress.json") if out_dir else None,
    }


# --------------------------------------------------------------------------- CLI


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="compare.py",
        description="Run a small trial: baseline versus candidate skills or plugins, with statistics and an "
                    "HTML report. Prints the estimate and exits unless --yes is given.",
        epilog="Candidates are scanned first and high-risk ones are never run. Claude is started with "
               "CT_CLAUDE_BIN (default: claude). Running third-party code is risky even after a clean scan: "
               "prefer a container.",
    )
    parser.add_argument("trial", help="path to trial.json")
    parser.add_argument("--yes", action="store_true", help="confirm and run (spends API credit)")
    parser.add_argument("--out", help="folder for results.json and report.html (default: <trial folder>/results)")
    parser.add_argument("--cost-per-run", type=float, default=None, help="override the per-run cost estimate (USD)")
    parser.add_argument("--budget-per-run", type=float, default=None,
                        help="hard cap per run, passed to claude --max-budget-usd (default: 5x the estimate, at least 0.25)")
    parser.add_argument("--lang", choices=sorted(stats.TEXT), default=None, help="report language (default: trial or en)")
    parser.add_argument("--keep", action="store_true", help="keep the temporary run folders for inspection")
    parser.add_argument("--no-record", action="store_true", help="do not save a summary in the local journal")
    parser.add_argument("--no-report", action="store_true", help="write results.json only")
    return parser


def _ref(path: Path) -> str:
    return journal.data_ref(path)


def set_offer(offer_id: str | None, **fields: object) -> None:
    """Update the offer this trial came from, if any. Never breaks a run."""
    if not offer_id or not journal.journaling_enabled():
        return
    try:
        journal.update_offer(offer_id, **fields)
    except (OSError, ValueError):
        pass


def dump(obj: object, stream=None) -> None:
    json.dump(obj, stream or sys.stdout, ensure_ascii=False, indent=2)
    (stream or sys.stdout).write("\n")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        trial = load_trial(args.trial)
    except TrialError as exc:
        dump({"ok": False, "error": str(exc)})
        return 2
    if args.lang:
        trial["lang"] = args.lang

    vet_arms(trial)
    estimate = build_estimate(trial, args.cost_per_run)
    candidates_left = [a for a in trial["arms"] if a["kind"] != "baseline" and not a["blocked"]]

    if not candidates_left:
        dump({"ok": False, "error": "no candidate can be run", "estimate": estimate,
              "blocked": [{"name": a["name"], "reason": a["block_reason"]} for a in trial["arms"] if a["blocked"]]})
        return EXIT_NOTHING_TO_COMPARE
    if not args.yes:
        estimate["status"] = "needs-confirmation"
        estimate["message"] = "Nothing was run. Repeat the command with --yes to run it and spend the credit."
        dump(estimate)
        return EXIT_NEEDS_YES
    if trial["budget_usd"] is not None and estimate["approx_total_usd"] > trial["budget_usd"]:
        estimate["status"] = "over-budget"
        dump(estimate)
        return EXIT_OVER_BUDGET

    claude_cmd = claude_command()
    if shutil.which(claude_cmd[0]) is None:
        dump({"ok": False, "error": f"Claude command not found: {claude_cmd[0]} (set CT_CLAUDE_BIN)"})
        return EXIT_NO_CLAUDE

    dump(estimate, sys.stderr)
    out_dir = Path(args.out).expanduser() if args.out else Path(args.trial).expanduser().resolve().parent / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    offer_id = trial.get("offer_id")
    set_offer(offer_id, status="running", started_at=journal.now_iso(), progress_path=_ref(out_dir / "progress.json"))
    try:
        result = run_trial(trial, claude_cmd=claude_cmd, budget_cap=args.budget_per_run, keep=args.keep,
                           progress=lambda m: print(m, file=sys.stderr, flush=True), out_dir=out_dir)
    except BaseException as exc:
        set_offer(offer_id, status="failed", error=journal.clean_text(f"{exc.__class__.__name__}: {exc}", 200))
        raise
    report_name = None
    if not args.no_report:
        import report_html
        report_name = "report.html"
        (out_dir / report_name).write_text(report_html.render(result, results_dir=out_dir), encoding="utf-8")
    recorded = False
    if not args.no_record and journal.journaling_enabled():
        try:
            journal.append_jsonl(journal.COMPARISONS_FILE, journal_entry(result, report_name, out_dir))
            recorded = True
        except OSError:
            pass
    ran = [r for a in result["arms"] for r in a["runs"]]
    measured = [r["cost_usd"] for r in ran if r.get("cost_usd") is not None]
    every_run_failed = bool(ran) and all(r["error"] for r in ran)
    set_offer(offer_id, status="failed" if every_run_failed else "done", finished_at=journal.now_iso(),
              measured_cost_usd=round(sum(measured), 4) if measured else None, results_path=_ref(out_dir / "results.json"), report_path=_ref(out_dir / report_name) if report_name else None,
              error="every run ended in an error" if every_run_failed else None)

    dump({
        "ok": True,
        "results": str(out_dir / "results.json"),
        "report": str(out_dir / report_name) if report_name else None,
        "progress": str(out_dir / "progress.json"),
        "offer_id": offer_id,
        "recorded_in_journal": recorded,
        "measured_cost_usd": round(sum(measured), 4) if measured else None,
        "verdicts": {c["name"]: c["label"] for c in result["analysis"]["comparisons"]},
        "recommendation": result["analysis"]["recommendation"]["text"],
        "warnings": result["warnings"],
    })
    return 0


if __name__ == "__main__":
    sys.exit(main())
