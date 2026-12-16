#!/usr/bin/env python3
"""Search GitHub for Claude Code skills, plugins and related repositories.

Uses the public repository search API (``GET /search/repositories``). If ``GITHUB_TOKEN`` is set
it is sent as a bearer token (higher rate limits); without it the script works within the
unauthenticated limits. Results are ranked by a transparent score (see ``score_repo``) that
mixes stars, recent activity, approximate growth and how well the name, description and topics match the request. Output is JSON on stdout.

Since 0.4.0: ``--task "<the user's request>"`` detects the task category (``classify.py``, Spanish or English) and
searches with that category's English terms, because repositories are in English even when the request is not;
every result carries a ``trust`` level (``reputation.py``: official, established, emerging, unknown, stale) and,
by default, results below the configured minimum are hidden; answers are cached for 24 hours in
``<journal>/cache/`` so repeating a search spends no API calls.

Python 3.10+, standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import classify  # noqa: E402  (sibling modules)
import journal  # noqa: E402
import reputation  # noqa: E402

API_URL = "https://api.github.com/search/repositories"
DEFAULT_TOPICS = ("claude-skills", "claude-code-plugin")  # few queries: the unauthenticated limit is 10 a minute
SCHEMA_VERSION = 1

# Score weights (they sum to 1) and tuning constants. Documented in the README.
W_STARS, W_RECENCY, W_GROWTH = 0.40, 0.30, 0.30
STARS_FOR_FULL_SCORE = 10_000  # log-scaled: 10k stars saturate the stars component
RECENCY_HALF_LIFE_DAYS = 90  # activity signal halves every 90 days without a push
GROWTH_FULL_AT_STARS_PER_30_DAYS = 300  # 300 stars per 30 days saturates the growth component
CACHE_TTL_SECONDS = reputation.CACHE_TTL_SECONDS  # 24 h
MAX_TERM_QUERIES = 1  # extra free-text queries built from a category's search terms
NEWNESS_WINDOW_DAYS = 365  # repositories younger than this get a growth bonus (up to +50%)
FORK_FACTOR, ARCHIVED_FACTOR = 0.6, 0.2
RELEVANCE_FLOOR = 0.1  # a repository that matches none of the words keeps 10 % of its popularity score
RELEVANCE_WORDS_NEEDED = 5  # matching this many distinct words (or all of them, if fewer) counts as fully relevant
STOP_WORDS = frozenset("a an and are as at be by claude code for from how in into is it of on or skill skills "
                       "plugin plugins that the this to use using with your".split())

Fetcher = Callable[[str, dict, float], tuple[dict, dict]]


def parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def keywords(*texts: str) -> list[str]:
    """Distinct lower-case words (3+ letters, no filler) of the query and the category terms."""
    found: list[str] = []
    for text in texts:
        for word in re.findall(r"[a-z0-9+#.]{3,}", (text or "").lower()):
            if word not in STOP_WORDS and word not in found:
                found.append(word)
    return found


TASK_STOP_WORDS = frozenset(
    "para como con una uno unos unas que del los las por mis tus sus este esta estos estas quiero necesito haz hacer "
    "hazme crea crear dame dime puedes the and for with that this from into have make want need create build "
    "please help can you how what are".split())


def task_words(task: str | None, limit: int = 8) -> list[str]:
    """Words and two-word phrases of the user's own request, as written (accents removed). They are matched
    against English repositories, so a request in English or full of technical terms (``expo``, ``pdf``, ``rag``)
    helps directly; a Spanish noun simply finds nothing and costs nothing."""
    plain = [w for w in classify.tokens(task or "") if len(w) >= 3 and w not in TASK_STOP_WORDS and not w.isdigit()]
    words = list(dict.fromkeys(w for w in plain if len(w) >= 4 or w in ("pdf", "rag", "llm", "mcp", "ios", "api", "sql", "css")))
    pairs = [f"{a} {b}" for a, b in zip(plain, plain[1:]) if a != b]
    return (words + pairs)[:limit * 2]


def relevance(repo: dict, words: list[str], core: list[str] | None = None) -> float:
    """0..1: how well the name, description and topics match. ``core`` (the words of the explicit English query)
    weighs 70 %: the share of them found. ``words`` (core + category terms + the request's own words) weighs 30 %:
    matching 5 of them counts as complete. A 5-letter stem also counts, so ``extraction`` finds ``extract``.
    1.0 with no words."""
    if not words:
        return 1.0
    if core:
        rest = [w for w in words if w not in core]
        main = _share(repo, core, len(core))
        return round(0.7 * main + 0.3 * (_share(repo, rest, min(len(rest), RELEVANCE_WORDS_NEEDED)) if rest else main), 6)
    return _share(repo, words, min(len(words), RELEVANCE_WORDS_NEEDED))


def _share(repo: dict, words: list[str], needed: int) -> float:
    if not words or needed <= 0:
        return 0.0
    haystack = " ".join([str(repo.get("name") or ""), str(repo.get("description") or ""),
                         " ".join(repo.get("topics") or [])]).lower()
    tokens = re.findall(r"[a-z0-9+#.]+", haystack)
    flat = " ".join(tokens)
    hits = 0
    for word in words:
        if " " in word:  # a two-word phrase must appear as written
            hits += word in flat
            continue
        stem = word[:5] if len(word) > 5 else word
        if any(t == word or t.startswith(stem) or (len(t) >= 4 and word.startswith(t[:5])) for t in tokens):
            hits += 1
    return min(1.0, hits / needed)


def score_repo(repo: dict, now: datetime | None = None, words: list[str] | None = None,
               core: list[str] | None = None) -> dict:
    """Return the score (0-100) of one repository payload plus its components.

    stars_score   = log10(1 + stars) / log10(1 + 10000), capped at 1
    recency_score = 0.5 ** (days_since_last_push / 90)
    growth_score  = min(1, log10(1 + 30 * stars_per_day) / log10(1 + 300) * newness_boost)
        stars_per_day = stars / age_in_days (age floored at 1 day)
        newness_boost = 1 + 0.5 * max(0, 1 - age_in_days / 365)   # young repos with many stars weigh more
    score = 100 * (0.40 * stars + 0.30 * recency + 0.30 * growth), times 0.6 for forks and 0.2 if archived
    With ``words`` the score is also multiplied by 0.1 + 0.9 * relevance (see ``relevance``): popularity alone
    must not put an unrelated repository in the top five.
    """
    now = now or datetime.now(timezone.utc)
    stars = max(0, int(repo.get("stargazers_count") or 0))
    created = parse_date(repo.get("created_at")) or now
    pushed = parse_date(repo.get("pushed_at")) or created

    age_days = max(1.0, (now - created).total_seconds() / 86400)
    idle_days = max(0.0, (now - pushed).total_seconds() / 86400)
    stars_per_day = stars / age_days

    stars_score = min(1.0, math.log10(1 + stars) / math.log10(1 + STARS_FOR_FULL_SCORE))
    recency_score = 0.5 ** (idle_days / RECENCY_HALF_LIFE_DAYS)
    newness_boost = 1 + 0.5 * max(0.0, 1 - age_days / NEWNESS_WINDOW_DAYS)
    growth_raw = math.log10(1 + 30 * stars_per_day) / math.log10(1 + GROWTH_FULL_AT_STARS_PER_30_DAYS)
    growth_score = min(1.0, growth_raw * newness_boost)

    score = 100 * (W_STARS * stars_score + W_RECENCY * recency_score + W_GROWTH * growth_score)
    relevance_score = relevance(repo, words, core) if words is not None else None
    if relevance_score is not None:
        score *= RELEVANCE_FLOOR + (1 - RELEVANCE_FLOOR) * relevance_score
    if repo.get("fork"):
        score *= FORK_FACTOR
    if repo.get("archived") or repo.get("disabled"):
        score *= ARCHIVED_FACTOR

    return {
        "score": round(score, 2),
        "components": {
            "stars": round(stars_score, 3),
            "recency": round(recency_score, 3),
            "growth": round(growth_score, 3),
        },
        "relevance": None if relevance_score is None else round(relevance_score, 3),
        "age_days": int(age_days),
        "days_since_push": int(idle_days),
        "stars_per_day": round(stars_per_day, 3),
    }


def summarize_repo(repo: dict, now: datetime | None = None, words: list[str] | None = None,
                   core: list[str] | None = None) -> dict:
    owner = repo.get("owner") or {}
    license_info = repo.get("license") or {}
    result = {
        "full_name": repo.get("full_name"),
        "url": repo.get("html_url"),
        "description": repo.get("description"),
        "stars": repo.get("stargazers_count", 0),
        "forks": repo.get("forks_count", 0),
        "open_issues": repo.get("open_issues_count", 0),
        "license": license_info.get("spdx_id") or license_info.get("name"),
        "topics": repo.get("topics") or [],
        "owner": owner.get("login"),
        "owner_type": owner.get("type"),
        "created_at": repo.get("created_at"),
        "pushed_at": repo.get("pushed_at"),
        "archived": bool(repo.get("archived")),
        "fork": bool(repo.get("fork")),
    }
    result.update(score_repo(repo, now, words, core))
    full_name = repo.get("full_name")
    result["trust"], result["trust_reason"] = reputation.trust_level(
        result["stars"], result["pushed_at"], result["archived"], result["license"],
        official=reputation.is_official(full_name), now=now)
    return result


def build_queries(query: str, topics: list[str], include_text_query: bool = True,
                  terms: list[str] | None = None) -> list[str]:
    """One query per topic plus a free-text one. ``terms`` (English category terms) add up to two more free-text
    queries and replace ``query`` when it is empty."""
    terms = [" ".join(t.split())[:80] for t in (terms or []) if t and t.strip()]
    query = " ".join((query or (terms[0] if terms else "")).split())[:200]
    queries = [f"{query} topic:{topic} archived:false" for topic in topics]
    if include_text_query:
        queries.append(f"{query} claude skill in:name,description,topics archived:false")
    for term in [t for t in terms if t != query][:MAX_TERM_QUERIES]:
        queries.append(f"{term} claude skill in:name,description,topics archived:false")
    return queries


def cache_key(queries: list[str], per_page: int, task: str | None = None) -> str:
    payload = [queries, per_page] + ([task_words(task)] if task else [])  # the order depends on the request's words
    return hashlib.sha256(json.dumps(payload).encode("utf-8")).hexdigest()[:24]


def http_get_json(url: str, headers: dict, timeout: float) -> tuple[dict, dict]:
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed https API URL
        return json.loads(response.read().decode("utf-8")), dict(response.headers.items())


def gh_get_json(url: str, headers: dict, timeout: float) -> tuple[dict, dict]:
    """The same search through ``gh api`` (the user's own GitHub session: 30 searches a minute instead of 10).
    Raises OSError when gh is missing, logged out or limited, so the caller can fall back to the public API."""
    gh = shutil.which("gh")
    if not gh:
        raise FileNotFoundError("gh is not installed")
    params = urllib.parse.parse_qsl(urllib.parse.urlparse(url).query)
    command = [gh, "api", "-X", "GET", "search/repositories"]
    for key, value in params:
        command += ["-f", f"{key}={value}"]
    env = {**os.environ, "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"}
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout, env=env, check=False)
    except subprocess.TimeoutExpired as exc:
        raise OSError("gh timed out") from exc
    if done.returncode != 0:
        raise OSError("gh could not answer")
    try:
        return json.loads(done.stdout), {}
    except ValueError as exc:
        raise OSError("gh printed invalid JSON") from exc


def default_fetch(url: str, headers: dict, timeout: float) -> tuple[dict, dict]:
    """``gh api`` when the GitHub CLI has a session (and no token was given), otherwise the public API."""
    if "Authorization" not in headers and not os.environ.get("CT_NO_GH"):
        try:
            return gh_get_json(url, headers, timeout)
        except OSError:
            pass
    return http_get_json(url, headers, timeout)


def search(
    query: str,
    topics: list[str] | None = None,
    limit: int = 10,
    per_page: int = 20,
    min_stars: int = 0,
    include_text_query: bool = True,
    token: str | None = None,
    timeout: float = 15.0,
    fetch: Fetcher | None = None,
    now: datetime | None = None,
    terms: list[str] | None = None,
    categories: list[str] | None = None,
    task: str | None = None,
    min_trust: str | None = None,
    min_relevance: float = 0.0,
    use_cache: bool = False,
    refresh: bool = False,
) -> dict:
    """Run the searches and return the ranked, de-duplicated result payload.

    ``terms``/``categories`` come from ``classify`` (English search terms and the detected task categories).
    ``min_trust`` hides results below that trust level (None keeps everything; each result carries ``trust``).
    ``use_cache`` stores/reads the answer for 24 hours in ``<journal>/cache/`` (off by default for library use,
    on in the command line); ``refresh`` ignores a cached answer but still stores the new one."""
    fetch = fetch or default_fetch  # resolved at call time so tests can patch it
    topics = list(DEFAULT_TOPICS) if topics is None else topics
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "critical-thinking-claude",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    queries = build_queries(query, topics, include_text_query, terms)
    now = now or datetime.now(timezone.utc)
    use_cache = use_cache and journal.journaling_enabled()
    cache_file = reputation.cache_dir() / f"search-{cache_key(queries, per_page, task)}.json"
    cached_results = None if (refresh or not use_cache) else reputation.read_cache(cache_file, now, CACHE_TTL_SECONDS)
    seen: dict[str, dict] = {}
    errors: list[dict] = []
    remaining = None
    for q in ([] if cached_results is not None else queries):
        params = {"q": q, "sort": "stars", "order": "desc", "per_page": max(1, min(per_page, 100))}
        url = f"{API_URL}?{urllib.parse.urlencode(params)}"
        try:
            data, response_headers = fetch(url, headers, timeout)
        except urllib.error.HTTPError as exc:
            errors.append({"query": q, "error": f"HTTP {exc.code}", "reason": str(exc.reason)})
            if exc.code in (403, 429):  # rate limited: more requests will not help
                break
            continue
        except (urllib.error.URLError, OSError, ValueError) as exc:
            errors.append({"query": q, "error": type(exc).__name__, "reason": str(exc)})
            continue
        lowered = {k.lower(): v for k, v in (response_headers or {}).items()}
        remaining = lowered.get("x-ratelimit-remaining", remaining)
        for repo in data.get("items", []):
            name = repo.get("full_name")
            if name and name not in seen:
                seen[name] = repo

    if cached_results is not None:
        everything = [r for r in cached_results.get("results", []) if isinstance(r, dict)]
        remaining = cached_results.get("rate_limit_remaining")
    else:
        words = keywords(query, *(terms or [])) + task_words(task)
        core = keywords(query)
        everything = [summarize_repo(r, now, words, core) for r in seen.values()]
        everything.sort(key=lambda r: (-r["score"], -r["stars"], r["full_name"] or ""))
        if use_cache and not errors:  # a partial answer is never cached
            reputation.write_cache(cache_file, {"results": everything, "rate_limit_remaining": remaining}, now)
    results = [r for r in everything if (r.get("stars") or 0) >= min_stars]
    hidden = 0
    if min_trust:
        kept = [r for r in results if reputation.meets_minimum(r.get("trust"), min_trust)]
        hidden = len(results) - len(kept)
        results = kept
    hidden_irrelevant = 0
    if min_relevance > 0:  # results with no relevance score (cached by an older version) are kept
        kept = [r for r in results if r.get("relevance") is None or r["relevance"] >= min_relevance]
        hidden_irrelevant = len(results) - len(kept)
        results = kept
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "github-search",
        "query": query,
        "queries": queries,
        "authenticated": bool(token),
        "rate_limit_remaining": remaining,
        "categories": categories or [],
        "terms": terms or [],
        "cached": cached_results is not None,
        "min_trust": min_trust,
        "hidden_by_trust": hidden,
        "min_relevance": min_relevance,
        "hidden_by_relevance": hidden_irrelevant,
        "count": min(len(results), limit),
        "results": results[:limit],
        "errors": errors,
        "note": "Ranking is a popularity, activity and relevance heuristic, not a safety verdict. Scan candidates before use.",
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="search_github.py",
        description="Search GitHub for Claude Code skills and plugins and rank them by a transparent "
                    "score (stars, recent activity, approximate growth). Prints JSON.",
        epilog="Set GITHUB_TOKEN for higher rate limits. Works without it, within unauthenticated limits.",
    )
    parser.add_argument("query", nargs="?", default="",
                        help="what the skill/plugin should do, in English, e.g. 'pdf extraction' "
                             "(optional when --task or --category is given)")
    parser.add_argument("--task", help="the user's request in any language: its category and English search "
                                       "terms are detected automatically")
    parser.add_argument("--category", action="append", dest="categories", choices=sorted(classify.SUGGESTIONS),
                        help="task category (repeatable); its English terms are added to the search")
    parser.add_argument("--min-trust", choices=reputation.TRUST_LEVELS, default=None,
                        help="hide results below this trust level (default: the configured minimum, 'emerging'; "
                             "use 'stale' to see everything)")
    parser.add_argument("--min-relevance", type=float, default=0.3,
                        help="hide results whose name, description and topics match the request less than this "
                             "(0 to 1, default 0.3; 0 shows everything)")
    parser.add_argument("--no-cache", action="store_true", help="do not read or write the 24 h cache")
    parser.add_argument("--refresh", action="store_true", help="ignore the cached answer and ask GitHub again")
    parser.add_argument("--topic", action="append", dest="topics",
                        help=f"GitHub topic to search (repeatable). Default: {', '.join(DEFAULT_TOPICS)}")
    parser.add_argument("--no-text-query", action="store_true", help="skip the extra free-text query")
    parser.add_argument("--limit", type=int, default=10, help="results to return (default 10)")
    parser.add_argument("--per-page", type=int, default=20, help="results fetched per query (max 100)")
    parser.add_argument("--min-stars", type=int, default=0, help="drop repositories below this star count")
    parser.add_argument("--timeout", type=float, default=15.0, help="seconds per request (default 15)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    categories = list(args.categories or [])
    if args.task:
        categories += [c for c in classify.categorize(args.task) if c != "other" and c not in categories]
    terms = classify.search_terms(categories)
    if not args.query.strip() and not terms:
        build_parser().error("give a query, or --task/--category that maps to a known category")
    payload = search(
        args.query,
        topics=args.topics,
        limit=max(1, args.limit),
        per_page=args.per_page,
        min_stars=args.min_stars,
        include_text_query=not args.no_text_query,
        token=os.environ.get("GITHUB_TOKEN") or None,
        timeout=args.timeout,
        terms=terms,
        categories=categories,
        task=args.task,
        min_trust=args.min_trust or reputation.min_trust_setting(),
        min_relevance=args.min_relevance,
        use_cache=not args.no_cache,
        refresh=args.refresh,
    )
    json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    # Fail only when every query failed and nothing came back.
    return 1 if payload["errors"] and not payload["results"] else 0


if __name__ == "__main__":
    sys.exit(main())
