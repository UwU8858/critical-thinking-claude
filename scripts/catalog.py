#!/usr/bin/env python3
"""The curated catalog: skills and plugins from Anthropic's own sources, searched before GitHub, offline.

``data/catalog.json`` lists every plugin of the official marketplace (``anthropics/claude-plugins-official``) and every
skill of ``anthropics/skills``, with its description, publisher and install command. It is rebuilt from those two
sources with ``python3 scripts/build_catalog.py`` (needs the network) and shipped with the plugin, so a search finds
them without spending GitHub API calls. ``search_github.py`` ranks the entries together with the GitHub results by the
same relevance, and marks them ``source: "catalog"`` and ``trust: "official"``.

Python 3.10+, standard library only.
"""

from __future__ import annotations

import json
import re
import sys
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import classify  # noqa: E402  (sibling module)

CATALOG_FILE = Path(__file__).resolve().parent.parent / "data" / "catalog.json"
_WORD = re.compile(r"[a-z0-9+#]+")


@lru_cache(maxsize=4)
def load(path: str | None = None) -> dict:
    """The catalog file (``{"generated_at", "sources", "entries"}``); an empty catalog if it is missing or broken."""
    try:
        data = json.loads(Path(path or CATALOG_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"generated_at": None, "sources": [], "entries": []}
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        return {"generated_at": None, "sources": [], "entries": []}
    return data


def version() -> str | None:
    return load().get("generated_at")


def as_repo(entry: dict) -> dict:
    """An entry in the shape of a GitHub payload, for the relevance code."""
    return {
        "name": entry.get("name"),
        "full_name": entry.get("id"),
        "description": entry.get("description"),
        "topics": list(entry.get("keywords") or []) + ["claude-code", "plugin"],
    }


def candidates(phrases: list[str], entries: list[dict] | None = None) -> list[dict]:
    """Entries that share at least one word (or a 5-letter stem) with the phrases; the ranking decides the rest."""
    wanted = {w for p in phrases for w in _WORD.findall(classify.normalize(p)) if len(w) >= 3}
    stems = {w[:5] for w in wanted if len(w) > 5}
    found = []
    for entry in load()["entries"] if entries is None else entries:
        text = classify.normalize(
            " ".join([entry.get("name") or "", entry.get("description") or "", " ".join(entry.get("keywords") or [])])
        )
        words = set(_WORD.findall(text))
        if words & wanted or any(w[:5] in stems for w in words if len(w) > 5):
            found.append(entry)
    return found
