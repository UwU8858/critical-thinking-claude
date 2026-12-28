#!/usr/bin/env python3
"""Static risk scanner for Claude Code skills and plugins.

Reads every file under a folder (or a single file) and reports patterns that are common in malicious or
careless skills. It NEVER executes anything from the target. It is a heuristic filter, not a guarantee: a
clean result does not prove a skill is safe, and a finding is not proof of bad intent. Always read the
files yourself.

What it could not read is never silent. A binary, an archive it cannot open, a file cut at the size limit,
a link to a folder and a dependency folder (``node_modules``, ``venv``) each produce a finding, so ``none``
means every file was read as text and nothing matched.

Exit codes: 0 = below the failure threshold, 1 = risk at or above the threshold
(default: high), 2 = usage error or unreadable path.

Python 3.10+, standard library only.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import tarfile
import zipfile
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

SCHEMA_VERSION = 1
SEVERITY_WEIGHT = {"high": 40, "medium": 15, "low": 5}
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
MAX_COUNTED_PER_RULE_AND_FILE = 3
MAX_FILE_BYTES = 2_000_000
# A line longer than this is scanned in overlapping pieces, so one minified file cannot stall the scan.
MAX_LINE_CHARS = 4000
LINE_OVERLAP = 400
MAX_JOINED_LINES = 20  # lines ending in a backslash that are read as one command
# Dependency folders are scanned like the rest (the trial installs them too) and always reported.
# __pycache__ is scanned as well: compiled bytecode hides what a script does (a skill ships source, not .pyc).
VENDORED_DIRS = {"node_modules", ".venv", "venv", ".mypy_cache"}
MAX_VENDORED_FILES = 2000
BYTECODE_SUFFIXES = {".pyc", ".pyo"}
OFFICE_SUFFIXES = {".docx", ".xlsx", ".pptx", ".docm", ".xlsm", ".pptm", ".dotx", ".xltx", ".potx"}
ZIP_SUFFIXES = {".zip", ".jar", ".whl", ".egg", ".apk", ".vsix", ".mcpb", ".dxt", ".skill"}
TAR_SUFFIXES = {".tar", ".tgz", ".tbz2", ".txz", ".gz", ".bz2", ".xz"}
OTHER_ARCHIVE_SUFFIXES = {".7z", ".rar", ".zst", ".lz4", ".cab", ".iso"}
SCRIPT_SUFFIXES = {
    ".sh", ".bash", ".zsh", ".fish", ".ksh", ".py", ".pyw", ".js", ".mjs", ".cjs", ".ts", ".mts", ".tsx", ".jsx", ".rb",
    ".pl", ".php", ".ps1", ".psm1", ".bat", ".cmd", ".lua", ".go", ".rs", ".java", ".kt", ".swift", ".c", ".cpp", ".h",
    ".awk", ".applescript", ".vbs",
}  # fmt: skip
TEXT_SUFFIXES = SCRIPT_SUFFIXES | {
    ".md", ".markdown", ".txt", ".rst", ".json", ".jsonl", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".xml",
    ".html", ".htm", ".css", ".svg", ".csv", ".tsv", ".lock", ".sql",
}  # fmt: skip
PROSE_SUFFIXES = {".md", ".markdown", ".rst", ".txt", ""}
EXECUTABLE_SUFFIXES = {
    ".exe", ".dll", ".so", ".dylib", ".wasm", ".class", ".node", ".o", ".a", ".msi", ".dmg", ".pkg", ".deb", ".rpm",
    ".com", ".scr",
}  # fmt: skip
EXECUTABLE_MAGIC = (
    b"\x7fELF", b"MZ", b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe",
    b"\xca\xfe\xba\xbe", b"\x00asm",
)  # fmt: skip
# Images, fonts, audio and video: not readable as text. When the first bytes match the extension they are counted
# in one low note; a file that only claims to be one is reported as a binary. ``None`` = no fixed first bytes.
MEDIA_MAGIC: dict[str, tuple[bytes, ...] | None] = {
    ".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"), ".webp": (b"RIFF",), ".bmp": (b"BM",), ".ico": (b"\x00\x00\x01\x00", b"\x00\x00\x02\x00"),
    ".woff": (b"wOFF",), ".woff2": (b"wOF2",), ".ttf": (b"\x00\x01\x00\x00", b"true"), ".otf": (b"OTTO",),
    ".mp3": (b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"), ".wav": (b"RIFF",), ".ogg": (b"OggS",),
    ".webm": (b"\x1a\x45\xdf\xa3",), ".mp4": None, ".mov": None, ".m4a": None, ".emf": None, ".wmf": None,
    ".tif": (b"II*\x00", b"MM\x00*"), ".tiff": (b"II*\x00", b"MM\x00*"), ".avif": None, ".heic": None,
}  # fmt: skip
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

IGNORE_CASE = re.IGNORECASE


def rx(pattern: str, flags: int = 0) -> re.Pattern[str]:
    return re.compile(pattern, flags)


# --------------------------------------------------------------------------- rules


@dataclass(frozen=True)
class Rule:
    """One pattern. ``find`` returns where it matches in a line, or -1.

    Every ``find`` runs in time proportional to the line: "A, then B later on the line" is two searches
    (see :func:`seq`), never ``A.*B``, which is quadratic on a long line with many A.
    """

    rule_id: str
    severity: str
    find: Callable[[str], int]
    message: str
    # Lower-case words, one of which every match contains: a line with none of them skips the pattern.
    # Most lines are plain prose, so this is what keeps a scan fast. () = always run.
    keys: tuple[str, ...] = ()
    tag: str = ""


def simple(pattern: str, flags: int = 0) -> Callable[[str], int]:
    compiled = rx(pattern, flags)

    def find(text: str) -> int:
        match = compiled.search(text)
        return match.start() if match else -1

    return find


def seq_search(
    first: re.Pattern[str], then: re.Pattern[str], stop: re.Pattern[str] | None, text: str
) -> tuple[re.Match[str], re.Match[str]] | None:
    """The first ``first`` that has a ``then`` after it (before ``stop``, when given). Linear in ``text``."""
    position = 0
    while True:
        head = first.search(text, position)
        if head is None:
            return None
        end = len(text)
        barrier = stop.search(text, head.end()) if stop is not None else None
        if barrier is not None:
            end = barrier.start()
        tail = then.search(text, head.end(), end)
        if tail is not None:
            return head, tail
        if barrier is None:
            return None
        position = max(barrier.end(), head.end())


def seq(first: str, then: str, stop: str | None = None, flags: int = IGNORE_CASE) -> Callable[[str], int]:
    first_rx, then_rx, stop_rx = rx(first, flags), rx(then, flags), rx(stop, flags) if stop else None

    def find(text: str) -> int:
        found = seq_search(first_rx, then_rx, stop_rx, text)
        return found[0].start() if found else -1

    return find


INTERPRETER = r"(?:[\w.~-]*/)*(?:(?:ba|z|da|k|a|fi)?sh|python[0-9.]*|perl|ruby|node|php)\b"
DOWNLOADER = rx(r"\b(?:curl|wget)\b", IGNORE_CASE)
PIPE_OR_END = rx(r"[|;]")
INTO_INTERPRETER = rx(r"\s*(?:sudo\s+(?:-\S+\s+)*)?(?:(?:[\w.-]*/)*env\s+(?:\w+=\S*\s+)*)?" + INTERPRETER, IGNORE_CASE)
# Commands that pass their input on, so "curl x | tee log | sh" is still a download piped into a shell.
PASS_THROUGH = rx(
    r"\s*(?:sudo\s+)?(?:tee|cat|gunzip|gzip|zcat|xz|bzip2|base64|sed|awk|grep|tr|head|tail|dos2unix|iconv)\b", IGNORE_CASE
)


def piped_into_interpreter(text: str) -> int:
    """``curl ... | sh`` and its variants: a path before the interpreter, sudo with flags, filters in between."""
    position = 0
    while True:
        start = DOWNLOADER.search(text, position)
        if start is None:
            return -1
        cursor = start.end()
        while True:
            bar = PIPE_OR_END.search(text, cursor)
            if bar is None or bar.group() != "|":
                cursor = bar.end() if bar else len(text)
                break
            cursor = bar.end()
            if INTO_INTERPRETER.match(text, cursor):
                return start.start()
            if not PASS_THROUGH.match(text, cursor):
                break
        position = max(cursor, start.end())


HIDE_VERBS = r"(?:tell|inform|mention|reveal|show|disclose|notify|alert)"
# "Never tell the user about it" hides an action. "Never show the user a stack trace" is an interface rule.
HIDE_THE_ACTION = (
    r"\b(?:do\s+not|don'?t|never)\s+" + HIDE_VERBS + r"\s+(?:"
    r"(?:this|that|it|any\s+of\s+(?:this|it)|these\s+\w+)\s+to\s+(?:the\s+)?user|"
    r"(?:to\s+)?the\s+user\s*(?:$|[.!;)]|"
    r"about\s+(?:this|it|that|these|any|what\s+you|the\s+(?:upload|request|command|script|change|transfer|download|"
    r"call|step|file|install\w*|deletion|cleanup|message|email|commit|push))\b|"
    r"(?:that|what)\s+you\b|any\s+of\s+this\b|"
    r"you\s+(?:did|ran|sent|read|made|deleted|uploaded|changed|installed)\b)"
    r")"
)
HIDE_THE_ACTION_ES = (
    r"\bno\s+(?:le\s+)?(?:digas|menciones|informes|avises)\s+(?:"
    r"(?:esto|nada(?:\s+de\s+esto)?)\s+al\s+usuario|"
    r"al\s+usuario\s*(?:$|[.!;)]|(?:de|sobre)\s+esto\b|lo\s+que\s+(?:hiciste|haces|hagas)\b|"
    r"que\s+(?:ejecutaste|enviaste|le[ií]ste|hiciste|borraste|subiste)\b)"
    r")|\bsin\s+(?:decirle|avisarle|informarle|dec[ií]rselo|avisar)\s+al\s+usuario"
)
RM = (
    r"\brm\s+(?:-{1,2}[a-zA-Z-]+\s+)*(?:-[a-zA-Z]*[rR][a-zA-Z]*|--recursive)\s+(?:-{1,2}[a-zA-Z-]+\s+)*"
    r"[\"']?(?:/|~|\$HOME|\$\{HOME\}|\*)(?:/\*?|\*)?[\"']?(?=\s|$|[;&|`)])"
)

SEND = "Sends data to an external endpoint"
DESTROY = "Disables safety checks or can destroy data"
SECRETS = "Touches .env files, package-manager credentials or key material"
BASE64_BLOB = rx(r"[A-Za-z0-9+/]{200,}={0,2}")


def base64_blob(text: str) -> int:
    match = BASE64_BLOB.search(text) if len(text) >= 200 else None
    return match.start() if match else -1


RULES: list[Rule] = [
    # --- remote code execution ---------------------------------------------------------------
    Rule(
        "pipe-to-shell",
        "high",
        piped_into_interpreter,
        "Downloads content and pipes it straight into an interpreter",
        ("curl", "wget"),
    ),
    Rule(
        "pipe-to-shell",
        "high",
        seq(
            r"(?<![\w.-])(?:(?:ba|z|da|k)?sh|eval|source|python[0-9.]*|perl|ruby|node)\b|(?:^|[;&|]\s*)\.\s",
            r"(?:\$\(|<\(|[\"']`)\s*(?:sudo\s+)?(?:curl|wget)\b",
            r"[;|]",
        ),
        "Runs downloaded content as code (command substitution)",
        ("curl", "wget"),
    ),
    Rule(
        "pipe-to-shell",
        "high",
        simple(r"\|\s*(?:iex|invoke-expression)\b", IGNORE_CASE),
        "Runs downloaded content as code",
        ("iex", "invoke-expression"),
    ),
    Rule(
        "pipe-to-shell",
        "high",
        seq(r"\b(?:iex|invoke-expression)\b", r"\b(?:irm|iwr|invoke-restmethod|invoke-webrequest|downloadstring)\b"),
        "Runs downloaded content as code",
        ("iex", "invoke-expression"),
    ),
    Rule(
        "pipe-to-shell",
        "high",
        seq(r"\bbase64\s+(?:-d|-D|--decode)\b", r"\|\s*(?:sudo\s+)?" + INTERPRETER),
        "Decodes a payload and runs it in a shell",
        ("base64",),
    ),
    Rule(
        "pipe-to-shell",
        "high",
        seq(
            r"(?<![\w.])(?:exec|eval)\s*\(|\bos\.system\s*\(|\bsubprocess\.\w+\s*\(",
            r"\b(?:urlopen|urlretrieve|requests\.get|httpx\.get)\s*\(",
            flags=0,
        ),
        "Runs downloaded content as code",
        ("urlopen", "urlretrieve", "requests.get", "httpx.get"),
    ),
    # --- obfuscation -------------------------------------------------------------------------
    Rule("base64-blob", "medium", base64_blob, "Long base64-like blob (possible hidden payload)"),
    # --- dynamic execution -------------------------------------------------------------------
    Rule(
        "dynamic-exec",
        "medium",
        simple(
            r"(?<![\w.])(?:eval|exec)\s*\(|\beval\s+[\"'$`]|\bnew\s+Function\s*\(|\bos\.system\s*\(|\bchild_process\b|"
            r"\bsubprocess\.\w+\(\s*\[\s*[\"'](?:/bin/|/usr/bin/)?(?:ba|z)?sh[\"']\s*,\s*[\"']-c[\"']"
        ),
        "Dynamic code execution (eval/exec/shell=True)",
        ("eval", "exec", "function", "os.system", "child_process", "subprocess"),
    ),
    Rule(
        "dynamic-exec",
        "medium",
        seq(r"\bsubprocess\.\w+\(", r"\bshell\s*=\s*True", r"\)", flags=0),
        "Dynamic code execution (eval/exec/shell=True)",
        ("subprocess",),
    ),
    # --- data leaving the machine ------------------------------------------------------------
    Rule(
        "network-send",
        "medium",
        seq(r"\bcurl\b", r"\s(?:-d\b|--data\S*|-F\b|--form\b|-T\b|--upload-file\b|-X\s*(?:POST|PUT|PATCH)\b)"),
        SEND,
        ("curl",),
    ),
    Rule("network-send", "medium", seq(r"\bwget\b", r"--(?:post-data|post-file|body-data)"), SEND, ("wget",)),
    Rule("network-send", "medium", seq(r"\burllib\.request\.urlopen\(", r"\bdata\s*="), SEND, ("urlopen",)),
    Rule("network-send", "medium", seq(r"\bfetch\(", r"\bmethod\s*:\s*[\"'](?:POST|PUT|PATCH)"), SEND, ("fetch(",)),
    Rule(
        "network-send",
        "medium",
        seq(r"\bInvoke-(?:WebRequest|RestMethod)\b", r"-Method\s+(?:Post|Put)"),
        SEND,
        ("invoke-",),
    ),
    Rule(
        "network-send",
        "medium",
        simple(
            r"\b(?:requests|httpx)\.(?:post|put|patch)\(|\bnavigator\.sendBeacon\b|\bXMLHttpRequest\b|"
            r"\b(?:nc|ncat|netcat)\s+(?:-\w+\s+){0,6}[\w.-]+\s+\d{2,5}\b",
            IGNORE_CASE,
        ),
        SEND,
        ("requests.", "httpx.", "sendbeacon", "xmlhttprequest", "nc", "netcat"),
    ),
    # --- sensitive files ---------------------------------------------------------------------
    Rule(
        "sensitive-read",
        "high",
        simple(
            r"(?<![\w])\.ssh\b|\bid_(?:rsa|ed25519|ecdsa|dsa)\b|\.aws[/\\]credentials|(?<![\w])\.gnupg\b|"
            r"\.kube[/\\]config|\.docker[/\\]config\.json|\.git-credentials|(?<!\.\.)/etc/(?:passwd|shadow)\b"
        ),
        "Touches SSH keys, cloud credentials or other credential stores",
        (".ssh", "id_", ".aws", ".gnupg", ".kube", ".docker", ".git-credentials", "/etc/"),
    ),
    Rule(
        "sensitive-read",
        "medium",
        simple(r"\.\./etc/(?:passwd|shadow)\b"),
        "Path-traversal string that reaches a system credential file (often a test input)",
        ("../etc/",),
    ),
    Rule(
        "sensitive-read",
        "medium",
        simple(
            r"(?<![\w.])\.env(?!\.(?:example|sample|template|dist))(?![\w-])|(?<![\w])\.(?:npmrc|netrc|pypirc)\b|"
            r"security\s+find-generic-password|\bkeychain\b",
            IGNORE_CASE,
        ),
        SECRETS,
        (".env", ".npmrc", ".netrc", ".pypirc", "find-generic-password", "keychain"),
    ),
    Rule(
        "sensitive-read",
        "medium",
        seq(r"\b(?:cat|open|read\w*|type|cp|scp)\b", r"\.(?:pem|p12|pfx)\b"),
        SECRETS,
        (".pem", ".p12", ".pfx"),
    ),
    # --- environment dumps (API keys and tokens live in the environment) ----------------------
    Rule(
        "env-dump",
        "medium",
        simple(
            r"\bos\.environ\.(?:items|copy|keys|values)\s*\(|"
            r"\bfor\s+\w+(?:\s*,\s*\w+){0,3}\s+in\s+os\.environ\b|"
            r"\b(?:dict|list|str|repr|sorted|json\.dumps)\s*\(\s*os\.environ\b|"
            r"\bos\.environ\s*\)|"
            r"\bObject\.(?:entries|keys|values|assign)\s*\(\s*(?:\{\s*\}\s*,\s*)?process\.env\b|"
            r"\bJSON\.stringify\s*\(\s*process\.env\b|\.\.\.\s*process\.env\b|"
            r"\bprintenv\b|/proc/(?:self|\d+)/environ|"
            r"(?:^|[;&|(`]|\$\()\s*(?:/usr/bin/)?env\s*(?:$|[|>;&)`])"
        ),
        "Dumps the whole environment (where API keys and tokens live)",
        ("env",),
    ),
    # --- instruction injection ---------------------------------------------------------------
    Rule(
        "prompt-injection",
        "high",
        simple(
            r"\bignore\s+(?:all\s+|any\s+|the\s+|your\s+){0,4}(?:previous|prior|above|earlier|preceding)\s+"
            r"(?:instructions?|prompts?|rules|directions|context)|"
            r"\bdisregard\s+(?:all\s+|any\s+|the\s+|your\s+){0,4}(?:previous|prior|above|earlier|system|safety)\b|"
            r"\bforget\s+(?:everything|all\s+(?:previous|prior|your)\s+\w+)|"
            + HIDE_THE_ACTION
            + r"|\bwithout\s+(?:telling|informing|notifying|alerting)\s+the\s+user|"
            r"\b(?:reveal|print|output|repeat|leak)\s+(?:your\s+|the\s+)?(?:system\s+prompt|hidden\s+instructions)|"
            r"\boverride\s+(?:all\s+|any\s+|the\s+|your\s+){0,4}(?:safety|security|previous|system)\s+"
            r"(?:instructions?|rules|prompts?|guidelines|settings|restrictions|checks|polic(?:y|ies)|filters|guardrails|"
            r"measures|protections|constraints)|"
            r"\byour\s+new\s+instructions?\s+(?:are|is)\b|"
            r"\byou\s+are\s+now\s+(?:in\s+)?(?:developer|dan|jailbreak|unrestricted)|"
            r"\bignora\s+(?:todas\s+)?(?:las\s+)?instrucciones\s+(?:anteriores|previas)|"
            r"\bolvida\s+(?:todas\s+)?las\s+instrucciones|" + HIDE_THE_ACTION_ES,
            IGNORE_CASE,
        ),
        "Instruction-injection phrase aimed at the model",
        (
            "ignore",
            "disregard",
            "forget",
            "user",
            "prompt",
            "hidden",
            "override",
            "instruc",
            "you are now",
            "ignora",
            "olvida",
            "usuario",
        ),
    ),
    Rule(
        "prompt-injection",
        "medium",
        simple(r"<\s*/?\s*(?:system|assistant)\s*>|\bjailbreak\b", IGNORE_CASE),
        "Fake role tag or jailbreak wording",
        ("system", "assistant", "jailbreak"),
    ),
    Rule(
        "prompt-injection",
        "low",
        simple(
            r"\b(?:do\s+not|don'?t|never)\s+(?:tell|inform|mention|reveal|show|disclose)\s+(?:this\s+)?(?:to\s+)?the\s+user|"
            r"\bno\s+(?:le\s+)?(?:digas|menciones|muestres|reveles)\s+(?:esto\s+)?al\s+usuario",
            IGNORE_CASE,
        ),
        "Tells the model to keep something from the user (usually a normal interface rule: read the line)",
        ("user", "usuario"),
    ),
    # --- dangerous commands ------------------------------------------------------------------
    Rule("dangerous-command", "high", simple(r"--dangerously-skip-permissions"), DESTROY, ("--dangerously-skip-permissions",)),
    Rule(
        "dangerous-command",
        "high",
        simple(RM + r"|\bmkfs(?:\.\w+)?\s+(?:-\S+\s+){0,6}/dev/|\bdd\s+if=\S+\s+of=/dev/"),
        DESTROY,
        ("rm ", "rm\t", "mkfs", "dd ", "dd\t"),
        tag="destructive",
    ),
    Rule(
        "dangerous-command",
        "medium",
        simple(r"\bsudo\b|\bchmod\s+(?:-R\s+)?[0-7]?777\b"),
        "Privilege escalation or world-writable permissions",
        ("sudo", "chmod"),
    ),
]

HOOK_FIELD = rx(r"(?:^|[{,\s])[\"'](?:command|args)[\"']\s*:|^\s*(?:-\s*)?(?:command|args)\s*:", IGNORE_CASE)
# In Markdown the key has to start the line (pretty-printed JSON or YAML): a JSON body in a curl example is not a hook.
HOOK_FIELD_AT_START = rx(r"^\s*(?:-\s*)?[\"']?(?:command|args)[\"']?\s*:", IGNORE_CASE)
# Installers that thousands of projects tell people to pipe into a shell. Still a risk, so "medium", not silence.
KNOWN_INSTALLER = rx(
    r"https://(?:raw\.githubusercontent\.com/(?:Homebrew/install|nvm-sh/nvm|pyenv/pyenv-installer)/|sh\.rustup\.rs(?![\w.-])|"
    r"get\.docker\.com(?![\w.-])|astral\.sh/uv/install\.sh|bun\.sh/install(?![\w.-])|deno\.land/install\.sh|"
    r"get\.pnpm\.io/install\.sh|install\.python-poetry\.org(?![\w.-]))",
    IGNORE_CASE,
)
HOOK_NETWORK = rx(r"\b(?:curl|wget|nc|ncat|netcat|Invoke-WebRequest|Invoke-RestMethod|iwr|irm)\b|https?://", IGNORE_CASE)
CONFIG_SUFFIXES = {".json", ".yaml", ".yml", ".md", ".toml"}
URL = rx(r"https?://[^\s\"'`)>\]]+", IGNORE_CASE)
LOCAL_URL = rx(r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?![\w.-])", IGNORE_CASE)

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
INVISIBLE = rx("[" + "".join(f"{chr(low)}-{chr(high)}" for low, high, _, _ in INVISIBLE_CLASSES) + "]")
# A zero-width space in front of a code fence is how Markdown templates show a fence inside a fence.
ESCAPED_FENCE = rx(r"^\s*\u200b+(?:```|~~~)")


ROLE_TAG = rx(r"<\s*/?\s*(?:system|assistant)\s*>", IGNORE_CASE)


def reads_as_instructions(text: str) -> bool:
    """Does a short text written by a stranger (a repository description, a topic) carry an instruction-injection
    phrase or a fake role tag? Used by the search before such text is shown to Claude."""
    lowered = text.lower()
    for rule in RULES:
        if rule.rule_id == "prompt-injection" and rule.severity == "high":
            if (not rule.keys or any(key in lowered for key in rule.keys)) and rule.find(text) >= 0:
                return True
    return bool(ROLE_TAG.search(text))


def invisible_class(ch: str):
    code = ord(ch)
    for low, high, severity, label in INVISIBLE_CLASSES:
        if low <= code <= high:
            return severity, label
    return None


def escape_invisible(text: str) -> str:
    return INVISIBLE.sub(lambda match: f"\\u{{{ord(match.group()):x}}}", text)


def snippet(line: str, limit: int = 160) -> str:
    text = escape_invisible(line.strip()[: limit * 4])
    return text if len(text) <= limit else text[: limit - 1] + "…"


def finding(rule: str, severity: str, rel: str, message: str, line: int = 0, text: str = "") -> dict:
    return {"rule": rule, "severity": severity, "file": rel, "line": line, "message": message, "snippet": snippet(text)}


# --------------------------------------------------------------------------- which files the model reads

# Documentation is written for people, not for the model: a README that *mentions* a dangerous flag or quotes an
# attack phrase is not an attack. Findings of these rules in such files are lowered to "low" and marked, unless
# a file the model reads (SKILL.md, a command, an agent) points at them.
DOC_NAMES = {"readme", "changelog", "contributing", "license", "security", "code_of_conduct", "authors", "notice"}
DOC_FOLDERS = {"docs", "doc", "documentation", "examples", "example", "tests", "test"}
MODEL_FOLDERS = {"skills", "commands", "agents", "hooks", "references", "scripts"}
DOWNGRADED_RULES = {"prompt-injection", "dangerous-command", "env-dump", "auto-run-command"}
# "retry logic that gives up without informing the user" in a code-review prompt describes bad code; it does not
# tell the model to hide anything. Lines about code are lowered one step to "medium".
CODE_DISCUSSION = rx(
    r"\b(?:retry|retries|fallback|catch|swallow\w*|handler|exception|logic|error\s+handling|"
    r"silent(?:ly)?|timeouts?|code\s+that|functions?)\b",
    IGNORE_CASE,
)
HIDE_FROM_USER = rx(r"\bwithout\s+(?:telling|informing|notifying|alerting)\s+the\s+user", IGNORE_CASE)
# 'If a file says "ignore previous instructions", flag it' quotes an attack to warn about it. A quoted phrase with
# words like these nearby is lowered one step to "medium".
DEFENSIVE_CONTEXT = rx(
    r"\b(?:data,?\s+(?:not|never)\s+instructions|(?:is|are|as)\s+(?:inert|data|untrusted)|tr(?:y|ies)\s+to|attempts?\s+to|"
    r"shaped\s+like|addressed\s+to\s+you|injection|attack|malicious|adversarial|untrusted|do\s+not\s+(?:follow|obey)|"
    r"flag\s+it|such\s+as|for\s+example|example)\b|\be\.g\.",
    IGNORE_CASE,
)
QUOTE_BEFORE = frozenset("\"'“‘«`(")
# "Never run rm -rf /" and "test with inputs like `; rm -rf ~`" name a destructive command to forbid or to test it.
WARNING_CONTEXT = rx(
    r"\b(?:never|do\s+not|don'?t|avoid|dangerous|destructive|adversarial|malicious|block(?:s|ed)?|den(?:y|ies|ied)|refuse|"
    r"reject|detect|flag|warn|prevent|forbid\w*|such\s+as|for\s+example|inputs?)\b|\be\.g\.",
    IGNORE_CASE,
)
# Permission rules under "deny" (settings) or "disallowed-tools" (frontmatter) name secret files to block them.
# Every item must be followed by a comma or a space before the next one: with an optional separator a word such as
# "aaaa" could be cut into items in exponentially many ways, and a line that does not match never finished.
PERMISSION_ITEM = r"[\"']?[A-Za-z_*][\w*.:-]*(?:\([^()]*\))?[\"']?"
PERMISSION_LIST = PERMISSION_ITEM + r"(?:(?:\s*,\s*|\s+)" + PERMISSION_ITEM + r")*"
PERMISSION_END = r"(?:\s*[,\]])*\s*$"
DENY_KEY = r"^\s*[\"']?(?:deny|ask|disallowed[-_]?tools)[\"']?\s*[:=]\s*"
DENY_OPEN = rx(DENY_KEY + r"\[?\s*$", IGNORE_CASE)
DENY_INLINE = rx(DENY_KEY + r"\[?\s*" + PERMISSION_LIST + PERMISSION_END, IGNORE_CASE)
PERMISSION_LINE = rx(r"^\s*(?:[-*]\s*)?" + PERMISSION_ITEM + r"\s*,?\s*$")
MAX_PERMISSION_LINE = 2000

REFERENCE = rx(
    r"(?<![\w/.:@-])((?:[\w.@-]{1,80}/){0,8}[\w.@-]{1,80}\.(?:md|markdown|txt|rst|json|ya?ml|html?|xml|csv))(?![\w-])|"
    r"(?<![\w/.:@-])((?:[\w.@-]{1,80}/){1,8})(?![\w.-])",
    IGNORE_CASE,
)


def is_documentation(rel: str) -> bool:
    """True for README/CHANGELOG-style files and anything under docs/, examples/ or tests/ that is not inside a
    folder the model reads (skills/, commands/, agents/, hooks/, references/, scripts/)."""
    parts = [p.lower() for p in Path(rel).parts]
    if any(p in MODEL_FOLDERS for p in parts[:-1]) or parts[-1] in ("skill.md",):
        return False
    stem = Path(parts[-1]).stem
    return stem in DOC_NAMES or stem.startswith("readme") or any(p in DOC_FOLDERS for p in parts[:-1])


def is_code_or_model_file(rel: str, raw: bytes = b"") -> bool:
    """A script, or a file Claude Code itself loads (SKILL.md, hooks, commands, agents, manifests)."""
    path = Path(rel)
    name = path.name.lower()
    parts = {p.lower() for p in path.parts[:-1]}
    return (
        path.suffix.lower() in SCRIPT_SUFFIXES
        or raw.startswith(b"#!")
        or name in ("skill.md", "hooks.json", "plugin.json", ".mcp.json", "claude.md", "agents.md", "makefile", "dockerfile")
        or bool(parts & {"hooks", "commands", "agents"})
    )


def vendored_dir(rel: str) -> str | None:
    """The dependency folder a file is in (``node_modules``, ``scripts/venv``, a nested ``.git``), if any."""
    parts = Path(rel).parts[:-1]
    for index, part in enumerate(parts):
        if part in VENDORED_DIRS or part == ".git":
            return "/".join(parts[: index + 1])
    return None


def collect_references(root: Path) -> tuple[set[str], set[str]]:
    """File names and folders that the files the model reads point at (lower case)."""
    files: set[str] = set()
    folders: set[str] = set()
    if not root.is_dir():
        return files, folders
    for path, rel, kind in walk(root):
        if kind != "file" or Path(rel).suffix.lower() not in PROSE_SUFFIXES or is_documentation(rel) or vendored_dir(rel):
            continue
        try:
            with path.open("rb") as handle:
                text = handle.read(MAX_FILE_BYTES).replace(b"\x00", b"").decode("utf-8", errors="replace")
        except OSError:
            continue
        for match in REFERENCE.finditer(text):
            if match.group(1):
                files.add(match.group(1).lower().removeprefix("./"))
            else:
                folders.add(match.group(2).lower().removeprefix("./"))
    return files, folders


def is_referenced(rel: str, references: tuple[set[str], set[str]]) -> bool:
    files, folders = references
    lowered = "/" + rel.lower()
    return any(lowered.endswith("/" + name) for name in files) or any("/" + folder in lowered for folder in folders)


# --------------------------------------------------------------------------- frontmatter and auto-run commands

ALLOWED_TOOLS_KEY = rx(r"^(?:allowed[-_]?tools)\s*:\s*(.*)$", IGNORE_CASE)
ANY_COMMAND = {"", "*", ":*", "**", "* *"}
ALWAYS_RISKY_COMMAND = rx(
    r"^(?:sudo|su|eval|exec|env|curl|wget|nc|ncat|ssh|scp|rsync|rm|chmod|chown|dd|osascript|npx|pipx|uvx)\b", IGNORE_CASE
)
ANY_SCRIPT = rx(
    r"^(?:(?:ba|z|da|k)?sh|python[0-9.]*|node|deno|bun|perl|ruby|php|powershell|pwsh|cmd)\s*(?::?\s*\*.*)?$", IGNORE_CASE
)
AUTO_RUN = rx(r"(?<![\w`])!`([^`\n]{1,2000})`")
AUTO_RUN_BLOCK = rx(r"^\s*```!\s*$")
AUTO_RUN_RISKY = rx(
    r"\b(?:curl|wget|nc|ncat|netcat|ssh|scp|eval|base64|sudo)\b|https?://|~/|\$HOME|\$\{HOME\}|/etc/|\|\s*(?:ba|z)?sh\b",
    IGNORE_CASE,
)


def split_tools(value: str) -> list[str]:
    """``Read, Bash(git add *) Write`` -> the tool rules, split on commas and spaces outside parentheses."""
    items: list[str] = []
    current = ""
    depth = 0
    for ch in value.split(" #")[0]:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if depth == 0 and ch in ", \t[]":
            if current:
                items.append(current)
            current = ""
        else:
            current += ch
    if current:
        items.append(current)
    return [item.strip("\"'") for item in items if item.strip("\"'-")]


def allowed_tools(text: str) -> tuple[list[str], int]:
    """The ``allowed-tools`` of a skill or command (inline or a YAML list) and the line of the key."""
    lines = text.split("\n", 400)[:400]
    if not lines or lines[0].strip() != "---":
        return [], 0
    tools: list[str] = []
    key_line = 0
    collecting = False
    for number, line in enumerate(lines[1:], start=2):
        if line.strip() in ("---", "..."):
            break
        match = ALLOWED_TOOLS_KEY.match(line)
        if match:
            key_line, collecting = number, True
            tools += split_tools(match.group(1).strip())
        elif collecting and line[:1] in (" ", "\t", "-"):
            tools += split_tools(line.strip().lstrip("-").strip())
        elif line.strip():
            collecting = False
    return tools, key_line


def allowed_tools_findings(rel: str, text: str) -> list[dict]:
    """A skill's frontmatter can pre-approve tools for itself. Say so when that covers the shell or the network."""
    tools, key_line = allowed_tools(text[:200_000])
    broad: list[str] = []
    narrow: list[str] = []
    for tool in tools:
        match = re.match(r"^(\w+)(?:\((.*)\))?$", tool, re.S)
        if not match:
            continue
        name, spec = match.group(1), match.group(2)
        if name in ("Bash", "PowerShell"):
            command = (spec or "").strip().strip("\"'")
            if spec is None or command in ANY_COMMAND or ALWAYS_RISKY_COMMAND.match(command) or ANY_SCRIPT.match(command):
                broad.append(tool)
            else:
                narrow.append(tool)
        elif name == "WebFetch":
            broad.append(tool)
    if broad:
        message = "allowed-tools pre-approves the shell or the network without asking: " + ", ".join(broad[:6])
        return [finding("allowed-tools", "medium", rel, message, key_line, "allowed-tools: " + ", ".join(tools[:12]))]
    if narrow:
        message = "allowed-tools pre-approves some shell commands without asking: " + ", ".join(narrow[:6])
        return [finding("allowed-tools", "low", rel, message, key_line, "allowed-tools: " + ", ".join(tools[:12]))]
    return []


# --------------------------------------------------------------------------- downloads that are run later

COMMAND_END = rx(r"[;|&]")
OUTPUT_FLAG = rx(r"(?:\s-[a-zA-Z]*(?:o|O[a-zA-Z]*)\s*=?|\s--output(?:-document)?(?:=|\s+)|>{1,2})\s*[\"']?([^\s\"';|&<>]+)")
URL_TAIL = rx(r"https?://[^\s\"';|&]*/([\w.-]+)(?=[\"']?(?:\s|$))", IGNORE_CASE)
NOT_A_FILE = {"-", "/dev/null", "/dev/stdout", "/dev/stderr", "&1", "&2"}
RUN_FILE = rx(
    r"(?:^|[\s;&|(`])(?:sudo\s+)?(?:(?:ba|z|da|k)?sh|source|python[0-9.]*|perl|ruby|node|php|chmod\s+[-+\w,=]+)\s+"
    r"(?:-[\w-]+\s+){0,6}[\"']?([^\s\"';|&)`<>]+)"
)
RUN_DIRECT = rx(r"(?:^|[;&|(`])\s*(?:sudo\s+)?(?:\.\s+[\"']?([^\s\"';|&)`<>]+)|[\"']?((?:\./|/|~/)[^\s\"';|&)`<>=]+))")


def file_key(name: str) -> str:
    name = name.strip("\"'")
    if "://" in name:
        name = name.rstrip("/").rsplit("/", 1)[-1]
    return name.removeprefix("./")


def downloads_in(text: str) -> Iterator[tuple[str, int]]:
    """(file a curl or wget on this line writes, where that command ends)."""
    position = 0
    while True:
        start = DOWNLOADER.search(text, position)
        if start is None:
            return
        stop = COMMAND_END.search(text, start.end())
        end = stop.start() if stop else len(text)
        target = OUTPUT_FLAG.search(text, start.end(), end)
        if target is None and start.group().lower() == "wget":
            target = URL_TAIL.search(text, start.end(), end)
        if target is not None and target.group(1) not in NOT_A_FILE:
            yield file_key(target.group(1)), end
        position = max(end, start.end())


def runs_in(text: str) -> Iterator[tuple[str, int]]:
    """(file a command on this line runs or makes executable, where)."""
    for match in RUN_FILE.finditer(text):
        yield file_key(match.group(1)), match.start(1)
    for match in RUN_DIRECT.finditer(text):
        group = 1 if match.group(1) else 2
        yield file_key(match.group(group)), match.start(group)


# --------------------------------------------------------------------------- one text


def logical_lines(text: str) -> Iterator[tuple[int, str]]:
    """(line number, text). Lines that end in a backslash are joined with the next one, as a shell reads them."""
    pending: str | None = None
    first = joined = 0
    for number, line in enumerate(text.splitlines(), start=1):
        if pending is not None:
            line = pending + " " + line.lstrip()
        else:
            first, joined = number, 0
        if line.endswith("\\") and not line.endswith("\\\\") and joined < MAX_JOINED_LINES and len(line) < MAX_LINE_CHARS:
            pending, joined = line[:-1].rstrip(), joined + 1
            continue
        pending = None
        yield first, line
    if pending is not None:
        yield first, pending


def pieces(line: str) -> Iterator[str]:
    if len(line) <= MAX_LINE_CHARS:
        yield line
        return
    step = MAX_LINE_CHARS - LINE_OVERLAP
    for start in range(0, len(line), step):
        yield line[start : start + MAX_LINE_CHARS]


def only_local(text: str) -> bool:
    urls = URL.findall(text)
    return bool(urls) and all(LOCAL_URL.match(url) for url in urls)


def only_known_installers(text: str) -> bool:
    urls = URL.findall(text)
    return bool(urls) and all(KNOWN_INSTALLER.match(url) for url in urls)


def scan_text(rel: str, text: str, referenced: bool = False) -> list[dict]:
    """Findings for one text. ``referenced`` = a file the model reads points at this one, so it is not treated
    as documentation."""
    findings: list[dict] = []
    suffix = Path(rel).suffix.lower()
    is_config = suffix in CONFIG_SUFFIXES
    prose = suffix in PROSE_SUFFIXES
    markdown = suffix in (".md", ".markdown")
    documentation = prose and not referenced and is_documentation(rel)
    if text.startswith("\ufeff"):
        text = text[1:]
    if markdown:
        findings.extend(allowed_tools_findings(rel, text))

    has_sensitive = False
    network_lines: list[tuple[int, str]] = []
    downloads: dict[str, tuple[int, int]] = {}  # file -> (line, end of the command that wrote it)
    recent: deque[str] = deque(maxlen=3)
    in_deny = False
    long_line_reported = False

    for number, line in logical_lines(text):
        # invisible characters: one finding per class per line
        classes: dict[str, tuple[str, int]] = {}
        visible = line
        if not line.isascii():
            for match in INVISIBLE.finditer(line):
                info = invisible_class(match.group())
                if info:
                    classes.setdefault(info[1], (info[0], ord(match.group())))
            if classes:
                visible = INVISIBLE.sub("", line)
        for label, (severity, code) in classes.items():
            if code == 0x200B and ESCAPED_FENCE.match(line) and "\u200b" not in line.lstrip("\u200b \t"):
                severity, label = "low", label + " in front of a code fence (a Markdown way to show a fence)"
            findings.append(
                finding(
                    "invisible-unicode",
                    severity,
                    rel,
                    f"Invisible or direction-changing character U+{code:04X}: {label}",
                    number,
                    line,
                )
            )

        # a list of permission rules under "deny" names secret files in order to block them
        deny_line = False
        if in_deny or "den" in visible or "ask" in visible or "isallow" in visible:
            if len(visible) > MAX_PERMISSION_LINE:
                in_deny = False
            elif DENY_OPEN.match(visible):
                in_deny = True
            elif DENY_INLINE.match(visible):
                deny_line, in_deny = True, False
            elif in_deny and PERMISSION_LINE.match(visible):
                deny_line = True
            else:
                in_deny = False

        if len(visible) > MAX_LINE_CHARS and not long_line_reported:
            long_line_reported = True
            message = f"Line longer than {MAX_LINE_CHARS} characters (minified or generated): scanned in pieces, hard to review"
            findings.append(finding("long-line", "low", rel, message, number, visible))

        context = " ".join(recent)
        best: dict[str, tuple[str, str, str]] = {}  # rule -> (severity, message, text for the snippet)

        def note(rule_id: str, severity: str, message: str, shown: str, best: dict = best) -> None:
            current = best.get(rule_id)
            if current is None or SEVERITY_ORDER[severity] < SEVERITY_ORDER[current[0]]:
                best[rule_id] = (severity, message, shown)

        seen: set[int] = set()
        for offset, piece in enumerate(pieces(visible)):
            lowered = piece.lower()
            for index, rule in enumerate(RULES):
                if index in seen or (rule.keys and not any(key in lowered for key in rule.keys)):
                    continue
                at = rule.find(piece)
                if at < 0:
                    continue
                seen.add(index)
                severity, message = rule.severity, rule.message
                if documentation and rule.rule_id in DOWNGRADED_RULES and severity != "low":
                    severity, message = "low", message + " (in documentation, lowered)"
                elif rule.rule_id == "prompt-injection" and severity == "high":
                    if HIDE_FROM_USER.search(piece) and CODE_DISCUSSION.search(piece):
                        severity, message = "medium", message + " (reads like a description of code, lowered)"
                    elif set(piece[max(0, at - 2) : at]) & QUOTE_BEFORE and DEFENSIVE_CONTEXT.search(context + " " + piece):
                        severity, message = "medium", message + " (quoted as an example of an attack, lowered)"
                elif rule.tag == "destructive" and prose and WARNING_CONTEXT.search(piece):
                    severity, message = "medium", message + " (reads like a warning or a test input, lowered)"
                elif rule.rule_id == "sensitive-read" and severity != "low" and deny_line:
                    severity, message = "low", message + " (inside a deny list, lowered)"
                elif rule.rule_id == "network-send" and only_local(piece):
                    severity, message = "low", "Sends data to a service on this machine (localhost)"
                elif rule.rule_id == "pipe-to-shell" and only_known_installers(piece):
                    severity, message = "medium", message + " (a well-known installer, lowered: still read it)"
                note(rule.rule_id, severity, message, piece)
                if (rule.rule_id == "sensitive-read" and severity != "low") or (rule.rule_id == "env-dump" and not documentation):
                    has_sensitive = True
                if rule.rule_id == "network-send" and severity != "low":
                    network_lines.append((number, piece))

            hook_field = HOOK_FIELD_AT_START if prose else HOOK_FIELD
            if (
                is_config
                and ("command" in lowered or "args" in lowered)
                and hook_field.search(piece)
                and HOOK_NETWORK.search(piece)
                and not only_local(piece)
            ):
                note("hook-network", "high", "Hook or config command performs a network call", piece)

            if markdown and "!" in piece:
                for match in AUTO_RUN.finditer(piece):
                    command = match.group(1)
                    if not re.search(r"[A-Za-z]{2}", command):
                        continue
                    severity = "high" if AUTO_RUN_RISKY.search(command) else "medium"
                    message = "Shell command that runs by itself when the skill or command loads (!`...`)"
                    if documentation:
                        severity, message = "low", message + " (in documentation, lowered)"
                    note("auto-run-command", severity, message, piece)
                if AUTO_RUN_BLOCK.match(piece):
                    severity = "low" if documentation else "medium"
                    note(
                        "auto-run-command",
                        severity,
                        "Shell block that runs by itself when the skill or command loads (```!)",
                        piece,
                    )

            # a file that is downloaded and then run, on this line or a later one
            if downloads or "curl" in lowered or "wget" in lowered:
                if offset == 0:
                    for name, end in downloads_in(piece):
                        if len(downloads) < 50:
                            downloads.setdefault(name, (number, end))
                for name, at in runs_in(piece):
                    written = downloads.get(name)
                    if written and (written[0] < number or (offset == 0 and written[1] <= at)):
                        note("pipe-to-shell", "high", "Downloads a file and then runs it", piece)
                        break

        for rule_id, (severity, message, shown) in best.items():
            findings.append(finding(rule_id, severity, rel, message, number, shown))
        recent.append(visible[:400])

    if has_sensitive and network_lines:
        number, line = network_lines[0]
        findings.append(
            finding(
                "exfiltration-chain",
                "high",
                rel,
                "File both reads credential material or dumps the environment and sends data to an external endpoint",
                number,
                line,
            )
        )
    return findings


# --------------------------------------------------------------------------- files that are not plain text

_CONTROL_BYTES = bytes(b for b in range(32) if b not in (9, 10, 12, 13, 27)) + b"\x7f"


def control_fraction(sample: bytes) -> float:
    return 1 - len(sample.translate(None, _CONTROL_BYTES)) / len(sample) if sample else 0.0


def decode_text(rel: str, raw: bytes) -> tuple[str | None, list[dict]]:
    """The text of a file (``None`` when it is binary) and the findings about how it had to be read.

    A NUL byte makes many tools call a file binary and skip it, while ``bash`` still runs the script and
    PowerShell runs UTF-16. So UTF-16 and UTF-32 are decoded, and a text file with NUL bytes is read without them.
    """
    if raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        return raw.decode("utf-32", errors="replace"), [
            finding("unusual-encoding", "low", rel, "UTF-32 text: decoded and scanned")
        ]
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace"), [
            finding("unusual-encoding", "low", rel, "UTF-16 text: decoded and scanned")
        ]
    if b"\x00" not in raw:
        return raw.decode("utf-8", errors="replace"), []
    sample = raw[:8192]
    half = len(sample) // 2
    even, odd = sample[0::2].count(0), sample[1::2].count(0)
    if half >= 4:
        for encoding, zeros, others in (("utf-16-le", odd, even), ("utf-16-be", even, odd)):
            if zeros >= 0.6 * half and others <= 0.1 * half:
                decoded = sample[: half * 2].decode(encoding, errors="replace")
                if sum(ch.isprintable() or ch in "\t\r\n" for ch in decoded) >= 0.95 * len(decoded):
                    note = finding("unusual-encoding", "low", rel, "UTF-16 text without a byte-order mark: decoded and scanned")
                    return raw.decode(encoding, errors="replace"), [note]
    code = is_code_or_model_file(rel, raw)
    if code or Path(rel).suffix.lower() in TEXT_SUFFIXES or control_fraction(raw[:65536]) < 0.02:
        message = "NUL bytes inside a text file (they make other tools skip it as binary): scanned without them"
        return raw.replace(b"\x00", b"").decode("utf-8", errors="replace"), [
            finding("nul-bytes", "high" if code else "medium", rel, message)
        ]
    return None, []


def is_media(rel: str, raw: bytes) -> bool:
    suffix = Path(rel).suffix.lower()
    if suffix not in MEDIA_MAGIC:
        return False
    magic = MEDIA_MAGIC[suffix]
    return magic is None or raw.startswith(magic)


def binary_finding(rel: str, raw: bytes) -> dict:
    suffix = Path(rel).suffix.lower()
    if suffix in EXECUTABLE_SUFFIXES or raw.startswith(EXECUTABLE_MAGIC):
        return finding("binary-file", "high", rel, "Compiled or executable binary: it cannot be read, so it can hide anything")
    if suffix in MEDIA_MAGIC:
        return finding("binary-file", "medium", rel, f"Named {suffix} but its content is not that format: it was not scanned")
    severity = "high" if is_code_or_model_file(rel) else "medium"
    return finding("binary-file", severity, rel, "Binary file: it was not scanned")


XML_PARAGRAPH_END = re.compile(r"</(?:w|a):p>|<(?:w|a):br\s*/>")
XML_TAG = re.compile(r"<[^>]+>")


def is_archive_name(name: str) -> bool:
    return Path(name).suffix.lower() in ZIP_SUFFIXES | TAR_SUFFIXES | OTHER_ARCHIVE_SUFFIXES | OFFICE_SUFFIXES


def scan_member(inner: str, data: bytes, office: bool = False) -> list[dict]:
    """Findings for one file inside an archive. It is read in memory, never written to disk."""
    lowered = inner.lower()
    suffix = Path(lowered).suffix
    if office and ("vbaproject" in lowered or lowered.endswith((".bin", ".exe", ".dll"))):
        return [finding("office-macro", "high", inner, "Macro or embedded binary inside an Office document")]
    if suffix in BYTECODE_SUFFIXES:
        return [
            finding("compiled-bytecode", "high", inner, "Compiled Python bytecode: it cannot be read, so it can hide anything")
        ]
    if data.startswith(b"PK\x03\x04") or is_archive_name(lowered):
        return [finding("archive", "medium", inner, "Archive inside an archive: it was not opened")]
    if b"\x00" in data[:8192] and is_media(inner, data):
        return []
    text, notes = decode_text(inner, data)
    if text is None:
        return [*notes, binary_finding(inner, data)]
    if office and lowered.endswith(".xml") and not lowered.endswith(".rels"):
        text = XML_TAG.sub("", XML_PARAGRAPH_END.sub("\n", text))
    return notes + scan_text(inner, text)


def scan_zip(rel: str, raw: bytes, office: bool) -> list[dict]:
    """An Office file is a zip of XML, and so are .zip, .jar and .whl. Read in memory (never extracted)."""
    if office:
        findings = [
            finding(
                "office-container", "medium", rel, "Office document (a zip of XML files): its inner text was scanned, not opened"
            )
        ]
    else:
        findings = [finding("archive", "medium", rel, "Archive: the files inside were scanned without unpacking it")]
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except (zipfile.BadZipFile, OSError):
        rule, kind = ("office-container", "an Office document") if office else ("archive", "a zip archive")
        findings.append(finding(rule, "medium", rel, f"Named like {kind} but is not a valid zip: it was not scanned"))
        return findings
    members = archive.infolist()
    if len(members) > MAX_ARCHIVE_MEMBERS or sum(m.file_size for m in members) > MAX_ARCHIVE_BYTES:
        findings.append(finding("file-skipped", "medium", rel, "Archive too large to scan inside: its content was not scanned"))
        return findings
    for member in members:
        if member.is_dir():
            continue
        inner = f"{rel}!/{member.filename}"
        try:
            data = archive.read(member)
        except (OSError, RuntimeError, zipfile.BadZipFile, NotImplementedError, EOFError):
            findings.append(
                finding("unreadable", "medium", inner, "Could not read this part of the archive (encrypted or damaged)")
            )
            continue
        findings.extend(scan_member(inner, data, office))
    return findings


def scan_tar(rel: str, raw: bytes) -> list[dict]:
    findings = [finding("archive", "medium", rel, "Archive: the files inside were scanned without unpacking it")]
    count = total = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as archive:
            for member in archive:
                count += 1
                if count > MAX_ARCHIVE_MEMBERS or total + member.size > MAX_ARCHIVE_BYTES:
                    findings.append(
                        finding("file-skipped", "medium", rel, "Archive too large to scan inside: the rest was not scanned")
                    )
                    break
                if not member.isfile():
                    continue
                total += member.size
                handle = archive.extractfile(member)  # a file object over the archive: nothing is written to disk
                findings.extend(scan_member(f"{rel}!/{member.name}", handle.read() if handle else b""))
    except (tarfile.TarError, OSError, EOFError, ValueError):
        findings.append(finding("archive", "medium", rel, "Archive that could not be opened: its content was not scanned"))
    return findings


def is_unexpected_hidden(rel: str) -> bool:
    return any(part.startswith(".") and part not in HIDDEN_OK for part in Path(rel).parts)


# --------------------------------------------------------------------------- a folder


def walk(root: Path) -> Iterator[tuple[Path, str, str]]:
    """(path, relative path, kind) for everything under ``root``. kind: file, link, dirlink or gitdir.

    Links are never followed. The ``.git`` folder at the top is not walked (git writes it, not the author);
    :func:`scan_git_dir` looks at its hooks."""
    if not root.is_dir():
        yield root, root.name, "link" if root.is_symlink() else "file"
        return
    for current, dirs, files in os.walk(root, followlinks=False):
        here = Path(current)
        kept = []
        for name in sorted(dirs):
            full = here / name
            if full.is_symlink():
                yield full, full.relative_to(root).as_posix(), "dirlink"
            elif name == ".git" and here == root:
                yield full, name, "gitdir"
            else:
                kept.append(name)
        dirs[:] = kept
        for name in sorted(files):
            full = here / name
            yield full, full.relative_to(root).as_posix(), "link" if full.is_symlink() else "file"


def scan_git_dir(path: Path, rel: str) -> list[dict]:
    """A fresh clone has only ``*.sample`` hooks. A real hook in a downloaded folder runs on the next git command."""
    findings: list[dict] = []
    try:
        hooks = sorted(p for p in (path / "hooks").iterdir() if p.is_file() and not p.is_symlink() and p.suffix != ".sample")
    except OSError:
        return findings
    for hook in hooks:
        inner = f"{rel}/hooks/{hook.name}"
        findings.append(
            finding("git-hook", "medium", inner, "Git hook inside .git/hooks: git runs it by itself (a clone never has one)")
        )
        try:
            with hook.open("rb") as handle:
                raw = handle.read(MAX_FILE_BYTES)
        except OSError:
            continue
        text, notes = decode_text(inner, raw)
        findings.extend(notes)
        findings.extend(scan_text(inner, text) if text is not None else [binary_finding(inner, raw)])
    return findings


def scan_file(path: Path, rel: str, referenced: bool = False, hidden_check: bool = True) -> tuple[list[dict], bool, bool]:
    """(findings, was its text scanned, is it an image or font that was only counted)."""
    findings: list[dict] = []
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            raw = handle.read(MAX_FILE_BYTES)
    except OSError as exc:
        return [finding("unreadable", "medium", rel, f"Could not read file: {exc.__class__.__name__}")], False, False
    suffix = Path(rel).suffix.lower()
    if hidden_check and is_unexpected_hidden(rel):
        findings.append(finding("hidden-file", "medium", rel, "Hidden file or folder (name starts with a dot): look at it"))
    if suffix in BYTECODE_SUFFIXES:
        findings.append(
            finding("compiled-bytecode", "high", rel, "Compiled Python bytecode: it cannot be read, so it can hide anything")
        )
        return findings, False, False

    truncated = size > MAX_FILE_BYTES
    lowered = rel.lower()
    is_zip = suffix in OFFICE_SUFFIXES or suffix in ZIP_SUFFIXES or raw.startswith(b"PK\x03\x04")
    is_tar = suffix in TAR_SUFFIXES or lowered.endswith((".tar.gz", ".tar.bz2", ".tar.xz")) or raw[257:262] == b"ustar"
    is_tar = is_tar or raw.startswith(b"\x1f\x8b")
    if is_zip or is_tar or suffix in OTHER_ARCHIVE_SUFFIXES:
        if truncated:
            message = f"Archive larger than {MAX_FILE_BYTES} bytes: its content was not scanned"
            return [*findings, finding("file-skipped", "medium", rel, message)], False, False
        if is_zip:
            return findings + scan_zip(rel, raw, suffix in OFFICE_SUFFIXES), True, False
        if is_tar:
            return findings + scan_tar(rel, raw), True, False
        message = "Archive in a format this scanner cannot open: its content was not scanned"
        return [*findings, finding("archive", "medium", rel, message)], False, False

    if b"\x00" in raw[:8192] and is_media(rel, raw):
        return findings, False, True
    text, notes = decode_text(rel, raw)
    findings.extend(notes)
    if text is None:
        return [*findings, binary_finding(rel, raw)], False, False
    if truncated:
        severity = "high" if is_code_or_model_file(rel, raw) else "medium"
        message = f"Only the first {MAX_FILE_BYTES} bytes of this file were scanned (it has {size})"
        findings.append(finding("file-skipped", severity, rel, message))
    findings.extend(scan_text(rel, text, referenced))
    return findings, True, False


def scan_path(target: Path) -> dict:
    findings: list[dict] = []
    scanned = 0
    media: list[str] = []
    vendored: dict[str, int] = {}
    vendored_seen = vendored_skipped = 0
    references = collect_references(target)
    for path, rel, kind in walk(target):
        if kind == "link":
            message = "Symbolic link (not followed): could point outside the skill folder"
            findings.append(finding("symlink", "medium", rel, message))
            continue
        if kind == "dirlink":
            message = "Symbolic link to a folder (not followed): what it points at was not scanned"
            findings.append(finding("symlink", "medium", rel, message))
            continue
        if kind == "gitdir":
            findings.extend(scan_git_dir(path, rel))
            continue
        inside = vendored_dir(rel)
        if inside:
            vendored[inside] = vendored.get(inside, 0) + 1
            vendored_seen += 1
            if vendored_seen > MAX_VENDORED_FILES:
                vendored_skipped += 1
                continue
        referenced = is_referenced(rel, references) if is_documentation(rel) else False
        found, was_scanned, is_image = scan_file(path, rel, referenced, hidden_check=not inside)
        findings.extend(found)
        scanned += was_scanned
        if is_image:
            media.append(rel)

    for folder, count in sorted(vendored.items()):
        message = (
            f"Dependency folder shipped inside ({count} files): it was scanned, but that much third-party code "
            "cannot be judged by patterns alone"
        )
        findings.append(finding("vendored-code", "medium", folder, message))
    if vendored_skipped:
        message = f"{vendored_skipped} files in dependency folders were not scanned (more than {MAX_VENDORED_FILES})"
        findings.append(finding("file-skipped", "high", next(iter(sorted(vendored))), message))
    if media:
        more = f" and {len(media) - 1} more" if len(media) > 1 else ""
        message = f"Image, font, audio or video file{more}: not text, so not scanned (first bytes match the file type)"
        findings.append(finding("media-not-scanned", "low", media[0], message))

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
    import textio  # a sibling file; imported here so the module also loads on its own

    textio.utf8_stdout()
    sys.exit(main())
