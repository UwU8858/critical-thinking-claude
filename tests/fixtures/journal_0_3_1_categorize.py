"""Frozen copy of the 0.3.1 task classifier (categories, tokenize, categorize), kept only so
``scripts/eval_categorize.py --journal`` can measure "before" numbers. Not used by the plugin."""

import re

CATEGORIES: dict[str, tuple[set[str], str]] = {
    "testing": (
        {"test", "tests", "testing", "pytest", "unittest", "jest", "vitest", "coverage", "prueba", "pruebas"},
        "a testing skill that knows your test runner, fixtures and conventions",
    ),
    "debugging": (
        {
            "bug",
            "bugs",
            "error",
            "errors",
            "fix",
            "crash",
            "traceback",
            "failing",
            "fails",
            "exception",
            "broken",
            "arregla",
            "falla",
            "debug",
        },
        "a debugging skill with your usual triage steps (reproduce, isolate, add a regression test)",
    ),
    "frontend": (
        {
            "react",
            "css",
            "html",
            "component",
            "components",
            "ui",
            "layout",
            "tailwind",
            "frontend",
            "landing",
            "page",
            "pagina",
            "interfaz",
            "vue",
            "svelte",
        },
        "a front-end skill that encodes your design and component conventions",
    ),
    "backend-api": (
        {
            "api",
            "endpoint",
            "endpoints",
            "server",
            "backend",
            "database",
            "sql",
            "postgres",
            "auth",
            "rest",
            "graphql",
            "orm",
            "migration",
            "migrations",
        },
        "a backend skill covering your API, database and migration conventions",
    ),
    "data": (
        {"csv", "pandas", "dataframe", "dataset", "notebook", "chart", "plot", "excel", "analysis", "etl", "datos"},
        "a data-analysis skill with your preferred libraries and plotting style",
    ),
    "devops": (
        {
            "docker",
            "deploy",
            "deployment",
            "ci",
            "workflow",
            "workflows",
            "kubernetes",
            "terraform",
            "pipeline",
            "actions",
            "release",
        },
        "a deployment/CI skill with your release checklist",
    ),
    "docs": (
        {"readme", "docs", "documentation", "docstring", "changelog", "comment", "comments", "document"},
        "a documentation skill that matches your tone and structure",
    ),
    "refactor": (
        {"refactor", "cleanup", "rename", "simplify", "restructure", "reorganize", "lint"},
        "a refactoring skill with your code-style rules",
    ),
    "security": (
        {"security", "vulnerability", "vulnerabilities", "secret", "secrets", "xss", "injection", "cve", "audit"},
        "a security-review skill with your threat-model checklist",
    ),
    "git": (
        {"commit", "commits", "branch", "merge", "pr", "rebase", "git", "pull"},
        "a git/PR skill that writes commits and descriptions the way you like",
    ),
    "research": (
        {"research", "compare", "investigate", "library", "libraries", "alternatives", "investiga"},
        "a research skill that returns comparisons in your preferred format",
    ),
}

_WORD = re.compile(r"[a-záéíóúñü][a-záéíóúñü0-9_+#-]{1,}")


def tokenize(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def categorize(text: str) -> list[str]:
    words = set(tokenize(text))
    found = [name for name, (keywords, _) in CATEGORIES.items() if words & keywords]
    return found or ["other"]
