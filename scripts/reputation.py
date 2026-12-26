#!/usr/bin/env python3
"""Reputation of a GitHub repository: how much should you trust something before it is offered to you?

``lookup("owner/name")`` (or a ``https://github.com/owner/name`` URL) returns stars, forks, last push, archived flag,
license, owner type (Organization or User), creation date and open issues, plus a ``trust`` level:

=============== ===============================================================================================
``official``    comes from the official Anthropic marketplace (``claude-plugins-official``) or from ``anthropics/*``
``established`` ``ESTABLISHED_MIN_STARS`` (100) stars or more, pushed in the last ``ACTIVE_DAYS`` (12 months), not
                archived and with a license
``emerging``    ``EMERGING_MIN_STARS`` (20) stars or more and pushed in the last ``ACTIVE_DAYS`` (also: 100+ stars
                without a license, which keeps it out of ``established``)
``unknown``     fewer than 20 stars, no data (no internet, rate limit, broken answer) or idle 12 to 18 months
``stale``       archived, or no push for more than ``STALE_DAYS`` (18 months)
=============== ===============================================================================================

Order, best first: official > established > emerging > unknown > stale. Offers (``offer.py``) hide ``unknown`` and
``stale`` candidates unless they are already installed on the machine; the minimum can be changed with ``--min-trust``,
the ``CT_MIN_TRUST`` variable or ``"min_trust"`` in ``config.json`` inside the journal folder.

Data comes from ``gh api repos/<owner>/<name>`` when the GitHub CLI is installed and logged in, otherwise from the
public API with ``urllib`` and no token. Every request has a 5 second limit. Successful answers are cached for 24
hours in ``<journal>/cache/`` so a repeated lookup spends no API calls. Nothing here ever raises for network trouble:
you get ``trust: "unknown"`` and a ``status`` that says why.

    reputation.py anthropics/claude-code https://github.com/owner/name
    reputation.py --set-min-trust established

Python 3.10+, standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog  # noqa: E402  (sibling module)
import journal  # noqa: E402  (sibling module)

SCHEMA_VERSION = 1

# --- thresholds (documented above and in the README) -------------------------------------------------------------
ESTABLISHED_MIN_STARS = 100
EMERGING_MIN_STARS = 20
ACTIVE_DAYS = 365  # a push within 12 months counts as "active"
STALE_DAYS = 548  # no push for more than 18 months counts as "stale"
CACHE_TTL_SECONDS = 24 * 3600
TIMEOUT_SECONDS = 5.0

OFFICIAL_OWNERS = frozenset({"anthropics"})
OFFICIAL_MARKETPLACES = frozenset({"claude-plugins-official", "anthropic-agent-skills"})

TRUST_LEVELS = ("stale", "unknown", "emerging", "established", "official")  # worst to best
TRUST_RANK = {name: rank for rank, name in enumerate(TRUST_LEVELS)}
DEFAULT_MIN_TRUST = "emerging"
NO_LICENSE_VALUES = frozenset({"", "none", "noassertion"})

API_ROOT = "https://api.github.com/repos"
_REPO_NAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,98}[A-Za-z0-9_])?/[A-Za-z0-9._-]{1,100}$")
_URL = re.compile(r"^(?:https?://(?:www\.)?github\.com/|git@github\.com:|github\.com/)([^/\s]+)/([^/\s#?]+)", re.I)

Fetcher = Callable[[str, float], dict]


class FetchError(Exception):
    """A lookup that failed; ``status`` is one of not_found, rate_limited, unreachable, bad_response."""

    def __init__(self, status: str, detail: str = ""):
        super().__init__(f"{status}: {detail}" if detail else status)
        self.status = status
        self.detail = detail


# --------------------------------------------------------------------------- references


def parse_repo_ref(value: object) -> str | None:
    """``owner/name`` from ``owner/name``, a GitHub URL or ``git@github.com:owner/name.git``; None otherwise."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    match = _URL.match(text)
    if match:
        owner, name = match.group(1), match.group(2)
        name = name[:-4] if name.lower().endswith(".git") else name
        text = f"{owner}/{name}"
    if "://" in text or text.count("/") != 1:
        return None
    if not _REPO_NAME.match(text) or text.split("/")[1] in (".", ".."):
        return None
    return text


def is_official(full_name: str | None, source: object = None, name: object = None) -> bool:
    """A repository of Anthropic, or a plugin that the bundled catalog lists in an official marketplace.

    The marketplace name alone proves nothing (anyone can type it): the catalog must list that repository, or
    that plugin name (``name``, or ``source`` written as ``plugin@marketplace``), under that marketplace."""
    owner = (full_name or "").split("/")[0].lower()
    if owner in OFFICIAL_OWNERS:
        return True
    if not isinstance(source, str) or not source.strip():
        return False
    plugin, _, marketplace = source.strip().lower().rpartition("@")
    if marketplace not in OFFICIAL_MARKETPLACES:
        return False
    plugin = plugin or (name.strip().lower() if isinstance(name, str) else "")
    repo = (full_name or "").lower()
    for entry in catalog.load().get("entries", []):
        if not isinstance(entry, dict) or str(entry.get("marketplace") or "").lower() != marketplace:
            continue
        if plugin and str(entry.get("name") or "").lower() == plugin:
            return True
        if repo and (parse_repo_ref(entry.get("url")) or "").lower() == repo:
            return True
    return False


# --------------------------------------------------------------------------- trust


def _parse_date(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def has_license(license_value: object) -> bool:
    return isinstance(license_value, str) and license_value.strip().lower() not in NO_LICENSE_VALUES


def trust_level(
    stars: object, pushed_at: object, archived: object, license_value: object, official: bool = False, now: datetime | None = None
) -> tuple[str, str]:
    """Return ``(trust, reason)``. ``stars`` None means there is no data."""
    if official:
        return "official", "official Anthropic source"
    if not isinstance(stars, int) or isinstance(stars, bool):
        return "unknown", "no reputation data"
    now = now or datetime.now(timezone.utc)
    pushed = _parse_date(pushed_at)
    idle_days = (now - pushed).days if pushed else None
    if archived:
        return "stale", "archived repository"
    if idle_days is not None and idle_days > STALE_DAYS:
        return "stale", f"no push for {idle_days // 30} months"
    if idle_days is None:
        return "unknown", "last push date unknown"
    active = idle_days <= ACTIVE_DAYS
    if stars >= ESTABLISHED_MIN_STARS and active and has_license(license_value):
        return "established", f"{stars} stars, active, licensed"
    if stars >= EMERGING_MIN_STARS and active:
        reason = f"{stars} stars, active"
        if stars >= ESTABLISHED_MIN_STARS:
            reason += ", no license"
        return "emerging", reason
    if stars < EMERGING_MIN_STARS:
        return "unknown", f"only {stars} stars"
    return "unknown", f"{stars} stars but idle for {idle_days // 30} months"


def rank(trust: object) -> int:
    return TRUST_RANK.get(trust, TRUST_RANK["unknown"]) if isinstance(trust, str) else TRUST_RANK["unknown"]


def meets_minimum(trust: object, minimum: str) -> bool:
    return rank(trust) >= TRUST_RANK.get(minimum, TRUST_RANK[DEFAULT_MIN_TRUST])


# --------------------------------------------------------------------------- settings


def config_path() -> Path:
    return journal.journal_dir() / "config.json"


def min_trust_setting() -> str:
    """Minimum trust for offers: ``CT_MIN_TRUST``, else ``min_trust`` in config.json, else ``emerging``."""
    value = os.environ.get("CT_MIN_TRUST", "").strip().lower()
    if value in TRUST_RANK:
        return value
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
        value = str(data.get("min_trust", "")).strip().lower() if isinstance(data, dict) else ""
    except (OSError, ValueError):
        value = ""
    return value if value in TRUST_RANK else DEFAULT_MIN_TRUST


def set_min_trust(level: str) -> Path:
    if level not in TRUST_RANK:
        raise ValueError(f"min trust must be one of {', '.join(TRUST_LEVELS)}")
    path = config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        data = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        data = {}
    data["min_trust"] = level
    journal.ensure_root()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(data, indent=2) + "\n")
    return path


# --------------------------------------------------------------------------- cache


def cache_dir() -> Path:
    return journal.journal_dir() / "cache"


def cache_enabled() -> bool:
    return journal.journaling_enabled()


def _cache_file(full_name: str) -> Path:
    return cache_dir() / ("repo-" + full_name.replace("/", "--").lower() + ".json")


def read_cache(path: Path, now: datetime, ttl: float = CACHE_TTL_SECONDS) -> dict | None:
    """The cached ``info`` if the file is fresh (younger than ``ttl``) and well formed, else None."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        fetched = _parse_date(data["fetched_at"])
        info = data["info"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if fetched is None or not isinstance(info, dict):
        return None
    age = (now - fetched).total_seconds()
    if age < 0 or age >= ttl:
        return None
    return info


def write_cache(path: Path, info: dict, now: datetime) -> None:
    try:
        journal.ensure_root()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        payload = {"schema_version": SCHEMA_VERSION, "fetched_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "info": info}
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False))
        os.replace(tmp, path)
    except OSError:
        pass  # a cache that cannot be written is not an error


# --------------------------------------------------------------------------- fetching


def normalize_payload(payload: object) -> dict:
    """Reduce a ``GET /repos/{owner}/{name}`` answer to the fields we keep. Raises ``FetchError`` if it is broken."""
    if not isinstance(payload, dict) or not isinstance(payload.get("stargazers_count"), int):
        raise FetchError("bad_response", "unexpected answer from GitHub")
    raw_license = payload.get("license")
    license_info: dict = raw_license if isinstance(raw_license, dict) else {}
    raw_owner = payload.get("owner")
    owner: dict = raw_owner if isinstance(raw_owner, dict) else {}
    license_name = license_info.get("spdx_id") or license_info.get("name")
    if not has_license(license_name):
        license_name = None
    return {
        "full_name": payload.get("full_name") if isinstance(payload.get("full_name"), str) else None,
        "stars": payload["stargazers_count"],
        "forks": payload.get("forks_count") if isinstance(payload.get("forks_count"), int) else 0,
        "pushed_at": payload.get("pushed_at") if isinstance(payload.get("pushed_at"), str) else None,
        "created_at": payload.get("created_at") if isinstance(payload.get("created_at"), str) else None,
        "archived": bool(payload.get("archived")),
        "license": license_name,
        "owner_type": "Organization"
        if owner.get("type") == "Organization"
        else ("User" if owner.get("type") == "User" else None),
        "open_issues": payload.get("open_issues_count") if isinstance(payload.get("open_issues_count"), int) else None,
    }


def fetch_with_gh(full_name: str, timeout: float) -> dict:
    """``gh api`` with the user's own session. Raises FetchError(not_found) on 404, OSError/FetchError otherwise."""
    gh = shutil.which("gh")
    if not gh:
        raise FileNotFoundError("gh is not installed")
    env = {**os.environ, "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"}
    try:
        done = subprocess.run(
            [gh, "api", f"repos/{full_name}"], capture_output=True, text=True, timeout=timeout, env=env, check=False
        )
    except subprocess.TimeoutExpired as exc:
        raise OSError("gh timed out") from exc
    if done.returncode != 0:
        message = (done.stderr or "") + (done.stdout or "")
        if "HTTP 404" in message:
            raise FetchError("not_found", full_name)
        raise OSError("gh could not answer")  # not logged in, rate limited, offline: try the public API next
    try:
        return json.loads(done.stdout)
    except ValueError as exc:
        raise FetchError("bad_response", "gh printed invalid JSON") from exc


def fetch_with_http(full_name: str, timeout: float) -> dict:
    """Public GitHub API, no token."""
    request = urllib.request.Request(
        f"{API_ROOT}/{full_name}",
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "critical-thinking-claude",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed https URL
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise FetchError("not_found", full_name) from exc
        if exc.code in (403, 429):
            raise FetchError("rate_limited", f"HTTP {exc.code}") from exc
        raise FetchError("unreachable", f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        reason = getattr(exc, "reason", None)
        raise FetchError("unreachable", f"{type(exc).__name__}: {reason}" if reason else type(exc).__name__) from exc
    except ValueError as exc:
        raise FetchError("bad_response", "invalid JSON") from exc


def default_fetch(full_name: str, timeout: float = TIMEOUT_SECONDS) -> dict:
    """``gh api`` first, then the public API. Raises FetchError."""
    try:
        return fetch_with_gh(full_name, timeout)
    except FetchError as exc:
        if exc.status == "not_found":
            raise
    except OSError:
        pass
    return fetch_with_http(full_name, timeout)


# --------------------------------------------------------------------------- lookup


def status_message(status: str, detail: str = "") -> str | None:
    """A sentence a person can read for a failed lookup; None when there is nothing to say (``ok``)."""
    if status == "unreachable":
        return "No network: could not reach GitHub" + (f" ({detail})" if detail else "")
    if status == "rate_limited":
        return "GitHub is limiting requests right now: try again later" + (f" ({detail})" if detail else "")
    if status == "not_found":
        return "GitHub has no such repository"
    return None


def empty_info(status: str, detail: str = "", repo: str | None = None) -> dict:
    return {
        "repo": repo,
        "status": status,
        "detail": detail,
        "message": status_message(status, detail),
        "stars": None,
        "forks": None,
        "pushed_at": None,
        "created_at": None,
        "archived": None,
        "license": None,
        "owner_type": None,
        "open_issues": None,
        "cached": False,
    }


def lookup(
    ref: object,
    source: object = None,
    *,
    fetch: Fetcher | None = None,
    now: datetime | None = None,
    use_cache: bool = True,
    refresh: bool = False,
    ttl: float = CACHE_TTL_SECONDS,
    timeout: float = TIMEOUT_SECONDS,
    name: object = None,
) -> dict:
    """Reputation of one repository. Never raises: trouble becomes ``status != "ok"`` and ``trust: "unknown"``.

    ``source`` is where the candidate came from (a marketplace name) and ``name`` the plugin's name there: a plugin
    that the bundled catalog lists in the official marketplace is ``official`` even when its repository cannot be
    reached."""
    now = now or datetime.now(timezone.utc)
    full_name = parse_repo_ref(ref)
    official = is_official(full_name, source, name)
    if not full_name:
        info = empty_info("no_repo", "no GitHub repository given")
        info["repo"] = None
        return _finish(info, official, now)
    cache_file = _cache_file(full_name)
    use_cache = use_cache and cache_enabled()
    if use_cache and not refresh:
        cached = read_cache(cache_file, now, ttl)
        if cached is not None:
            return _finish({**empty_info("ok", repo=full_name), **cached, "repo": full_name, "cached": True}, official, now)
    fetch = fetch or default_fetch
    try:
        info = {**empty_info("ok", repo=full_name), **normalize_payload(fetch(full_name, timeout))}
    except FetchError as exc:
        return _finish(empty_info(exc.status, exc.detail, full_name), official, now)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        return _finish(empty_info("unreachable", type(exc).__name__, full_name), official, now)
    info["repo"] = full_name
    if use_cache:
        write_cache(cache_file, {k: v for k, v in info.items() if k not in ("cached", "status", "detail")}, now)
    return _finish(info, official, now)


def _finish(info: dict, official: bool, now: datetime) -> dict:
    trust, reason = trust_level(
        info.get("stars"), info.get("pushed_at"), info.get("archived"), info.get("license"), official=official, now=now
    )
    if info["status"] != "ok" and not official:
        reason = f"could not check ({info['status']}): treated as unknown"
    info["trust"], info["trust_reason"], info["official"] = trust, reason, official
    return info


# --------------------------------------------------------------------------- display


def format_stars(stars: object) -> str:
    if not isinstance(stars, int):
        return "?"
    if stars >= 1_000_000:
        return f"{stars / 1_000_000:.1f}".rstrip("0").rstrip(".") + "M"
    if stars >= 10_000:
        return f"{round(stars / 1000)}k"
    if stars >= 1000:
        return f"{stars / 1000:.1f}".rstrip("0").rstrip(".") + "k"
    return str(stars)


def format_age(value: object, now: datetime | None = None) -> str:
    pushed = _parse_date(value)
    if pushed is None:
        return "?"
    days = max(0, ((now or datetime.now(timezone.utc)) - pushed).days)
    if days < 1:
        return "today"
    if days < 14:
        return f"{days} day{'s' if days != 1 else ''} ago"
    if days < 60:
        weeks = days // 7
        return f"{weeks} weeks ago"
    if days < 730:
        return f"{days // 30} months ago"
    return f"{days // 365} years ago"


def summary_line(info: dict, now: datetime | None = None) -> str:
    """``★ 1.2k, updated 2 weeks ago, MIT``; ``installed`` / ``no data`` when there is nothing to show."""
    if not isinstance(info.get("stars"), int):
        return "installed on this machine" if info.get("installed") else "no reputation data"
    license_text = info.get("license") if has_license(info.get("license")) else "no license"
    return f"★ {format_stars(info['stars'])}, updated {format_age(info.get('pushed_at'), now)}, {license_text}"


# --------------------------------------------------------------------------- CLI


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="reputation.py",
        description="Stars, activity, license and a trust level (official, established, emerging, unknown, stale) "
        "for GitHub repositories. Prints JSON.",
        epilog=f"Cache: {CACHE_TTL_SECONDS // 3600} h in <journal>/cache. Minimum trust for offers: "
        "CT_MIN_TRUST, config.json or 'emerging'.",
    )
    parser.add_argument("repos", nargs="*", help="owner/name or a GitHub URL")
    parser.add_argument("--source", help="where it came from, e.g. claude-plugins-official (marks it official)")
    parser.add_argument("--refresh", action="store_true", help="ignore the cache")
    parser.add_argument("--timeout", type=float, default=TIMEOUT_SECONDS, help="seconds per request (default 5)")
    parser.add_argument("--set-min-trust", choices=TRUST_LEVELS, help="save the minimum trust offers will accept")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    out: dict = {"schema_version": SCHEMA_VERSION, "kind": "reputation"}
    if args.set_min_trust:
        try:
            out["config_saved"] = journal.display_path(set_min_trust(args.set_min_trust))
        except OSError as exc:
            out["error"] = f"could not write: {exc.__class__.__name__}"
            json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
            sys.stdout.write("\n")
            return 1
    out["min_trust"] = min_trust_setting()
    out["results"] = [lookup(ref, args.source, refresh=args.refresh, timeout=args.timeout) for ref in args.repos]
    for item in out["results"]:
        item["summary"] = summary_line(item)
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    import textio  # a sibling file; imported here so the module also loads on its own

    textio.utf8_stdout()
    sys.exit(main())
