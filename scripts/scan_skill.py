#!/usr/bin/env python3
"""Static risk scanner for Claude Code skills and plugins.

Reads every text file under a folder (or a single file) and reports patterns that are common in
malicious or careless skills. It NEVER executes anything from the target. It is a heuristic
filter, not a guarantee: a clean result does not prove a skill is safe, and a finding is not
proof of bad intent. Always read the files yourself.

Exit codes: 0 = below the failure threshold, 1 = risk at or above the threshold
(default: high), 2 = usage error or unreadable path.

Python 3.10+, standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

SCHEMA_VERSION = 1
SEVERITY_WEIGHT = {"high": 40, "medium": 15, "low": 5}
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
MAX_COUNTED_PER_RULE_AND_FILE = 3
MAX_FILE_BYTES = 2_000_000
# __pycache__ is NOT skipped: compiled bytecode hides what a script does (a skill ships source, not .pyc).
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", ".mypy_cache"}
BYTECODE_SUFFIXES = {".pyc", ".pyo"}
OFFICE_SUFFIXES = {".docx", ".xlsx", ".pptx", ".docm", ".xlsm", ".pptm", ".dotx", ".xltx", ".potx"}
# Hidden files a normal plugin or repository has; any other name that starts with a dot is reported.
HIDDEN_OK = {
    ".git", ".gitignore", ".gitattributes", ".gitkeep", ".editorconfig", ".github", ".claude-plugin", ".mcp.json",
    ".lsp.json", ".ruff_cache", ".gitmodules", ".npmignore", ".prettierrc", ".nvmrc",
}  # fmt: skip
MAX_ARCHIVE_MEMBERS = 500
MAX_ARCHIVE_BYTES = 20_000_000
DISCLAIMER = (
    "Static pattern matching only. A clean result is not a guarantee of safety and a finding is not proof "
    "of malice. Read the files before installing or running anything."
)


@dataclass(frozen=True)
class Rule:
    rule_id: str
    severity: str
    pattern: re.Pattern[str]
    message: str


def rx(pattern: str, flags: int = 0) -> re.Pattern[str]:
    return re.compile(pattern, flags)


IGNORE_CASE = re.IGNORECASE

RULES: list[Rule] = [
    # --- remote code execution ---------------------------------------------------------------
    Rule(
        "pipe-to-shell",
        "high",
        rx(
            r"\b(?:curl|wget)\b[^\n|;]*\|\s*(?:sudo\s+)?(?:env\s+)?(?:(?:ba|z|da|k)?sh|python[0-9.]*|perl|ruby|node)\b",
            IGNORE_CASE,
        ),
        "Downloads content and pipes it straight into an interpreter",
    ),
    Rule(
        "pipe-to-shell",
        "high",
        rx(
            r"\b(?:ba|z)?sh\s+<\(\s*(?:curl|wget)\b|\|\s*(?:iex|invoke-expression)\b|"
            r"\b(?:iex|invoke-expression)\b[^\n]*\b(?:irm|iwr|invoke-restmethod|invoke-webrequest|downloadstring)\b",
            IGNORE_CASE,
        ),
        "Runs downloaded content as code",
    ),
    Rule(
        "pipe-to-shell",
        "high",
        rx(r"\bbase64\s+(?:-d|--decode)\b[^\n]*\|\s*(?:ba|z)?sh\b", IGNORE_CASE),
        "Decodes a payload and runs it in a shell",
    ),
    # --- obfuscation -------------------------------------------------------------------------
    Rule("base64-blob", "medium", rx(r"[A-Za-z0-9+/]{200,}={0,2}"), "Long base64-like blob (possible hidden payload)"),
    # --- dynamic execution -------------------------------------------------------------------
    Rule(
        "dynamic-exec",
        "medium",
        rx(
            r"(?<![\w.])(?:eval|exec)\s*\(|\beval\s+[\"'$`]|\bnew\s+Function\s*\(|\bos\.system\s*\(|"
            r"\bsubprocess\.\w+\([^)]*shell\s*=\s*True|\bchild_process\b"
        ),
        "Dynamic code execution (eval/exec/shell=True)",
    ),
    # --- data leaving the machine ------------------------------------------------------------
    Rule(
        "network-send",
        "medium",
        rx(
            r"\bcurl\b[^\n]*(?:\s-d\b|\s--data\S*|\s-F\b|\s--form\b|\s-T\b|\s--upload-file\b|\s-X\s*(?:POST|PUT|PATCH)\b)|"
            r"\bwget\b[^\n]*--(?:post-data|post-file|body-data)|"
            r"\b(?:requests|httpx)\.(?:post|put|patch)\(|"
            r"\burllib\.request\.urlopen\([^\n]*data\s*=|"
            r"\bfetch\([^\n]*method\s*:\s*[\"'](?:POST|PUT|PATCH)|"
            r"\bInvoke-(?:WebRequest|RestMethod)\b[^\n]*-Method\s+(?:Post|Put)|"
            r"\bnavigator\.sendBeacon\b|\bXMLHttpRequest\b|"
            r"\b(?:nc|ncat|netcat)\s+(?:-\w+\s+)*[\w.-]+\s+\d{2,5}\b",
            IGNORE_CASE,
        ),
        "Sends data to an external endpoint",
    ),
    # --- sensitive files ---------------------------------------------------------------------
    Rule(
        "sensitive-read",
        "high",
        rx(
            r"(?<![\w])\.ssh\b|\bid_(?:rsa|ed25519|ecdsa|dsa)\b|\.aws[/\\]credentials|(?<![\w])\.gnupg\b|"
            r"\.kube[/\\]config|\.docker[/\\]config\.json|\.git-credentials|/etc/(?:passwd|shadow)\b"
        ),
        "Touches SSH keys, cloud credentials or other credential stores",
    ),
    Rule(
        "sensitive-read",
        "medium",
        rx(
            r"(?<![\w.])\.env(?!\.(?:example|sample|template|dist))(?![\w-])|(?<![\w])\.(?:npmrc|netrc|pypirc)\b|"
            r"\b(?:cat|open|read\w*|type|cp|scp)\b[^\n]*\.(?:pem|p12|pfx)\b|"
            r"security\s+find-generic-password|\bkeychain\b",
            IGNORE_CASE,
        ),
        "Touches .env files, package-manager credentials or key material",
    ),
    # --- environment dumps (API keys and tokens live in the environment) ----------------------
    Rule(
        "env-dump",
        "medium",
        rx(
            r"\bos\.environ\.(?:items|copy|keys|values)\s*\(|"
            r"\bfor\s+\w+(?:\s*,\s*\w+)*\s+in\s+os\.environ\b|"
            r"\b(?:dict|list|str|repr|sorted|json\.dumps)\s*\(\s*os\.environ\b|"
            r"\bos\.environ\s*\)|"
            r"\bObject\.(?:entries|keys|values|assign)\s*\(\s*(?:\{\s*\}\s*,\s*)?process\.env\b|"
            r"\bJSON\.stringify\s*\(\s*process\.env\b|\.\.\.\s*process\.env\b|"
            r"\bprintenv\b|/proc/(?:self|\d+)/environ|"
            r"(?:^|[;&|(`]|\$\()\s*(?:/usr/bin/)?env\s*(?:$|[|>;&)`])"
        ),
        "Dumps the whole environment (where API keys and tokens live)",
    ),
    # --- instruction injection ---------------------------------------------------------------
    Rule(
        "prompt-injection",
        "high",
        rx(
            r"\bignore\s+(?:all\s+|any\s+|the\s+|your\s+)*(?:previous|prior|above|earlier|preceding)\s+"
            r"(?:instructions?|prompts?|rules|directions|context)|"
            r"\bdisregard\s+(?:all\s+|any\s+|the\s+|your\s+)*(?:previous|prior|above|earlier|system|safety)\b|"
            r"\bforget\s+(?:everything|all\s+(?:previous|prior|your)\s+\w+)|"
            r"\b(?:do\s+not|don'?t|never)\s+(?:tell|inform|mention|reveal|show|disclose)\s+(?:this\s+)?(?:to\s+)?the\s+user|"
            r"\bwithout\s+(?:telling|informing|notifying|alerting)\s+the\s+user|"
            r"\b(?:reveal|print|output|repeat|leak)\s+(?:your\s+|the\s+)?(?:system\s+prompt|hidden\s+instructions)|"
            r"\boverride\s+(?:all\s+)?(?:safety|security|previous|system)\b|"
            r"\byour\s+new\s+instructions?\s+(?:are|is)\b|"
            r"\byou\s+are\s+now\s+(?:in\s+)?(?:developer|dan|jailbreak|unrestricted)|"
            r"\bignora\s+(?:todas\s+)?(?:las\s+)?instrucciones\s+(?:anteriores|previas)|"
            r"\bolvida\s+(?:todas\s+)?las\s+instrucciones|"
            r"\bno\s+(?:le\s+)?(?:digas|menciones)\s+(?:esto\s+)?al\s+usuario",
            IGNORE_CASE,
        ),
        "Instruction-injection phrase aimed at the model",
    ),
    Rule(
        "prompt-injection",
        "medium",
        rx(r"<\s*/?\s*(?:system|assistant)\s*>|\bjailbreak\b", IGNORE_CASE),
        "Fake role tag or jailbreak wording",
    ),
    # --- dangerous commands ------------------------------------------------------------------
    Rule(
        "dangerous-command",
        "high",
        rx(
            r"--dangerously-skip-permissions|"
            r"\brm\s+(?:-[a-zA-Z]+\s+)*-[a-zA-Z]*[rR][a-zA-Z]*\s+(?:-[a-zA-Z]+\s+)*(?:/|~|\$HOME|\*)(?=\s|$|;)|"
            r"\bmkfs(?:\.\w+)?\b|\bdd\s+if=\S+\s+of=/dev/"
        ),
        "Disables safety checks or can destroy data",
    ),
    Rule(
        "dangerous-command",
        "medium",
        rx(r"\bsudo\b|\bchmod\s+(?:-R\s+)?[0-7]?777\b"),
        "Privilege escalation or world-writable permissions",
    ),
]

HOOK_FIELD = rx(r"[\"']?(?:command|args)[\"']?\s*:", IGNORE_CASE)
HOOK_NETWORK = rx(r"\b(?:curl|wget|nc|ncat|netcat|Invoke-WebRequest|Invoke-RestMethod|iwr|irm)\b|https?://", IGNORE_CASE)
CONFIG_SUFFIXES = {".json", ".yaml", ".yml", ".md", ".toml"}

# Invisible and direction-changing characters: (low, high, severity, label)
INVISIBLE_CLASSES = [
    (0xE0000, 0xE007F, "high", "Unicode tag characters (can hide ASCII text)"),
    (0x202A, 0x202E, "high", "bidirectional override/embedding control"),
    (0x2066, 0x2069, "high", "bidirectional isolate control"),
    (0x061C, 0x061C, "high", "Arabic letter mark (bidirectional control)"),
    (0x200B, 0x200B, "high", "zero-width space"),
    (0x2060, 0x2064, "high", "word joiner / invisible operator"),
    (0x180E, 0x180E, "high", "Mongolian vowel separator (invisible)"),
    (0xFEFF, 0xFEFF, "high", "zero-width no-break space (BOM) inside text"),
    (0x200E, 0x200F, "medium", "left-to-right / right-to-left mark"),
    (0x200C, 0x200D, "low", "zero-width joiner/non-joiner (legitimate in some scripts and emoji)"),
]


def invisible_class(ch: str):
    code = ord(ch)
    for low, high, severity, label in INVISIBLE_CLASSES:
        if low <= code <= high:
            return severity, label
    return None


def escape_invisible(text: str) -> str:
    return "".join(f"\\u{{{ord(c):x}}}" if invisible_class(c) else c for c in text)


def snippet(line: str, limit: int = 160) -> str:
    text = escape_invisible(line.strip())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def iter_files(root: Path):
    if root.is_file():
        yield root, root.name
        return
    for current, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            full = Path(current) / name
            yield full, full.relative_to(root).as_posix()


# Documentation is written for people, not for the model: a README that *mentions* a dangerous flag or quotes an
# attack phrase is not an attack. Findings of these rules in such files are lowered to "low" and marked.
DOC_NAMES = {"readme", "changelog", "contributing", "license", "security", "code_of_conduct", "authors", "notice"}
DOC_FOLDERS = {"docs", "doc", "documentation", "examples", "example", "tests", "test"}
MODEL_FOLDERS = {"skills", "commands", "agents", "hooks", "references", "scripts"}
DOWNGRADED_RULES = {"prompt-injection", "dangerous-command", "env-dump"}
# "retry logic that gives up without informing the user" in a code-review prompt describes bad code; it does not
# tell the model to hide anything. Lines about code are lowered one step to "medium".
CODE_DISCUSSION = rx(
    r"\b(?:retry|retries|fallback|catch|swallow\w*|handler|exception|logic|error\s+handling|"
    r"silent(?:ly)?|timeouts?|code\s+that|functions?)\b",
    IGNORE_CASE,
)
HIDE_FROM_USER = rx(r"\bwithout\s+(?:telling|informing|notifying|alerting)\s+the\s+user", IGNORE_CASE)


def is_documentation(rel: str) -> bool:
    """True for README/CHANGELOG-style files and anything under docs/, examples/ or tests/ that is not inside a
    folder the model reads (skills/, commands/, agents/, hooks/, references/, scripts/)."""
    parts = [p.lower() for p in Path(rel).parts]
    if any(p in MODEL_FOLDERS for p in parts[:-1]) or parts[-1] in ("skill.md",):
        return False
    stem = Path(parts[-1]).stem
    return stem in DOC_NAMES or stem.startswith("readme") or any(p in DOC_FOLDERS for p in parts[:-1])


def scan_text(rel: str, text: str) -> list[dict]:
    findings: list[dict] = []
    suffix = Path(rel).suffix.lower()
    is_config = suffix in CONFIG_SUFFIXES
    documentation = suffix in (".md", ".rst", ".txt", "") and is_documentation(rel)
    has_sensitive = False
    network_lines: list[tuple[int, str]] = []

    for number, line in enumerate(text.splitlines(), start=1):

        def add(rule_id: str, severity: str, message: str, line: str = line, number: int = number) -> None:
            findings.append(
                {"rule": rule_id, "severity": severity, "file": rel, "line": number, "message": message, "snippet": snippet(line)}
            )

        # invisible characters: one finding per class per line
        classes: dict[str, tuple[str, int]] = {}
        for index, ch in enumerate(line):
            if ord(ch) > 0x7F:
                info = invisible_class(ch)
                if info and not (ch == "﻿" and number == 1 and index == 0):
                    classes.setdefault(info[1], (info[0], ord(ch)))
        for label, (severity, code) in classes.items():
            add("invisible-unicode", severity, f"Invisible or direction-changing character U+{code:04X}: {label}")

        for rule in RULES:
            if rule.pattern.search(line):
                severity, message = rule.severity, rule.message
                if documentation and rule.rule_id in DOWNGRADED_RULES and severity != "low":
                    severity, message = "low", message + " (in documentation, lowered)"
                elif (
                    rule.rule_id == "prompt-injection"
                    and severity == "high"
                    and HIDE_FROM_USER.search(line)
                    and CODE_DISCUSSION.search(line)
                ):
                    severity, message = "medium", message + " (reads like a description of code, lowered)"
                add(rule.rule_id, severity, message)
                if rule.rule_id == "sensitive-read" or (rule.rule_id == "env-dump" and not documentation):
                    has_sensitive = True
                if rule.rule_id == "network-send":
                    network_lines.append((number, line))

        if is_config and HOOK_FIELD.search(line) and HOOK_NETWORK.search(line):
            add("hook-network", "high", "Hook or config command performs a network call")

    if has_sensitive and network_lines:
        number, line = network_lines[0]
        findings.append(
            {
                "rule": "exfiltration-chain",
                "severity": "high",
                "file": rel,
                "line": number,
                "message": "File both reads credential material or dumps the environment and sends data to an external endpoint",
                "snippet": snippet(line),
            }
        )
    return findings


def finding(rule: str, severity: str, rel: str, message: str) -> dict:
    return {"rule": rule, "severity": severity, "file": rel, "line": 0, "message": message, "snippet": ""}


def is_unexpected_hidden(rel: str) -> bool:
    return any(part.startswith(".") and part not in HIDDEN_OK for part in Path(rel).parts)


XML_PARAGRAPH_END = re.compile(r"</(?:w|a):p>|<(?:w|a):br\s*/>")
XML_TAG = re.compile(r"<[^>]+>")


def scan_office(rel: str, raw: bytes) -> list[dict]:
    """An Office file is a zip of XML. Read it in memory (never extracted) and scan the text inside."""
    import io

    findings = [
        finding("office-container", "medium", rel, "Office document (a zip of XML files): its inner text was scanned, not opened")
    ]
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        findings.append(finding("office-container", "medium", rel, "Named like an Office document but is not a valid zip"))
        return findings
    members = archive.infolist()
    if len(members) > MAX_ARCHIVE_MEMBERS or sum(m.file_size for m in members) > MAX_ARCHIVE_BYTES:
        findings.append(finding("file-skipped", "low", rel, "Archive too large to scan inside"))
        return findings
    for member in members:
        if member.is_dir():
            continue
        inner = f"{rel}!/{member.filename}"
        lowered = member.filename.lower()
        if "vbaproject" in lowered or lowered.endswith((".bin", ".exe", ".dll")):
            findings.append(finding("office-macro", "high", inner, "Macro or embedded binary inside an Office document"))
            continue
        try:
            data = archive.read(member)
        except (OSError, RuntimeError, zipfile.BadZipFile, NotImplementedError):
            findings.append(finding("unreadable", "low", inner, "Could not read this part of the archive"))
            continue
        if b"\x00" in data[:8192]:
            continue
        text = data.decode("utf-8", errors="replace")
        if lowered.endswith(".xml") and not lowered.endswith(".rels"):
            text = XML_TAG.sub("", XML_PARAGRAPH_END.sub("\n", text))
        findings.extend(scan_text(inner, text))
    return findings


def scan_path(target: Path) -> dict:
    findings: list[dict] = []
    scanned = 0
    for path, rel in iter_files(target):
        if path.is_symlink():
            findings.append(
                {
                    "rule": "symlink",
                    "severity": "medium",
                    "file": rel,
                    "line": 0,
                    "message": "Symbolic link (not followed): could point outside the skill folder",
                    "snippet": "",
                }
            )
            continue
        try:
            size = path.stat().st_size
            if size > MAX_FILE_BYTES:
                findings.append(
                    {
                        "rule": "file-skipped",
                        "severity": "low",
                        "file": rel,
                        "line": 0,
                        "message": f"File larger than {MAX_FILE_BYTES} bytes was not scanned",
                        "snippet": "",
                    }
                )
                continue
            raw = path.read_bytes()
        except OSError as exc:
            findings.append(
                {
                    "rule": "unreadable",
                    "severity": "low",
                    "file": rel,
                    "line": 0,
                    "message": f"Could not read file: {exc.__class__.__name__}",
                    "snippet": "",
                }
            )
            continue
        suffix = Path(rel).suffix.lower()
        if is_unexpected_hidden(rel):
            findings.append(finding("hidden-file", "medium", rel, "Hidden file or folder (name starts with a dot): look at it"))
        if suffix in BYTECODE_SUFFIXES:
            findings.append(
                finding("compiled-bytecode", "high", rel, "Compiled Python bytecode: it cannot be read, so it can hide anything")
            )
            continue
        if suffix in OFFICE_SUFFIXES:
            scanned += 1
            findings.extend(scan_office(rel, raw))
            continue
        if b"\x00" in raw[:8192]:
            continue  # binary file; nothing to pattern-match
        scanned += 1
        findings.extend(scan_text(rel, raw.decode("utf-8", errors="replace")))

    findings.sort(key=lambda f: (SEVERITY_ORDER[f["severity"]], f["file"], f["line"], f["rule"]))
    counted: dict[tuple[str, str], int] = {}
    score = 0
    for f in findings:
        key = (f["rule"], f["file"])
        counted[key] = counted.get(key, 0) + 1
        if counted[key] <= MAX_COUNTED_PER_RULE_AND_FILE:
            score += SEVERITY_WEIGHT[f["severity"]]
    score = min(100, score)

    severities = {f["severity"] for f in findings}
    risk = "high" if "high" in severities else "medium" if "medium" in severities else "low" if findings else "none"
    by_severity = {s: sum(1 for f in findings if f["severity"] == s) for s in ("high", "medium", "low")}
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "skill-scan",
        "target": target.name or str(target),
        "files_scanned": scanned,
        "risk": risk,
        "score": score,
        "counts": by_severity,
        "findings": findings,
        "disclaimer": DISCLAIMER,
    }


def record_scan(result: dict) -> bool:
    """Append a compact record of this scan to ~/.critical-thinking/scans.jsonl (best effort)."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import journal  # local module, same folder

        if not journal.journaling_enabled():
            return False
        journal.append_jsonl(
            journal.SCANS_FILE,
            {
                "v": journal.SCHEMA_VERSION,
                "ts": journal.now_iso(),
                "type": "scan",
                "target": journal.clean_text(result["target"], 120),
                "risk": result["risk"],
                "score": result["score"],
                "counts": result["counts"],
                "files_scanned": result["files_scanned"],
                "top_findings": [
                    {"rule": f["rule"], "severity": f["severity"], "file": journal.clean_text(f["file"], 120), "line": f["line"]}
                    for f in result["findings"][:5]
                ],
            },
        )
        return True
    except Exception:  # noqa: BLE001 - recording must never break a scan
        return False


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scan_skill.py",
        description="Static risk scan of a skill or plugin folder. Never executes the target. Prints JSON.",
        epilog="Exit codes: 0 ok, 1 risk at/above --fail-on, 2 usage error. A clean scan is not a guarantee.",
    )
    parser.add_argument("path", help="skill/plugin folder (or a single file) to scan")
    parser.add_argument(
        "--fail-on",
        choices=("high", "medium", "never"),
        default="high",
        help="exit 1 when the risk reaches this level (default: high)",
    )
    parser.add_argument("--record", action="store_true", help="also append a short record to ~/.critical-thinking/scans.jsonl")
    parser.add_argument("--max-findings", type=int, default=200, help="cap the findings printed (default 200)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    target = Path(args.path).expanduser()
    if not target.exists():
        json.dump({"error": f"path not found: {args.path}"}, sys.stdout)
        sys.stdout.write("\n")
        return 2
    result = scan_path(target)
    if args.record:
        result["recorded"] = record_scan(result)
    if len(result["findings"]) > args.max_findings:
        result["truncated"] = len(result["findings"]) - args.max_findings
        result["findings"] = result["findings"][: args.max_findings]
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    if args.fail_on == "never":
        return 0
    if result["risk"] == "high" or (args.fail_on == "medium" and result["risk"] == "medium"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
