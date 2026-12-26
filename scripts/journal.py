#!/usr/bin/env python3
"""Local task journal for the critical-thinking plugin.

Subcommands
-----------
log-prompt           Hook entry point (UserPromptSubmit). Reads the hook JSON on stdin.
log-skill            Hook entry point (PostToolUse, matcher "Skill"). Reads the hook JSON on stdin.
log-recommendation   Stores a recommendation made by the critical-thinking skill (JSON on stdin).
summary              Prints a profile summary of the journal as JSON.
classify             Detects the task category of a request (Spanish or English) and its English search terms.
export               Prints the raw journal as JSON (or JSONL).

Everything is stored on the user's machine in ``~/.critical-thinking/`` (override with
``CT_JOURNAL_DIR``). Nothing is ever sent anywhere. Set ``CT_JOURNAL=off`` to disable all
writing. By default a prompt is stored WITHOUT its text (only task categories, length, date); set
``CT_JOURNAL_TEXT=on`` or ``"journal_text": true`` in ``config.json`` to keep the redacted text too. The two ``log-*`` hook commands never fail: any error is swallowed and the exit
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
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import classify  # noqa: E402  (sibling module)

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
ON_VALUES = {"on", "1", "true", "yes"}
OWN_SKILLS = ("critical-thinking", "ct-profile")  # do not count as "covering" a task type

# --------------------------------------------------------------------------- privacy

# Words that name a secret, in English and Spanish. Used as "<word> = value", "<word>: value", "--<word> value".
_SECRET_WORD = (
    r"api[_-]?key|secret|token|passwd|password|passphrase|passcode|pwd|credential|authorization|"
    r"account[_-]?key|access[_-]?key|private[_-]?key|contrase[ñn]a|clave"
)
# After "the password is": words that are plainly not the password ("the password is wrong").
_NOT_A_SECRET = (
    r"wrong|incorrect|invalid|required|missing|empty|not|too|the|an?|in|on|at|stored|saved|hashed|set|weak|strong|"
    r"correct|ok|fine|incorrecta|inv[aá]lida|obligatoria|requerida|vac[ií]a|correcta|la|el|una?|que|muy|no|d[eé]bil|de"
)
_PHONE_WORD = r"tel[eé]fono|tel|celular|cel|m[oó]vil|whatsapp|phone|mobile|call|ll[aá]m[ae]\w*"

# Order matters: a rule that hides a whole value runs before a rule that would only hide the word in front of it.
# Every repetition that could be retried from many starting points has a bound, so a long pasted line (a minified
# file, a dotted path of 20 000 characters) takes milliseconds, not minutes: the hook runs on every prompt.
_REDACTIONS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)"), "[REDACTED_PRIVATE_KEY]"),
    # scheme://user:password@host and scheme://:password@host
    (re.compile(r"(?i)((?<![a-z0-9+.-])[a-z][a-z0-9+.-]{0,30}://)[^\s/:@]{0,200}:[^\s/@]{1,500}@"), r"\1[REDACTED]@"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 [REDACTED]"),
    (
        # password=..., "password": "...", X-Api-Key: ..., contraseña: ..., Authorization: Bearer ...
        re.compile(
            rf"(?i)((?:{_SECRET_WORD})[\w.-]{{0,40}})[\"']?\s{{0,8}}[:=]\s{{0,8}}"
            r"(?:(?:bearer|basic|token)\s+)?(\"[^\"]*\"|'[^']*'|[^\s,;]+)"
        ),
        r"\1=[REDACTED]",
    ),
    # --password value, --token value
    (
        re.compile(
            r"(?i)(--?(?:password|passwd|pass|pwd|token|secret|api[_-]?key|access[_-]?key|secret[_-]?key|auth[_-]?token)\b)"
            r"\s+(?!-)(\S+)"
        ),
        r"\1 [REDACTED]",
    ),
    (re.compile(r"(?i)\b((?:mysql|mysqldump|mysqladmin|mariadb)\b[^\n|;&]{0,200}?\s-p)(\S+)"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\b(sshpass\s+-p\s*)(\S+)"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\b(curl\b[^\n|;&]{0,300}?\s(?:-u|--user)[ =]+)(\S+)"), r"\1[REDACTED]"),
    # "the password is hunter2", "la clave es Perro123"
    (
        re.compile(
            r"(?i)\b(password|passwd|passphrase|passcode|contrase[ñn]a|clave|pwd|pin)\s+(is|was|es|era)\s+"
            rf"(?!(?:{_NOT_A_SECRET})(?![\w-]))(\S+)"
        ),
        r"\1 \2 [REDACTED]",
    ),
    (re.compile(r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}"), "[REDACTED_JWT]"),
    (re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{16,}"), "[REDACTED_KEY]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{16,}"), "[REDACTED_KEY]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), "[REDACTED_KEY]"),
    (re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}"), "[REDACTED_KEY]"),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "[REDACTED_KEY]"),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "[REDACTED_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"), "[REDACTED_KEY]"),
    (re.compile(r"\b(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9]{16,}"), "[REDACTED_KEY]"),
    (re.compile(r"\b(?:npm|hf)_[A-Za-z0-9]{30,}"), "[REDACTED_KEY]"),
    (re.compile(r"(?<![A-Za-z0-9])(?:bot)?\d{6,12}:[A-Za-z0-9_-]{30,}"), "[REDACTED_KEY]"),  # chat bot tokens
    (re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,255}\.[A-Za-z]{2,}"), "[EMAIL]"),
    # Personal identifiers used in Mexico (CURP, RFC) and telephone numbers.
    (re.compile(r"\b[A-Z][AEIOUX][A-Z]{2}\d{6}[HMX][A-Z]{5}[A-Z0-9]\d\b"), "[CURP]"),
    (re.compile(r"\b[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}\b"), "[RFC]"),
    (re.compile(rf"(?i)\b({_PHONE_WORD})\b([\s.:#]*(?:al?\s+)?)\+?\d[\d ().-]{{6,}}\d"), r"\1\2[PHONE]"),
    (re.compile(r"\+\d{1,3}[ .-]?\(?\d{2,3}\)?[ .-]?\d{3,4}[ .-]?\d{4}(?!\d)"), "[PHONE]"),
    (re.compile(r"(?<![\w./-])\(?\d{2,3}\)?[ -]\d{3,4}[ -]\d{4}(?![\w/-])"), "[PHONE]"),
    # Long opaque strings that mix letters and digits (hex digests, random tokens).
    (
        re.compile(r"(?<![A-Za-z0-9_-])(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{32,}(?![A-Za-z0-9_-])"),
        "[REDACTED_SECRET]",
    ),
]


def redact(text: str) -> str:
    """Replace anything that looks like a secret, key, token, e-mail address, telephone number, CURP or RFC.

    A filter of known shapes, not a guarantee: a name, an address or a password written with no hint around it
    passes through."""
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


def journal_text_enabled() -> bool:
    """Keep the (redacted) prompt text? Off by default. ``CT_JOURNAL_TEXT`` wins over ``journal_text`` in config.json."""
    value = os.environ.get("CT_JOURNAL_TEXT", "").strip().lower()
    if value:
        return value in ON_VALUES
    try:
        data = json.loads((journal_dir() / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    setting = data.get("journal_text")
    return setting is True or (isinstance(setting, str) and setting.strip().lower() in ON_VALUES)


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
            print(
                f"critical-thinking: {root} is readable by other users (mode {mode:o}); "
                "consider: chmod 700 on it. Left unchanged.",
                file=sys.stderr,
            )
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
    raw = data.get("prompt")
    text = clean_text(raw)
    if not text:
        return None
    entry = {
        "v": SCHEMA_VERSION,
        "ts": now_iso(),
        "type": "prompt",
        "project": project_name(data.get("cwd")),
        "session": short_hash(data.get("session_id")),
        "categories": categorize(str(raw)),  # computed on the full prompt, which is then dropped
        "chars": len(str(raw)),
    }
    if journal_text_enabled():
        entry["text"] = text
    return entry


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
    options: list[dict[str, Any]] = []
    given = data.get("options")
    for option in (given if isinstance(given, list) else [])[:5]:
        if not isinstance(option, dict):
            continue
        options.append(
            {
                "name": clean_text(option.get("name"), 120),
                "kind": clean_text(option.get("kind"), 40),  # skill | plugin | repository
                "source": clean_text(option.get("source"), 200),
                "url": clean_text(option.get("url"), 300),
                "signal": clean_text(option.get("signal"), 200),
                "risk": clean_text(option.get("risk"), 20),  # none | low | medium | high
                "why": clean_text(option.get("why"), 300),
                "evidence": clean_text(option.get("evidence"), 300),  # optional: result of a comparison trial
            }
        )
        # Since 0.4.0 (optional, added only when given): reputation of a repository, see reputation.py
        stars = option.get("stars")
        if isinstance(stars, int) and not isinstance(stars, bool) and stars >= 0:
            options[-1]["stars"] = stars
        for key, limit in (("pushed_at", 30), ("license", 60), ("owner_type", 20), ("trust", 20)):
            if isinstance(option.get(key), str) and option[key].strip():
                options[-1][key] = clean_text(option[key], limit)
    outcome = clean_text(data.get("outcome"), 20).lower()
    if outcome not in {"reuse", "create", "none"}:
        outcome = "none"
    entry = {
        "v": SCHEMA_VERSION,
        "ts": now_iso(),
        "type": "recommendation",
        "project": project_name(data.get("project") or data.get("cwd")),
        # One line that Claude wrote about the task. Unlike the prompt notes, it is stored whatever CT_JOURNAL_TEXT
        # says (the report shows it); secrets are cut out by clean_text.
        "task": clean_text(data.get("task")),
        "outcome": outcome,  # reuse = an existing option fits; create = propose a new skill
        "options": options,
    }
    # Since 0.7.0 (optional): the task categories Claude chose in the skill's step 2.
    chosen = data.get("categories")
    if isinstance(chosen, list):
        known = [c for c in chosen if isinstance(c, str) and c in classify.CATEGORY_NAMES][:3]
        if known:
            entry["categories"] = list(dict.fromkeys(known))
    return entry


# --------------------------------------------------------------------------- analysis

STOPWORDS = frozenset(
    """
a an the and or but if then else for to of in on at by with from as is are was were be been it its this that
these those i me my we our you your can could should would will do does did not no yes please just also
into out up down about over under more most some any all each how what why when where which who
el la los las un una unos unas y o pero si para por de del en con sin como es son fue ser que esto esta
este estos estas mi mis tu tus nuestro quiero necesito puedes puedo hay lo le se al muy mas más
""".split()
)

# name -> (legacy keyword set, suggestion). Detection itself lives in classify.py (accents, stems, phrases, weights).
CATEGORIES: dict[str, tuple[set[str], str]] = {name: (set(), text) for name, text in classify.SUGGESTIONS.items()}

_WORD = re.compile(r"[a-záéíóúñü][a-záéíóúñü0-9_+#-]{1,}")


def tokenize(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def categorize(text: str) -> list[str]:
    """Task categories of a prompt (see classify.py), or ``["other"]``."""
    return classify.categorize(text)


def entry_categories(entry: dict) -> list[str]:
    """Stored categories when present, else categorize the stored text (journals written before 0.6.0)."""
    cats = entry.get("categories")
    if isinstance(cats, list) and cats and all(isinstance(c, str) for c in cats):
        return [c for c in cats if c in CATEGORIES or c == "other"]
    return categorize(entry["text"]) if isinstance(entry.get("text"), str) else ["other"]


def is_own_skill(name: str) -> bool:
    bare = name.split(":")[-1]
    return name.startswith("critical-thinking") or bare in OWN_SKILLS


MAX_DAYS = 36_500  # a century: more than that means "everything"


def _text_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def summarize(entries: list[dict], days: int | None = None, top: int = 10) -> dict:
    """Profile of the journal. Entries are read from a file anyone can edit, so every field is checked:
    a line of the wrong shape is skipped or counted as "unknown", never an error."""
    entries = [e for e in entries if isinstance(e, dict) and isinstance(e.get("type"), str)]
    if days is not None and 0 < days <= MAX_DAYS:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        entries = [e for e in entries if (parse_ts(e.get("ts")) or cutoff) >= cutoff]
    else:
        days = None
    prompts = [
        e
        for e in entries
        if e.get("type") == "prompt" and (isinstance(e.get("text"), str) or isinstance(e.get("categories"), list))
    ]
    skills = [e for e in entries if e.get("type") == "skill" and isinstance(e.get("skill"), str)]

    stamps = sorted(t for t in (parse_ts(e.get("ts")) for e in entries) if t)
    period = {
        "first": stamps[0].strftime("%Y-%m-%dT%H:%M:%SZ") if stamps else None,
        "last": stamps[-1].strftime("%Y-%m-%dT%H:%M:%SZ") if stamps else None,
    }

    projects = Counter(_text_or_none(e.get("project")) or "unknown" for e in prompts)
    skill_counts = Counter(e["skill"] for e in skills)
    covered_sessions = {e["session"] for e in skills if _text_or_none(e.get("session")) and not is_own_skill(e["skill"])}

    category_counts: Counter[str] = Counter()
    uncovered: Counter[str] = Counter()
    keywords: Counter[str] = Counter()
    for entry in prompts:
        cats = entry_categories(entry)
        category_counts.update(cats)
        if _text_or_none(entry.get("session")) not in covered_sessions:
            uncovered.update(c for c in cats if c != "other")
        if isinstance(entry.get("text"), str):  # text-less entries (the default since 0.6.0) add no keywords
            keywords.update(w for w in tokenize(entry["text"]) if w not in STOPWORDS and len(w) > 3)

    total = len(prompts)
    gaps = [
        {
            "category": cat,
            "prompts_without_skill": count,
            "suggestion": CATEGORIES[cat][1],
            "search_terms": list(classify.SEARCH_TERMS.get(cat, ())[:2]),
        }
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
        "keywords_note": None
        if keywords or not total
        else "No prompt text is stored (default since 0.6.0), so there are no keywords. "
        "Set CT_JOURNAL_TEXT=on to keep redacted text.",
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


def positive_days(text: str) -> int:
    """``--days``: a whole number above 0; absurdly large values simply mean "everything"."""
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        raise argparse.ArgumentTypeError("must be a whole number of days, 1 or more")
    return min(value, MAX_DAYS + 1)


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

    detect = sub.add_parser("classify", help="detect the task category of a request and its English search terms")
    detect.add_argument("text", nargs="*", help="the request (or give it on stdin)")

    summary = sub.add_parser("summary", help="profile summary: task types, skills, gaps, suggestions")
    summary.add_argument("--days", type=positive_days, default=None, help="only look at the last N days (1 or more)")
    summary.add_argument("--top", type=int, default=10, help="items per list (default 10)")
    summary.add_argument("--json", action="store_true", help="accepted for symmetry; output is always JSON")

    export = sub.add_parser("export", help="print the raw journal")
    export.add_argument("--format", choices=("json", "jsonl"), default="json")
    export.add_argument("--anonymize", action="store_true", help="drop task text and hash project names (safer to share)")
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
    if args.command == "classify":
        text = " ".join(args.text) if args.text else sys.stdin.read(MAX_STDIN)
        categories = classify.categorize(text)
        real = [c for c in categories if c != "other"]
        dump(
            {
                "schema_version": SCHEMA_VERSION,
                "kind": "task-category",
                "categories": categories,
                "search_terms": classify.search_terms(real),
            }
        )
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
    import textio  # a sibling file; imported here so the module also loads on its own

    textio.utf8_stdout()
    sys.exit(main())
