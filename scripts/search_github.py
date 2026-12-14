#!/usr/bin/env python3
"""Search GitHub for Claude Code skills, plugins and related repositories.

Uses the public repository search API (``GET /search/repositories``). If ``GITHUB_TOKEN`` is set
it is sent as a bearer token (higher rate limits); without it the script works within the
unauthenticated limits. Results are ranked by a transparent score (see ``score_repo``) that
mixes stars, recent activity and approximate growth. Output is JSON on stdout.

Python 3.10+, standard library only.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Callable

API_URL = "https://api.github.com/search/repositories"
DEFAULT_TOPICS = ("claude-skills", "claude-code-plugin", "agent-skills", "claude-code")
SCHEMA_VERSION = 1

# Score weights (they sum to 1) and tuning constants. Documented in the README.
W_STARS, W_RECENCY, W_GROWTH = 0.40, 0.30, 0.30
STARS_FOR_FULL_SCORE = 10_000  # log-scaled: 10k stars saturate the stars component
RECENCY_HALF_LIFE_DAYS = 90  # activity signal halves every 90 days without a push
GROWTH_FULL_AT_STARS_PER_30_DAYS = 300  # 300 stars per 30 days saturates the growth component
NEWNESS_WINDOW_DAYS = 365  # repositories younger than this get a growth bonus (up to +50%)
FORK_FACTOR, ARCHIVED_FACTOR = 0.6, 0.2

Fetcher = Callable[[str, dict, float], tuple[dict, dict]]


def parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def score_repo(repo: dict, now: datetime | None = None) -> dict:
    """Return the score (0-100) of one repository payload plus its components.

    stars_score   = log10(1 + stars) / log10(1 + 10000), capped at 1
    recency_score = 0.5 ** (days_since_last_push / 90)
    growth_score  = min(1, log10(1 + 30 * stars_per_day) / log10(1 + 300) * newness_boost)
        stars_per_day = stars / age_in_days (age floored at 1 day)
        newness_boost = 1 + 0.5 * max(0, 1 - age_in_days / 365)   # young repos with many stars weigh more
    score = 100 * (0.40 * stars + 0.30 * recency + 0.30 * growth), times 0.6 for forks and 0.2 if archived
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
        "age_days": int(age_days),
        "days_since_push": int(idle_days),
        "stars_per_day": round(stars_per_day, 3),
    }


def summarize_repo(repo: dict, now: datetime | None = None) -> dict:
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
    result.update(score_repo(repo, now))
    return result


def build_queries(query: str, topics: list[str], include_text_query: bool = True) -> list[str]:
    query = " ".join(query.split())[:200]
    queries = [f"{query} topic:{topic} archived:false" for topic in topics]
    if include_text_query:
        queries.append(f"{query} claude skill in:name,description,topics archived:false")
    return queries


def http_get_json(url: str, headers: dict, timeout: float) -> tuple[dict, dict]:
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed https API URL
        return json.loads(response.read().decode("utf-8")), dict(response.headers.items())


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
) -> dict:
    """Run the searches and return the ranked, de-duplicated result payload."""
    fetch = fetch or http_get_json  # resolved at call time so tests can patch it
    topics = list(DEFAULT_TOPICS) if topics is None else topics
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "critical-thinking-claude",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    queries = build_queries(query, topics, include_text_query)
    seen: dict[str, dict] = {}
    errors: list[dict] = []
    remaining = None
    for q in queries:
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

    results = [summarize_repo(r, now) for r in seen.values() if (r.get("stargazers_count") or 0) >= min_stars]
    results.sort(key=lambda r: (-r["score"], -r["stars"], r["full_name"] or ""))
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "github-search",
        "query": query,
        "queries": queries,
        "authenticated": bool(token),
        "rate_limit_remaining": remaining,
        "count": min(len(results), limit),
        "results": results[:limit],
        "errors": errors,
        "note": "Ranking is a popularity/activity heuristic, not a safety verdict. Scan candidates before use.",
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="search_github.py",
        description="Search GitHub for Claude Code skills and plugins and rank them by a transparent "
                    "score (stars, recent activity, approximate growth). Prints JSON.",
        epilog="Set GITHUB_TOKEN for higher rate limits. Works without it, within unauthenticated limits.",
    )
    parser.add_argument("query", help="what the skill/plugin should do, e.g. 'pdf extraction'")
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
    payload = search(
        args.query,
        topics=args.topics,
        limit=max(1, args.limit),
        per_page=args.per_page,
        min_stars=args.min_stars,
        include_text_query=not args.no_text_query,
        token=os.environ.get("GITHUB_TOKEN") or None,
        timeout=args.timeout,
    )
    json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    # Fail only when every query failed and nothing came back.
    return 1 if payload["errors"] and not payload["results"] else 0


if __name__ == "__main__":
    sys.exit(main())
