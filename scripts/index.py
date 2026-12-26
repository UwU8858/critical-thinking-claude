#!/usr/bin/env python3
"""The candidate index: thousands of skills, plugins and related repositories, searched offline before GitHub.

``data/index.jsonl.gz`` is built by ``build_index.py`` from public sources (GitHub topics such as ``claude-skills`` and
``claude-code-plugin``, curated lists with an open license, and the plugin marketplaces of indexed repositories) and
refreshed monthly. It holds metadata only: name, description, topics, stars (rounded), last push and creation month,
license. Gzipped JSON lines: the first line is a header (``generated_at``, ``sources``, ``count``); every other line is one entry.

``candidates()`` returns the entries that best match the search phrases (BM25 over name, description and topics);
``search_github.py`` ranks them together with the live GitHub answers and the curated catalog.

Python 3.10+, standard library only.
"""

from __future__ import annotations

import gzip
import json
import math
import os
import re
import sys
import zlib
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import classify  # noqa: E402  (sibling module)

INDEX_FILE = Path(__file__).resolve().parent.parent / "data" / "index.jsonl.gz"
BM25_K1, BM25_B = 1.2, 0.75
NAME_BOOST = 2  # a word in the name counts as if it appeared twice
_WORD = re.compile(r"[a-z0-9+#]+")
FILLER = frozenset(
    "a an and are as at be by for from how in into is it of on or that the this to use using with your via".split()
)


def words(text: str) -> list[str]:
    """Lower-case ASCII words; ``camelCase`` and ``kebab-case`` are split."""
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text or "")
    return _WORD.findall(classify.normalize(text))


def stem(word: str) -> str:
    """A light English stemmer, enough to match ``tables``/``table``, ``extraction``/``extract``,
    ``scraping``/``scraper``/``scrape`` and ``automation``/``automate``."""
    if len(word) <= 3 or not word.isalpha():
        return word
    if word.endswith("ies") and len(word) > 4:
        word = word[:-3] + "y"
    elif word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    for suffix, replacement in (("ation", "at"), ("ing", ""), ("ion", ""), ("ed", ""), ("er", "")):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)] + replacement
            break
    if word.endswith("e") and len(word) > 4:
        word = word[:-1]
    return word


def _terms(text: str) -> list[str]:
    return [stem(w) for w in words(text) if w not in FILLER]


def index_path() -> Path:
    override = os.environ.get("CT_INDEX_FILE")
    return Path(override) if override else INDEX_FILE


@lru_cache(maxsize=4)
def _load(path: str) -> dict:
    empty: dict = {"generated_at": None, "sources": {}, "entries": []}
    try:
        raw = Path(path).read_bytes()
        lines = (gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode("utf-8").splitlines()
    except (OSError, EOFError, UnicodeDecodeError, zlib.error):
        return empty
    try:
        header = json.loads(lines[0]) if lines else {}
        entries = [json.loads(line) for line in lines[1:] if line.strip()]
    except ValueError:
        return empty
    if not isinstance(header, dict):
        return empty
    entries = [e for e in entries if isinstance(e, dict) and isinstance(e.get("id"), str)]
    return {**header, "entries": entries}


def load(path: str | Path | None = None) -> dict:
    """The index (``{"generated_at", "sources", "entries"}``); an empty one if the file is missing or broken."""
    return _load(str(path or index_path()))


def version() -> str | None:
    return load().get("generated_at")


def entry_name(entry: dict) -> str:
    """``owner/repo`` -> ``repo``; a marketplace plugin ``owner/repo:plugin`` -> ``plugin``."""
    ident = entry.get("id") or ""
    return ident.split(":", 1)[1] if ":" in ident else ident.split("/")[-1]


def _date(value: object) -> str | None:
    return f"{value}-01T00:00:00Z" if isinstance(value, str) and len(value) == 7 else None


def as_repo(entry: dict) -> dict:
    """An entry in the shape of a GitHub search item, for the ranking and the trust policy."""
    ident = entry["id"]
    repo = ident.split(":", 1)[0]
    url = f"https://github.com/{repo}"
    return {
        "full_name": ident,
        "name": entry_name(entry),
        "html_url": url,
        "description": entry.get("description"),
        "stargazers_count": entry.get("stars") or 0,
        "forks_count": 0,
        "open_issues_count": 0,
        "license": {"spdx_id": entry["license"]} if entry.get("license") else None,
        "topics": list(entry.get("topics") or []),
        "owner": {"login": repo.split("/")[0], "type": entry.get("owner_type")},
        "created_at": _date(entry.get("created")),
        "pushed_at": _date(entry.get("pushed")),
        "archived": False,
        "fork": bool(entry.get("fork")),
        "index_kind": entry.get("kind"),
        "marketplace": entry.get("marketplace"),
        "external": bool(entry.get("external")),  # a marketplace plugin whose code is in another repository
    }


@lru_cache(maxsize=4)
def _inverted(path: str) -> tuple[dict[str, list[tuple[int, int]]], list[int], float]:
    """term -> [(entry number, count)], the length of each entry, and the mean length."""
    postings: dict[str, list[tuple[int, int]]] = {}
    lengths = []
    for number, entry in enumerate(_load(path)["entries"]):
        terms = _terms(entry_name(entry)) * NAME_BOOST
        terms += _terms(entry.get("description") or "") + _terms(" ".join(entry.get("topics") or []))
        counts: dict[str, int] = {}
        for term in terms:
            counts[term] = counts.get(term, 0) + 1
        for term, count in counts.items():
            postings.setdefault(term, []).append((number, count))
        lengths.append(len(terms))
    mean = sum(lengths) / len(lengths) if lengths else 1.0
    return postings, lengths, mean


PUBLIC_WORD_MIN_ENTRIES = 5  # a word used by this many index entries is a public term, not something private


def public_words(words: list[str], path: str | Path | None = None) -> list[str]:
    """The words that at least ``PUBLIC_WORD_MIN_ENTRIES`` entries of the index use (compared by stem), in order.

    The search uses it to decide which words of a request may be sent to GitHub: a client's name or an invented
    word is in no public description, so it stays on this machine."""
    postings = _inverted(str(path or index_path()))[0]
    return [w for w in words if len(postings.get(stem(w.lower()), ())) >= PUBLIC_WORD_MIN_ENTRIES]


def candidates(phrases: list[str], limit: int = 50, path: str | Path | None = None) -> list[tuple[dict, float]]:
    """The ``limit`` entries that best match the phrases, with their BM25 score, best first.

    Each distinct word of the phrases counts once, compared by its stem (``stem``)."""
    where = str(path or index_path())
    entries = _load(where)["entries"]
    if not entries:
        return []
    postings, lengths, mean = _inverted(where)
    total = len(entries)
    query = set(_terms(" ".join(phrases)))
    scores: dict[int, float] = {}
    for term in sorted(query):
        hits = postings.get(term, [])
        if not hits:
            continue
        idf = math.log(1 + (total - len(hits) + 0.5) / (len(hits) + 0.5))
        for number, count in hits:
            norm = count * (BM25_K1 + 1) / (count + BM25_K1 * (1 - BM25_B + BM25_B * lengths[number] / mean))
            scores[number] = scores.get(number, 0.0) + idf * norm
    best = sorted(scores.items(), key=lambda item: (-item[1], entries[item[0]]["id"]))[:limit]
    return [(entries[number], round(score, 3)) for number, score in best]
