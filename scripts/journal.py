#!/usr/bin/env python3
"""Local task journal for the critical-thinking plugin.

Subcommands
-----------
log-prompt           Hook entry point (UserPromptSubmit). Reads the hook JSON on stdin.
log-skill            Hook entry point (PostToolUse, matcher "Skill"). Reads the hook JSON on stdin.
log-recommendation   Stores a recommendation made by the critical-thinking skill (JSON on stdin).
summary              Prints a profile summary of the journal as JSON.
export               Prints the raw journal as JSON (or JSONL).

Everything is stored on the user's machine in ``~/.critical-thinking/`` (override with
``CT_JOURNAL_DIR``). Nothing is ever sent anywhere. Set ``CT_JOURNAL=off`` to disable all
writing. The two ``log-*`` hook commands never fail: any error is swallowed and the exit
code is always 0, so a broken journal can never break a Claude Code session.

Python 3.10+, standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEMA_VERSION = 1
JOURNAL_FILE = "journal.jsonl"
RECOMMENDATIONS_FILE = "recommendations.jsonl"
SCANS_FILE = "scans.jsonl"
COMPARISONS_FILE = "comparisons.jsonl"
OFFERS_FILE = "offers.jsonl"
OFFERS_DIR = "offers"
OFFER_STATUSES = ("pending", "running", "done", "dismissed", "failed")
OFFER_ID = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")

MAX_TEXT = 300  # characters of a prompt that are kept
MAX_STDIN = 1_000_000  # bytes read from a hook payload
MAX_REDACT_INPUT = 20_000  # characters examined by the redactor
OFF_VALUES = {"off", "0", "false", "no", "disabled"}
OWN_SKILLS = ("critical-thinking", "ct-profile")  # do not count as "covering" a task type

# --------------------------------------------------------------------------- privacy

_REDACTIONS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)"),
     "[REDACTED_PRIVATE_KEY]"),
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^\s/:@]+:[^\s/@]+@"), r"\1[REDACTED]@"),
    (re.compile(
        r"(?i)\b([A-Za-z0-9_.-]*(?:api[_-]?key|secret|token|passwd|password|pwd|credential|"
        r"authorization)[A-Za-z0-9_.-]*)\s*[:=]\s*(\"[^\"]*\"|'[^']*'|[^\s,;]+)"),
     r"\1=[REDACTED]"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 [REDACTED]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}"), "[REDACTED_JWT]"),
    (re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{16,}"), "[REDACTED_KEY]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{16,}"), "[REDACTED_KEY]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), "[REDACTED_KEY]"),
    (re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}"), "[REDACTED_KEY]"),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "[REDACTED_KEY]"),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "[REDACTED_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"), "[REDACTED_KEY]"),
    (re.compile(r"\b(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9]{16,}"), "[REDACTED_KEY]"),
    (re.compile(r"\b(?:npm|hf)_[A-Za-z0-9]{30,}"), "[REDACTED_KEY]"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[EMAIL]"),
    # Long opaque strings that mix letters and digits (hex digests, random tokens).
    (re.compile(r"\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{32,}\b"),
     "[REDACTED_SECRET]"),
]


def redact(text: str) -> str:
    """Replace anything that looks like a secret, key, token or e-mail address."""
    text = text[:MAX_REDACT_INPUT]
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def clean_text(text: object, limit: int = MAX_TEXT) -> str:
    """Redact first (so a secret is never cut in half), then collapse whitespace and trim."""
    if not isinstance(text, str):
        return ""
    text = " ".join(redact(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# --------------------------------------------------------------------------- storage


def journaling_enabled() -> bool:
    return os.environ.get("CT_JOURNAL", "").strip().lower() not in OFF_VALUES


def journal_dir() -> Path:
    override = os.environ.get("CT_JOURNAL_DIR")
    return Path(override).expanduser() if override else Path.home() / ".critical-thinking"


def ensure_root() -> Path:
    """Create the journal folder with mode 700 (whatever the umask) and return it.

    A folder that already exists with looser permissions is left alone; we only say so once on stderr."""
    root = journal_dir()
    if root.exists():
        try:
            mode = root.stat().st_mode & 0o777
        except OSError:
            return root
        if mode & 0o077 and root not in _WARNED:
            _WARNED.add(root)
            print(f"critical-thinking: {root} is readable by other users (mode {mode:o}); "
                  "consider: chmod 700 on it. Left unchanged.", file=sys.stderr)
        return root
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        root.chmod(0o700)
    except OSError:
        pass
    return root


_WARNED: set = set()


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def short_hash(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:10]


def project_name(cwd: object) -> str:
    """Only the folder name, never the full path."""
    if isinstance(cwd, str) and cwd.strip():
        name = Path(cwd.replace("\\", "/")).name
        if name:
            return name
    return Path.cwd().name or "unknown"


def append_jsonl(filename: str, entry: dict) -> Path:
    directory = ensure_root()
    path = directory / filename
    line = json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as handle:
        handle.write(line)
    return path


def read_jsonl(filename: str) -> list[dict]:
    path = journal_dir() / filename
    entries: list[dict] = []
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except ValueError:
                    continue  # skip corrupt lines instead of failing
                if isinstance(item, dict):
                    entries.append(item)
    except OSError:
        pass
    return entries


def display_path(path: Path) -> str:
    try:
        return "~/" + path.relative_to(Path.home()).as_posix()
    except (ValueError, RuntimeError):
        return str(path)


def data_ref(path: Path) -> str:
    """How a stored path is written: relative to the data folder when inside it, else ``~/...`` or absolute."""
    try:
        return Path(path).resolve().relative_to(journal_dir().resolve()).as_posix()
    except (ValueError, OSError):
        return display_path(Path(path))


# --------------------------------------------------------------------------- offers


def valid_offer_id(value: object) -> bool:
    return isinstance(value, str) and bool(OFFER_ID.match(value))


def read_offers() -> list[dict]:
    """Latest state of every offer, oldest created first. ``offers.jsonl`` is an event log: each change
    appends the whole record again, and the last line for an id wins."""
    latest: dict[str, dict] = {}
    for entry in read_jsonl(OFFERS_FILE):
        if entry.get("type") == "offer" and valid_offer_id(entry.get("id")):
            latest[entry["id"]] = entry
    return sorted(latest.values(), key=lambda e: (str(e.get("created_at") or ""), e["id"]))


def get_offer(offer_id: str) -> dict | None:
    return next((o for o in read_offers() if o["id"] == offer_id), None)


def update_offer(offer_id: str, **fields: object) -> dict | None:
    """Append a new state of an offer. Returns the new record, or None when the offer is unknown."""
    current = get_offer(offer_id)
    if current is None:
        return None
    if fields.get("status") is not None and fields["status"] not in OFFER_STATUSES:
        raise ValueError(f"unknown offer status: {fields['status']}")
    entry = {**current, **fields, "ts": now_iso(), "updated_at": now_iso()}
    append_jsonl(OFFERS_FILE, entry)
    return entry


# --------------------------------------------------------------------------- logging


def build_prompt_entry(data: dict) -> dict | None:
    text = clean_text(data.get("prompt"))
    if not text:
        return None
    return {
        "v": SCHEMA_VERSION,
        "ts": now_iso(),
        "type": "prompt",
        "project": project_name(data.get("cwd")),
        "session": short_hash(data.get("session_id")),
        "text": text,
    }


def build_skill_entry(data: dict) -> dict | None:
    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    name = tool_input.get("skill") or tool_input.get("name") or tool_input.get("skill_name")
    if not isinstance(name, str) or not name.strip():
        return None
    return {
        "v": SCHEMA_VERSION,
        "ts": now_iso(),
        "type": "skill",
        "project": project_name(data.get("cwd")),
        "session": short_hash(data.get("session_id")),
        "skill": clean_text(name, 120),
    }


def read_stdin_json() -> dict:
    raw = sys.stdin.read(MAX_STDIN)
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    return data


def run_hook(command: str) -> None:
    """Hook body. May raise; the caller swallows everything."""
    if not journaling_enabled():
        return
    data = read_stdin_json()
    entry = build_prompt_entry(data) if command == "log-prompt" else build_skill_entry(data)
    if entry:
        append_jsonl(JOURNAL_FILE, entry)


def build_recommendation_entry(data: dict) -> dict:
    options = []
    for option in (data.get("options") or [])[:5]:
        if not isinstance(option, dict):
            continue
        options.append({
            "name": clean_text(option.get("name"), 120),
            "kind": clean_text(option.get("kind"), 40),  # skill | plugin | repository
            "source": clean_text(option.get("source"), 200),
            "url": clean_text(option.get("url"), 300),
            "signal": clean_text(option.get("signal"), 200),
            "risk": clean_text(option.get("risk"), 20),  # none | low | medium | high
            "why": clean_text(option.get("why"), 300),
            "evidence": clean_text(option.get("evidence"), 300),  # optional: result of a comparison trial
        })
    outcome = clean_text(data.get("outcome"), 20).lower()
    if outcome not in {"reuse", "create", "none"}:
        outcome = "none"
    return {
        "v": SCHEMA_VERSION,
        "ts": now_iso(),
        "type": "recommendation",
        "project": project_name(data.get("project") or data.get("cwd")),
        "task": clean_text(data.get("task")),
        "outcome": outcome,  # reuse = an existing option fits; create = propose a new skill
        "options": options,
    }


# --------------------------------------------------------------------------- analysis

STOPWORDS = frozenset("""
a an the and or but if then else for to of in on at by with from as is are was were be been it its this that
these those i me my we our you your can could should would will do does did not no yes please just also
into out up down about over under more most some any all each how what why when where which who
el la los las un una unos unas y o pero si para por de del en con sin como es son fue ser que esto esta
este estos estas mi mis tu tus nuestro quiero necesito puedes puedo hay lo le se al muy mas más
""".split())

CATEGORIES: dict[str, tuple[set[str], str]] = {
    "testing": ({"test", "tests", "testing", "pytest", "unittest", "jest", "vitest", "coverage", "prueba", "pruebas"},
                "a testing skill that knows your test runner, fixtures and conventions"),
    "debugging": ({"bug", "bugs", "error", "errors", "fix", "crash", "traceback", "failing", "fails", "exception",
                   "broken", "arregla", "falla", "debug"},
                  "a debugging skill with your usual triage steps (reproduce, isolate, add a regression test)"),
    "frontend": ({"react", "css", "html", "component", "components", "ui", "layout", "tailwind", "frontend",
                  "landing", "page", "pagina", "interfaz", "vue", "svelte"},
                 "a front-end skill that encodes your design and component conventions"),
    "backend-api": ({"api", "endpoint", "endpoints", "server", "backend", "database", "sql", "postgres", "auth",
                     "rest", "graphql", "orm", "migration", "migrations"},
                    "a backend skill covering your API, database and migration conventions"),
    "data": ({"csv", "pandas", "dataframe", "dataset", "notebook", "chart", "plot", "excel", "analysis", "etl",
              "datos"},
             "a data-analysis skill with your preferred libraries and plotting style"),
    "devops": ({"docker", "deploy", "deployment", "ci", "workflow", "workflows", "kubernetes", "terraform",
                "pipeline", "actions", "release"},
               "a deployment/CI skill with your release checklist"),
    "docs": ({"readme", "docs", "documentation", "docstring", "changelog", "comment", "comments", "document"},
             "a documentation skill that matches your tone and structure"),
    "refactor": ({"refactor", "cleanup", "rename", "simplify", "restructure", "reorganize", "lint"},
                 "a refactoring skill with your code-style rules"),
    "security": ({"security", "vulnerability", "vulnerabilities", "secret", "secrets", "xss", "injection", "cve",
                  "audit"},
                 "a security-review skill with your threat-model checklist"),
    "git": ({"commit", "commits", "branch", "merge", "pr", "rebase", "git", "pull"},
            "a git/PR skill that writes commits and descriptions the way you like"),
    "research": ({"research", "compare", "investigate", "library", "libraries", "alternatives", "investiga"},
                 "a research skill that returns comparisons in your preferred format"),
}

_WORD = re.compile(r"[a-záéíóúñü][a-záéíóúñü0-9_+#-]{1,}")


def tokenize(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def categorize(text: str) -> list[str]:
    words = set(tokenize(text))
    found = [name for name, (keywords, _) in CATEGORIES.items() if words & keywords]
    return found or ["other"]


def is_own_skill(name: str) -> bool:
    bare = name.split(":")[-1]
    return name.startswith("critical-thinking") or bare in OWN_SKILLS


def summarize(entries: list[dict], days: int | None = None, top: int = 10) -> dict:
    if days:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        entries = [e for e in entries if (parse_ts(e.get("ts")) or cutoff) >= cutoff]
    prompts = [e for e in entries if e.get("type") == "prompt" and isinstance(e.get("text"), str)]
    skills = [e for e in entries if e.get("type") == "skill" and isinstance(e.get("skill"), str)]

    stamps = sorted(t for t in (parse_ts(e.get("ts")) for e in entries) if t)
    period = {
        "first": stamps[0].strftime("%Y-%m-%dT%H:%M:%SZ") if stamps else None,
        "last": stamps[-1].strftime("%Y-%m-%dT%H:%M:%SZ") if stamps else None,
    }

    projects = Counter(e.get("project") or "unknown" for e in prompts)
    skill_counts = Counter(e["skill"] for e in skills)
    covered_sessions = {e.get("session") for e in skills if e.get("session") and not is_own_skill(e["skill"])}

    category_counts: Counter[str] = Counter()
    uncovered: Counter[str] = Counter()
    keywords: Counter[str] = Counter()
    for entry in prompts:
        cats = categorize(entry["text"])
        category_counts.update(cats)
        if entry.get("session") not in covered_sessions:
            uncovered.update(c for c in cats if c != "other")
        keywords.update(w for w in tokenize(entry["text"]) if w not in STOPWORDS and len(w) > 3)

    total = len(prompts)
    gaps = [
        {"category": cat, "prompts_without_skill": count, "suggestion": CATEGORIES[cat][1]}
        for cat, count in uncovered.most_common()
        if count >= 3
    ][:top]

    suggestions: list[str] = []
    if total < 10:
        suggestions.append("Fewer than 10 prompts recorded so far: the profile will get sharper with use.")
    for gap in gaps[:3]:
        suggestions.append(
            f"{gap['prompts_without_skill']} '{gap['category']}' prompts ran in sessions with no skill: "
            f"consider {gap['suggestion']}."
        )
    if skill_counts:
        name, uses = skill_counts.most_common(1)[0]
        suggestions.append(f"Your most-used skill is '{name}' ({uses} uses); keep it current and well described.")
    elif total >= 10:
        suggestions.append("No skill use recorded yet: run /critical-thinking before your next non-trivial task.")

    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "journal-summary",
        "generated_at": now_iso(),
        "journal": display_path(journal_dir() / JOURNAL_FILE),
        "window_days": days,
        "prompts": total,
        "skill_uses": len(skills),
        "period": period,
        "projects": [{"name": n, "prompts": c} for n, c in projects.most_common(top)],
        "task_types": [
            {"category": c, "prompts": n, "share": round(n / total, 3) if total else 0.0}
            for c, n in category_counts.most_common(top)
        ],
        "top_skills": [{"skill": s, "uses": n} for s, n in skill_counts.most_common(top)],
        "top_keywords": [{"word": w, "count": n} for w, n in keywords.most_common(top)],
        "gaps": gaps,
        "suggestions": suggestions,
    }


def anonymize(entries: list[dict]) -> list[dict]:
    """Drop prompt text and replace project names with stable short hashes."""
    result = []
    for entry in entries:
        copy = {k: v for k, v in entry.items() if k not in {"text", "task"}}
        if "project" in copy:
            copy["project"] = "project-" + (short_hash(str(copy["project"])) or "unknown")[:6]
        result.append(copy)
    return result


def export_payload(entries: list[dict], is_anonymized: bool) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "journal-export",
        "exported_at": now_iso(),
        "anonymized": is_anonymized,
        "count": len(entries),
        "entries": entries,
    }


# --------------------------------------------------------------------------- CLI


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="journal.py",
        description="Local task journal for the critical-thinking plugin. All output is JSON.",
        epilog="Data lives in ~/.critical-thinking/ (override: CT_JOURNAL_DIR). Disable with CT_JOURNAL=off.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("log-prompt", help="hook: record a task (hook JSON on stdin); never fails")
    sub.add_parser("log-skill", help="hook: record a skill use (hook JSON on stdin); never fails")
    rec = sub.add_parser("log-recommendation", help="store a recommendation (JSON on stdin)")
    rec.add_argument("--json", action="store_true", help="accepted for symmetry; output is always JSON")

    summary = sub.add_parser("summary", help="profile summary: task types, skills, gaps, suggestions")
    summary.add_argument("--days", type=int, default=None, help="only look at the last N days")
    summary.add_argument("--top", type=int, default=10, help="items per list (default 10)")
    summary.add_argument("--json", action="store_true", help="accepted for symmetry; output is always JSON")

    export = sub.add_parser("export", help="print the raw journal")
    export.add_argument("--format", choices=("json", "jsonl"), default="json")
    export.add_argument("--anonymize", action="store_true",
                        help="drop task text and hash project names (safer to share)")
    export.add_argument("--output", help="write to this file instead of stdout")
    export.add_argument("--json", action="store_true", help="accepted for symmetry; output is always JSON")
    return parser


def dump(obj: object) -> None:
    json.dump(obj, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    wants_help = any(a in ("-h", "--help") for a in argv[1:])
    if argv and argv[0] in ("log-prompt", "log-skill") and not wants_help:
        try:
            run_hook(argv[0])
        except BaseException:  # noqa: BLE001 - a hook must never break the session
            pass
        return 0

    args = build_parser().parse_args(argv)

    if args.command in ("log-prompt", "log-skill"):
        return 0
    if args.command == "log-recommendation":
        if not journaling_enabled():
            dump({"ok": False, "disabled": True})
            return 0
        try:
            entry = build_recommendation_entry(read_stdin_json())
            path = append_jsonl(RECOMMENDATIONS_FILE, entry)
        except (ValueError, OSError) as exc:
            dump({"ok": False, "error": str(exc)})
            return 1
        dump({"ok": True, "file": display_path(path)})
        return 0
    if args.command == "summary":
        dump(summarize(read_jsonl(JOURNAL_FILE), days=args.days, top=max(1, args.top)))
        return 0
    if args.command == "export":
        entries = read_jsonl(JOURNAL_FILE)
        if args.anonymize:
            entries = anonymize(entries)
        if args.format == "jsonl":
            text = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries)
        else:
            text = json.dumps(export_payload(entries, args.anonymize), ensure_ascii=False, indent=2) + "\n"
        if args.output:
            try:
                Path(args.output).expanduser().write_text(text, encoding="utf-8")
            except OSError as exc:
                dump({"ok": False, "error": str(exc)})
                return 1
            dump({"ok": True, "path": args.output, "count": len(entries)})
        else:
            sys.stdout.write(text)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
