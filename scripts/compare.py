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
3. Claude gets Read, Edit and Write limited to the trial folder, Skill, and Bash limited to the
   verification command; ``--permission-mode dontAsk`` denies everything else. Reads and writes outside
   the trial folder are refused three ways (path-scoped rules, the block-outside settings and deny rules
   for credential files). The copy of the candidate that is tested has its ``allowed-tools`` removed and
   its load-time shell commands switched off, so it cannot grant itself more.
4. Claude and the verification command get a short list of environment variables, not yours: tokens of
   other tools stay out. Files that look like secrets (``.env``, keys) are not copied from the seed.

What this does NOT contain: the verification command runs whatever is in the trial folder, including code
Claude wrote there during the run, with your user's rights and with network access, and a candidate's own
hooks run too. A candidate can steer Claude into writing code that the verification then runs. **A scan
is not a guarantee.** Use a container or a throw-away VM for candidates you do not trust.

The measuring half (snapshots, diffs, running the verification command, counting tests) lives in
``measure.py``; its names are re-exported here.

The Claude command is injectable for tests: set ``CT_CLAUDE_BIN`` (a command line, for example
``python3 fake_claude.py``) or pass ``claude_cmd`` / ``runner`` to :func:`run_trial`.

Exit codes: 0 done, 2 bad trial or usage, 3 needs ``--yes`` (estimate printed), 4 nothing to compare,
5 estimate above the trial budget, 6 Claude binary not found, 7 it ran but nothing could be measured
(every run ended in an error, for example Claude is not logged in).

Python 3.10+, standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import journal  # noqa: E402
import safepath  # noqa: E402
import scan_skill  # noqa: E402
import stats  # noqa: E402
from compare_results import (  # noqa: E402,F401  (re-exported: other scripts and tests use them from here)
    ARTIFACT_EXTENSIONS,
    IGNORED_NAMES,
    MAX_ARTIFACT_FILE_BYTES,
    MAX_ARTIFACT_FILES,
    MAX_ARTIFACT_TOTAL_BYTES,
    collect_artifacts,
    journal_entry,
    visible_files,
    write_json_atomic,
    write_progress,
    write_run_outputs,
)
from measure import (  # noqa: E402,F401  (re-exported: other scripts and tests use them from here)
    MAX_DIFF_CHARS,
    MAX_PATCH_BYTES,
    MAX_SEED_FILE_BYTES,
    diff_snapshots,
    parse_test_counts,
    run_verification,
    run_verification_full,
    snapshot,
)

SCHEMA_VERSION = 1
DEFAULT_REPETITIONS = 3
DEFAULT_MODEL = "haiku"  # the cheapest model that can solve a small task
DEFAULT_TIMEOUT_S = 600
CLAUDE_TOOLS = ("Read", "Edit", "Write", "Skill")  # Bash is added, limited to the verification command
FILE_TOOLS = ("Read", "Edit", "Write")  # pre-approved inside the trial folder only: Read(./**), never bare Read
# Refused in every permission mode, on top of the path-scoped rules (older Claude Code versions read a
# scoped file rule as the bare tool name, so the rules alone are not enough).
TRIAL_SETTINGS = {
    "permissions": {"blockReadsOutsideWorkingDirectories": True, "blockWritesOutsideWorkingDirectories": True},
    "disableSkillShellExecution": True,  # !`command` lines in the candidate are not run
}
DENIED_READS = (
    ".ssh/**", ".aws/**", ".gnupg/**", ".kube/**", ".config/gh/**", ".config/gcloud/**", ".docker/config.json", ".netrc",
    ".npmrc", ".pypirc", ".git-credentials", ".claude.json*", ".credentials.json", ".env", ".env.*", "*.pem", "*.key",
    "*.p12", "*.pfx", "id_rsa*", "id_ed25519*", "id_ecdsa*",
)  # fmt: skip
MAX_CHANGED_FILES_LISTED = 500
ENTRY_EXTENSIONS = (".html", ".htm", ".svg")
TASK_KINDS = ("code", "design")

# Rough dollars per run for a small task (about 5 to 10 turns, a few small files). A planning number, not a
# quote: the haiku figure is rounded up from measured runs (about 0.004 each), the others are scaled by price
# and meant as generous upper bounds. The real cost is always measured and reported afterwards.
RUN_COST_ESTIMATE_USD = {"haiku": 0.02, "sonnet": 0.08, "opus": 0.40, "fable": 0.60}
UNKNOWN_MODEL_ESTIMATE_USD = 0.30

EXIT_NEEDS_YES, EXIT_NOTHING_TO_COMPARE, EXIT_OVER_BUDGET, EXIT_NO_CLAUDE, EXIT_NOT_MEASURED = 3, 4, 5, 6, 7
MAX_FAILED_STARTS = 2  # runs in which Claude itself failed, with none that worked: stop instead of repeating it

# Environment: what Claude and the verification command receive. Everything else in your environment
# (tokens of other tools, cloud keys, database URLs) is left out. CT_TRIAL_ENV=NAME,PREFIX_* adds more.
ENV_PASSED = {
    "PATH", "HOME", "USER", "USERNAME", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TERM", "COLORTERM", "NO_COLOR", "TZ",
    "TMPDIR", "TEMP", "TMP", "PWD", "SHLVL", "HOSTNAME", "DISPLAY", "WAYLAND_DISPLAY", "WSL_DISTRO_NAME", "CI",
    "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "WINDIR", "OS", "APPDATA", "LOCALAPPDATA", "USERPROFILE",
    "HOMEDRIVE", "HOMEPATH", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "COMMONPROGRAMFILES",
    "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE",
    "NODE_EXTRA_CA_CERTS", "CURL_CA_BUNDLE",
    "PYTHONPATH", "PYTHONHOME", "PYTHONIOENCODING", "PYTHONUTF8", "VIRTUAL_ENV", "CONDA_PREFIX", "CONDA_DEFAULT_ENV",
    "PYENV_ROOT", "NODE_PATH", "NODE_ENV", "NODE_OPTIONS", "NVM_DIR", "NVM_BIN", "VOLTA_HOME", "PNPM_HOME",
    "BUN_INSTALL", "DENO_DIR", "JAVA_HOME", "GOPATH", "GOROOT", "GOCACHE", "CARGO_HOME", "RUSTUP_HOME", "GEM_HOME",
    "GEM_PATH", "RBENV_ROOT", "DOTNET_ROOT", "ANDROID_HOME", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH",
}  # fmt: skip
ENV_PASSED_PREFIXES = ("LC_", "XDG_")
# Only Claude gets these (it needs its own login); the verification command does not.
ENV_CLAUDE_PREFIXES = ("ANTHROPIC_", "CLAUDE_")
# ...except what belongs to the Claude Code session that started this script (its id, its message channel):
# the Claude of the trial is a separate, fresh process.
ENV_SESSION_ONLY = re.compile(
    r"^CLAUDE_(?:CODE_(?:MESSAGING|SESSION|CHILD|BRIDGE|ENTRYPOINT|EXECPATH|STARTER|PERSONS)|PID$|PLUGIN_|PROJECT_DIR$|ENV_FILE$)"
)
ENV_CLOUD_PREFIXES = {"CLAUDE_CODE_USE_BEDROCK": ("AWS_",), "CLAUDE_CODE_USE_VERTEX": ("GOOGLE_", "CLOUD_ML_", "GCLOUD_")}
SECRET_ENV_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH|COOKIE|DSN|DATABASE_URL", re.IGNORECASE)
MIN_SECRET_LENGTH = 8

# Files that are never copied from a seed folder: they usually hold real credentials.
SECRET_FILE = re.compile(
    r"^(?:\.env(?:\..*)?|\.envrc|.*\.(?:pem|key|p12|pfx|jks|keystore)|\.npmrc|\.netrc|\.pypirc|\.git-credentials|"
    r"id_(?:rsa|dsa|ecdsa|ed25519)|\.?credentials\.json|\.claude\.json)$",
    re.IGNORECASE,
)
SAFE_ENV_FILES = {".env.example", ".env.sample", ".env.template", ".env.dist", ".env.defaults"}
SECRET_FOLDERS = {".ssh", ".aws", ".gnupg", ".kube"}


class TrialError(ValueError):
    """The trial file or one of its folders is not usable."""


# --------------------------------------------------------------------------- trial file


def _read_trial_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TrialError(f"cannot read trial file: {exc}") from exc
    if not isinstance(data, dict):
        raise TrialError("trial.json must contain a JSON object")
    return data


def _check_task(data: dict) -> str:
    task = data.get("task")
    if not isinstance(task, str) or not task.strip():
        raise TrialError("'task' must be a non-empty prompt")
    return task.strip()


def _check_verify(data: dict) -> tuple[str, list[str]]:
    verify = data.get("verify")
    if not isinstance(verify, str) or not verify.strip():
        raise TrialError("'verify' must be a command such as \"python3 -m unittest\" (exit code 0 = success)")
    try:
        verify_argv = split_command(verify)
    except ValueError as exc:
        raise TrialError(f"'verify' cannot be parsed: {exc}") from exc
    if not verify_argv:
        raise TrialError("'verify' is empty")
    return verify.strip(), verify_argv


def _check_kind_and_entry(data: dict, base: Path) -> tuple[str, str | None]:
    task_kind = data.get("kind") or "code"
    if task_kind not in TASK_KINDS:
        raise TrialError('\'kind\' must be "code" or "design"')
    if task_kind != "design":
        return task_kind, None
    entry = data.get("entry")
    if not isinstance(entry, str) or not safepath.is_safe(base, entry) or not entry.lower().endswith(ENTRY_EXTENSIONS):
        raise TrialError("a design trial needs 'entry': a relative .html, .htm or .svg path such as index.html")
    return task_kind, entry


def _check_offer_id(data: dict) -> str | None:
    offer_id = data.get("offer_id")
    if offer_id is not None and not journal.valid_offer_id(offer_id):
        raise TrialError("'offer_id' is not a valid offer id")
    return offer_id


def _check_seed_dir(data: dict, base: Path) -> Path:
    seed = (base / str(data.get("seed_dir", ""))).resolve()
    if not data.get("seed_dir") or not seed.is_dir():
        raise TrialError("'seed_dir' must be an existing folder (relative to trial.json)")
    return seed


def _check_limits(data: dict) -> tuple[int, str, float, float | None]:
    """repetitions, model, timeout in seconds, optional budget in dollars."""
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
    return repetitions, model, float(timeout), float(budget) if budget is not None else None


def _check_arm(raw: object, base: Path, seen: set[str]) -> dict:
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
    return arm


def _check_arms(data: dict, base: Path) -> list[dict]:
    raw_arms = data.get("arms")
    if not isinstance(raw_arms, list) or not raw_arms:
        raise TrialError("'arms' must be a list that starts with the baseline")
    arms: list[dict] = []
    seen: set[str] = set()
    for raw in raw_arms:
        arms.append(_check_arm(raw, base, seen))
    if "baseline" not in seen or arms[0]["name"] != "baseline" or arms[0]["kind"] != "baseline":
        raise TrialError('the first arm must be the baseline: {"name": "baseline"}')
    if len(arms) < 2:
        raise TrialError("add at least one candidate arm besides the baseline")
    return arms


def load_trial(path: str | Path) -> dict:
    path = Path(path).expanduser().resolve()
    data = _read_trial_json(path)
    base = path.parent

    task = _check_task(data)
    verify, verify_argv = _check_verify(data)
    task_kind, entry = _check_kind_and_entry(data, base)
    offer_id = _check_offer_id(data)
    seed = _check_seed_dir(data, base)
    repetitions, model, timeout, budget = _check_limits(data)
    arms = _check_arms(data, base)

    return {
        "name": str(data.get("name") or path.parent.name or "trial")[:80],
        "task": task,
        "verify": verify,
        "verify_argv": verify_argv,
        "seed_dir": seed,
        "repetitions": repetitions,
        "model": model,
        "timeout_s": timeout,
        "budget_usd": budget,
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


def is_secret_file(name: str) -> bool:
    lowered = name.lower()
    return lowered not in SAFE_ENV_FILES and bool(SECRET_FILE.match(lowered))


def passed_names() -> tuple[set[str], tuple[str, ...]]:
    """Extra variable names (and ``PREFIX_*`` prefixes) the user asked to pass with ``CT_TRIAL_ENV``."""
    names: set[str] = set()
    prefixes: list[str] = []
    for item in os.environ.get("CT_TRIAL_ENV", "").split(","):
        item = item.strip()
        if item.endswith("*") and len(item) > 1:
            prefixes.append(item[:-1].upper())
        elif item:
            names.add(item.upper())
    return names, tuple(prefixes)


def trial_env(for_claude: bool, **extra: str) -> dict[str, str]:
    """The environment of a trial process: an allow-list, never a copy of yours."""
    names, prefixes = passed_names()
    prefixes += ENV_PASSED_PREFIXES
    if for_claude:
        prefixes += ENV_CLAUDE_PREFIXES
        for switch, cloud in ENV_CLOUD_PREFIXES.items():
            if os.environ.get(switch):
                prefixes += cloud
    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper() in names
        or ((key.upper() in ENV_PASSED or key.upper().startswith(prefixes)) and not ENV_SESSION_ONLY.match(key.upper()))
    }
    env.update(extra)
    return env


def secret_values() -> list[str]:
    """Values of your environment variables that look like secrets, longest first, to cut out of stored text."""
    values = {value for key, value in os.environ.items() if SECRET_ENV_NAME.search(key) and len(value) >= MIN_SECRET_LENGTH}
    return sorted(values, key=len, reverse=True)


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
        "arms": [{"name": a["name"], "kind": a["kind"], "risk": a["risk"], "blocked": a["blocked"]} for a in trial["arms"]],
        "runs": runs,
        "approx_cost_per_run_usd": per_run,
        "approx_total_usd": round(runs * per_run, 2),
        "budget_usd": trial["budget_usd"],
        "note": "Rough planning number for a small task; the real cost is measured and reported afterwards.",
    }


# --------------------------------------------------------------------------- files and diffs


def copy_tree(source: Path, destination: Path, skip: set[str] | None = None, leave_secrets: bool = False) -> list[str]:
    """Copy regular files only. Symbolic links are skipped so a candidate cannot point outside its folder.

    With ``leave_secrets`` (used for seed folders) files and folders that usually hold credentials
    (``.env``, ``*.pem``, ``.npmrc``, ``.ssh/``) are not copied; their relative paths are returned.
    """
    skip = skip or set()
    left: list[str] = []
    destination.mkdir(parents=True, exist_ok=True)
    for current, dirs, files in os.walk(source):
        relative = Path(current).relative_to(source)
        kept = []
        for name in sorted(dirs):
            if name in skip or Path(current, name).is_symlink():
                continue
            if leave_secrets and name in SECRET_FOLDERS:
                left.append((relative / name).as_posix() + "/")
                continue
            kept.append(name)
        dirs[:] = kept
        target_dir = destination / relative
        target_dir.mkdir(parents=True, exist_ok=True)
        for name in sorted(files):
            full = Path(current, name)
            if full.is_symlink() or name in skip:
                continue
            if leave_secrets and is_secret_file(name):
                left.append((relative / name).as_posix())
                continue
            shutil.copy2(full, target_dir / name)
    return left


def scrub(text: str, *secrets: object) -> str:
    """Remove local folder names, and the values of secret-looking environment variables, from text that
    ends up in a result file."""
    for secret in secrets:
        if secret:
            text = text.replace(str(secret), "<dir>")
    for value in secret_values():
        text = text.replace(value, "[REDACTED]")
    home = str(Path.home())
    return text.replace(home, "~") if home and home != "/" else text


def strip_allowed_tools(text: str) -> str:
    """A skill's frontmatter without ``allowed-tools``. Claude Code honours that field even with ``-p`` in a
    folder nobody trusted, so a candidate could pre-approve the shell for itself and undo the tool limits."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return text
    kept = [lines[0]]
    dropping = False
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() in ("---", "..."):
            return "\n".join(kept + lines[index:])
        if scan_skill.ALLOWED_TOOLS_KEY.match(line):
            dropping = True
        elif dropping and (line[:1] in (" ", "\t", "-", "]") or not line.strip()):
            continue
        else:
            dropping = False
            kept.append(line)
        if index > 400:
            break
    return text  # the frontmatter never closed: not frontmatter


def neutralize(folder: Path) -> None:
    """Remove ``allowed-tools`` from every Markdown file of the copy that is about to be tested."""
    for path in folder.rglob("*"):
        if path.suffix.lower() not in (".md", ".markdown") or path.is_symlink() or not path.is_file():
            continue
        try:
            if path.stat().st_size > MAX_SEED_FILE_BYTES:
                continue
            text = path.read_text(encoding="utf-8")
            cleaned = strip_allowed_tools(text)
            if cleaned != text:
                path.write_text(cleaned, encoding="utf-8")
        except (OSError, UnicodeError):
            continue


# --------------------------------------------------------------------------- Claude


def split_command(text: str, posix: bool | None = None) -> list[str]:
    """Split a command line. On Windows backslashes are path separators, so the POSIX rules would eat them
    (``C:\\Python\\python.exe`` must stay one piece)."""
    posix = os.name != "nt" if posix is None else posix
    parts = shlex.split(text, posix=posix)
    return [p[1:-1] if not posix and len(p) > 1 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]


def claude_command() -> list[str]:
    """The command that starts Claude. Override with ``CT_CLAUDE_BIN`` (a command line)."""
    override = os.environ.get("CT_CLAUDE_BIN", "").strip()
    return split_command(override) if override else ["claude"]


def build_claude_args(
    trial: dict, arm: dict, budget_cap: float, plugin_dir: Path | None = None, settings_file: Path | None = None
) -> list[str]:
    """Arguments after the binary name. The prompt goes on stdin (the tool lists are variadic).

    ``plugin_dir`` is the copy of a plugin arm made for this run (see :func:`install_arm`). ``settings_file`` holds
    ``TRIAL_SETTINGS``; a file, because JSON with its quotes does not survive every command wrapper on Windows."""
    verify = trial["verify"]
    allowed = [f"{tool}(./**)" for tool in FILE_TOOLS] + ["Skill", f"Bash({verify})", f"Bash({verify} *)"]
    denied = [f"Read(//**/{pattern})" for pattern in DENIED_READS]
    args = [
        "-p",
        "--output-format",
        "json",
        "--model",
        trial["model"],
        "--tools",
        ",".join(CLAUDE_TOOLS + ("Bash",)),
        "--allowedTools",
        ",".join(allowed),  # file tools only inside the trial folder: a bare "Read" would pre-approve any path
        "--disallowedTools",
        ",".join(denied),
        "--settings",
        str(settings_file) if settings_file else json.dumps(TRIAL_SETTINGS, separators=(",", ":")),
        "--permission-mode",
        "dontAsk",  # anything not allowed above is denied, never asked
        "--setting-sources",
        "project",  # ignore the user's own settings, hooks, skills and plugins
        "--strict-mcp-config",  # no MCP servers (and so no network tools)
        "--no-session-persistence",
        "--max-budget-usd",
        f"{budget_cap:g}",
    ]
    if arm["kind"] == "plugin":
        folder = str(plugin_dir or arm["path"])
        args += ["--plugin-dir", folder, "--add-dir", folder]  # readable (its own reference files), not writable
    return args


def build_prompt(trial: dict) -> str:
    return (
        f"{trial['task']}\n\nCheck your work by running exactly this command: {trial['verify']}\n"
        "It is the only shell command you can run, and you have no web tools."
    )


Runner = Callable[[list[str], str, Path, dict, float], "tuple[int, str, str]"]


def default_runner(command: list[str], prompt: str, cwd: Path, env: dict, timeout: float) -> tuple[int, str, str]:
    try:
        done = subprocess.run(command, input=prompt, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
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
    raw_usage = data.get("usage")
    usage: dict = raw_usage if isinstance(raw_usage, dict) else {}

    def number(value: object) -> float | None:
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    inputs = sum(
        (number(usage.get(k)) or 0.0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    )
    message = data.get("result")
    return {
        "parsed": True,
        "message": message.strip()[:300] if isinstance(message, str) else "",
        "cost_usd": number(data.get("total_cost_usd")),
        "api_duration_s": (number(data.get("duration_api_ms")) or 0) / 1000 if data.get("duration_api_ms") else None,
        "num_turns": data.get("num_turns") if isinstance(data.get("num_turns"), int) else None,
        "input_tokens": int(inputs) if usage else None,
        "output_tokens": int(number(usage.get("output_tokens")) or 0) if usage else None,
        "is_error": bool(data.get("is_error")),
        "subtype": data.get("subtype") if isinstance(data.get("subtype"), str) else None,
    }


def install_arm(arm: dict, project: Path) -> Path | None:
    """Put a copy of the candidate where Claude will find it, without its ``allowed-tools``.

    A skill goes into the trial project; a plugin goes next to it and its folder is returned."""
    if arm["kind"] == "skill":
        name = "".join(c if c.isalnum() or c in "-_" else "-" for c in arm["path"].name) or "candidate-skill"
        target = project / ".claude" / "skills" / name
        copy_tree(arm["path"], target, skip={".git"})
        neutralize(target)
    elif arm["kind"] == "plugin":
        target = project.parent / "plugin" / arm["path"].name
        copy_tree(arm["path"], target, skip={".git"})
        neutralize(target)
        return target
    return None


LIMIT_SUBTYPES = ("error_max_turns", "error_max_budget_usd")


def classify_error(code: int, err: str, metrics: dict, scratch: Path) -> tuple[str | None, str | None]:
    """(what went wrong with Claude itself, its kind) for one run, or (None, None).

    ``limit``: the run hit the time, turn or budget limit; it counts as a failed attempt of that arm.
    ``infrastructure``: Claude did not run (not logged in, API error, crash); nothing was measured."""
    if err == "timeout" and code == -9:
        return "claude timed out", "limit"
    if code != 0 and not metrics.get("parsed"):
        return f"claude exited with code {code}: {scrub(err.strip()[-300:], scratch)}", "infrastructure"
    if metrics.get("is_error"):
        subtype = metrics.get("subtype") or "unknown"
        if subtype in LIMIT_SUBTYPES:
            return f"claude reported an error ({subtype})", "limit"
        text = f"claude reported an error ({subtype})" if subtype.startswith("error") else "claude reported an error"
        detail = journal.clean_text(scrub(metrics.get("message") or "", scratch), 200)
        return (f"{text}: {detail}" if detail else text), "infrastructure"
    return None, None


def run_one(
    trial: dict,
    arm: dict,
    rep: int,
    scratch: Path,
    claude_cmd: list[str],
    runner: Runner,
    budget_cap: float,
    journal_dir: Path,
    out_dir: Path | None = None,
) -> dict:
    project = scratch / f"{arm['slug']}-{rep}" / "project"
    copy_tree(trial["seed_dir"], project, skip={".git"}, leave_secrets=True)
    plugin_dir = install_arm(arm, project)
    settings_file = project.parent / "trial-settings.json"  # next to the project, where Claude's tools cannot write
    settings_file.write_text(json.dumps(TRIAL_SETTINGS), encoding="utf-8")
    before = snapshot(project)

    # a candidate's hooks must not write to the real journal, and nobody in the trial gets your other tokens
    env = trial_env(for_claude=True, CT_JOURNAL_DIR=str(journal_dir))
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    started = time.monotonic()
    code, out, err = runner(
        claude_cmd + build_claude_args(trial, arm, budget_cap, plugin_dir, settings_file),
        build_prompt(trial),
        project,
        env,
        trial["timeout_s"],
    )
    duration = time.monotonic() - started

    metrics = parse_claude_output(out)
    after = snapshot(project)
    changes = diff_snapshots(before, after)
    verify_code, verify_tail, verify_full = run_verification_full(trial, project, env=trial_env(for_claude=False))
    error, error_kind = classify_error(code, err, metrics, scratch)

    outputs = {
        "dir": None,
        "diff_path": None,
        "diff_truncated": changes["patch_truncated"],
        "diff_bytes": 0,
        "changed_files": [{"path": f["path"], "status": f["status"]} for f in changes["files"][:MAX_CHANGED_FILES_LISTED]],
        "changed_files_truncated": len(changes["files"]) > MAX_CHANGED_FILES_LISTED,
        "tests": {"command": trial["verify"], **parse_test_counts(scrub(verify_full, project, scratch))},
        "artifacts": [],
        "entry": None,
    }
    if out_dir is not None:
        outputs.update(
            write_run_outputs(trial, arm, rep, out_dir, project, before, changes, scrub(changes["patch"], project, scratch))
        )

    return {
        "rep": rep,
        "success": verify_code == 0,
        "verify_exit": verify_code,
        "verify_tail": journal.redact(scrub(verify_tail, project, scratch)),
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
        "error_kind": error_kind,  # since 0.7.2: "limit" (counts as a failed attempt) or "infrastructure" (not measured)
    }


def run_trial(
    trial: dict,
    claude_cmd: list[str] | None = None,
    runner: Runner | None = None,
    budget_cap: float | None = None,
    keep: bool = False,
    progress: Callable[[str], None] | None = None,
    out_dir: Path | None = None,
) -> dict:
    """Run every non-blocked arm ``repetitions`` times (interleaved) and return a ``comparison-result``.

    With ``out_dir`` it also stores each run's outputs there and keeps ``progress.json`` up to date.
    """
    claude_cmd = claude_cmd or claude_command()
    runner = runner or default_runner
    note = progress or (lambda message: None)
    if budget_cap is None:
        budget_cap = max(0.25, round(5 * cost_per_run_estimate(trial["model"]), 2))
    budget = trial.get("budget_usd")
    if budget is not None:
        budget_cap = min(budget_cap, budget)  # one run can never be allowed to cost more than the whole budget
    used_slugs: set[str] = set()
    for arm in trial["arms"]:
        arm["slug"] = safepath.slug(arm["name"], used_slugs, "arm")

    runnable = [a for a in trial["arms"] if not a["blocked"]]
    state = {
        "schema_version": SCHEMA_VERSION,
        "kind": "comparison-progress",
        "state": "running",
        "offer_id": trial.get("offer_id"),
        "name": trial["name"],
        "started_at": journal.now_iso(),
        "updated_at": journal.now_iso(),
        "elapsed_s": 0.0,
        "runs_total": len(runnable) * trial["repetitions"],
        "runs_done": 0,
        "current": None,
        "cost_usd_so_far": 0.0,
        "runs": [],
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
    results: dict[str, list] = {a["name"]: [] for a in trial["arms"]}
    try:
        warnings = []
        preflight, left_out = _fresh_copy(trial, scratch)
        if left_out:
            shown = ", ".join(left_out[:5]) + (" ..." if len(left_out) > 5 else "")
            warnings.append(
                f"{len(left_out)} file(s) of the seed that look like secrets were left out of the test copies: {shown}"
            )
        seed_code, _ = run_verification(trial, preflight, env=trial_env(for_claude=False))
        if seed_code == 0:
            warnings.append("The verification command already passes on the seed project: the task cannot show any difference.")
        stopped = False
        failed_starts = worked = 0
        spent = 0.0  # what the budget is checked against; an unknown cost counts as the per-run cap
        for rep in range(1, trial["repetitions"] + 1):
            for arm in trial["arms"]:
                if arm["blocked"] or stopped:
                    continue
                if budget is not None and spent + budget_cap > budget:
                    stopped = True  # the next run could push the total over the budget: stop here
                    warnings.append(
                        f"Stopped early to respect the budget of ${budget:g}: ${spent:.4f} counted "
                        f"after {state['runs_done']} of {state['runs_total']} runs, and the next run could cost up "
                        f"to ${budget_cap:g}."
                    )
                    continue
                note(f"run {arm['name']} #{rep}")
                publish(current={"arm": arm["name"], "rep": rep, "status": "running"})
                run = run_one(trial, arm, rep, scratch, claude_cmd, runner, budget_cap, journal_dir, out_dir)
                results[arm["name"]].append(run)
                state["runs"].append(
                    {
                        "arm": arm["name"],
                        "rep": rep,
                        "status": "error" if run["error"] else "done",
                        "success": run["success"],
                        "duration_s": run["duration_s"],
                        "cost_usd": run["cost_usd"],
                    }
                )
                # a run whose cost is unknown counts as the worst case, so the budget can never be passed unnoticed
                spent += run["cost_usd"] if run["cost_usd"] is not None else budget_cap
                if run["error_kind"] == "infrastructure":
                    failed_starts += 1
                else:
                    worked += 1
                if not worked and failed_starts >= MAX_FAILED_STARTS and state["runs_done"] + 1 < state["runs_total"]:
                    stopped = True  # Claude itself is not working (not logged in, no network): more runs measure nothing
                    warnings.append(f"Stopped after {failed_starts} runs because Claude itself could not run.")
                publish(
                    runs_done=state["runs_done"] + 1,
                    current=None,
                    cost_usd_so_far=round(state["cost_usd_so_far"] + (run["cost_usd"] or 0), 6),
                )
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
        "arms": [
            {
                "name": a["name"],
                "kind": a["kind"],
                "folder": a["path"].name if a["path"] else None,
                "dir": a["slug"],
                "risk": a["risk"],
                "score": a["score"],
                "blocked": a["blocked"],
                "block_reason": a["block_reason"],
                "runs": results[a["name"]],
            }
            for a in trial["arms"]
        ],
    }
    document["analysis"] = stats.analyze(document)
    if out_dir is not None:  # results first, then "done": a reader that sees "done" can open results.json
        write_json_atomic(out_dir / "results.json", document)
    publish(state="done", current=None)
    return document


def _fresh_copy(trial: dict, scratch: Path) -> tuple[Path, list[str]]:
    project = scratch / "preflight" / "project"
    left_out = copy_tree(trial["seed_dir"], project, skip={".git"}, leave_secrets=True)
    return project, left_out


# --------------------------------------------------------------------------- journal record


# --------------------------------------------------------------------------- CLI


def positive(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = 0.0
    if not 0 < value < float("inf"):
        raise argparse.ArgumentTypeError("must be a number above 0")
    return value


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
    parser.add_argument("--cost-per-run", type=positive, default=None, help="override the per-run cost estimate (USD)")
    parser.add_argument(
        "--budget-per-run",
        type=positive,
        default=None,
        help="hard cap per run, passed to claude --max-budget-usd (default: 5x the estimate, at least 0.25)",
    )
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
        dump(
            {
                "ok": False,
                "error": "no candidate can be run",
                "estimate": estimate,
                "blocked": [{"name": a["name"], "reason": a["block_reason"]} for a in trial["arms"] if a["blocked"]],
            }
        )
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
        result = run_trial(
            trial,
            claude_cmd=claude_cmd,
            budget_cap=args.budget_per_run,
            keep=args.keep,
            progress=lambda m: print(m, file=sys.stderr, flush=True),
            out_dir=out_dir,
        )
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
    errors = result["analysis"]["errors"]
    not_measured = result["analysis"]["recommendation"]["action"] == "not_measured"
    problem = None
    if not_measured:
        problem = f"nothing could be measured: {errors['count']} of {errors['runs']} runs ended in an error"
        if errors["first"]:
            problem += f" ({errors['first']})"
    set_offer(
        offer_id,
        status="failed" if not_measured else "done",
        finished_at=journal.now_iso(),
        measured_cost_usd=round(sum(measured), 4) if measured else None,
        results_path=_ref(out_dir / "results.json"),
        report_path=_ref(out_dir / report_name) if report_name else None,
        error=journal.clean_text(problem, 300) if problem else None,
    )

    dump(
        {
            "ok": not not_measured,
            **({"error": problem} if problem else {}),
            "results": str(out_dir / "results.json"),
            "report": str(out_dir / report_name) if report_name else None,
            "progress": str(out_dir / "progress.json"),
            "offer_id": offer_id,
            "recorded_in_journal": recorded,
            "measured_cost_usd": round(sum(measured), 4) if measured else None,
            "verdicts": {c["name"]: c["label"] for c in result["analysis"]["comparisons"]},
            "recommendation": result["analysis"]["recommendation"]["text"],
            "warnings": result["warnings"],
        }
    )
    return EXIT_NOT_MEASURED if not_measured else 0


if __name__ == "__main__":
    import textio  # a sibling file; imported here so the module also loads on its own

    textio.utf8_stdout()
    sys.exit(main())
