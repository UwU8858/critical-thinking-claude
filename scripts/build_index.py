#!/usr/bin/env python3
"""Rebuild ``data/index.jsonl.gz``: the plugin's own list of candidate skills, plugins and repositories (needs the network).

The search reads this index first, offline and without spending GitHub API calls, and adds live GitHub answers when
it can. Only metadata is stored (name, description, topics, stars, dates, license); never the content of a skill.

Sources, all public:

* **GitHub topics** (``SEARCH_QUERIES``): repositories tagged ``claude-skills``, ``agent-skills``,
  ``claude-code-plugin`` and similar, with at least ``MIN_STARS`` stars and a push in the last 18 months; for the
  broad topics ``claude-code`` and ``mcp-server``, at least ``MIN_STARS_BROAD``. GitHub's search API answers at most
  1000 results per query, so a query with more is split by star ranges.
* **Curated lists with an open license** (``LISTS``): the GitHub links of their README, looked up through the API.
  Only the link is taken from the list, never its text.
* **Plugin marketplaces** of the indexed repositories with at least ``MIN_STARS_MARKETPLACE`` stars: each plugin of
  their ``.claude-plugin/marketplace.json`` becomes an entry ``owner/repo:plugin`` with the marketplace's stars.

Anthropic's own marketplace and skills stay in ``data/catalog.json`` (``build_catalog.py``).

The file is gzipped JSON lines of at most ``MAX_BYTES``: entries from the skill and plugin topics and the lists always
go in, the others by stars as many as fit. Stars are rounded down to two significant digits (exact at the trust
thresholds 20 and 100) and dates to the month, so a refresh changes little.

    python3 scripts/build_index.py                       # writes data/index.jsonl.gz (about 30 minutes)
    python3 scripts/build_index.py --cache /tmp/ct-raw   # keep the raw answers there and reuse them
    python3 scripts/build_index.py --check               # exit 1 if the shipped index is older than 30 days

Uses ``gh`` (GitHub CLI) when logged in, otherwise ``GITHUB_TOKEN``; the search API allows 30 calls a minute, so
the script waits ``PAUSE`` seconds between searches.

Python 3.10+, standard library only.
"""

from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import index  # noqa: E402  (sibling module)

MIN_STARS = 20  # the trust policy hides repositories with fewer stars anyway
MIN_STARS_BROAD = 100
MIN_STARS_MARKETPLACE = 100
MAX_PLUGINS_PER_MARKETPLACE = 300
ACTIVE_DAYS = 548  # 18 months, the trust policy's "stale" limit
MAX_AGE_DAYS = 30
PAUSE = 2.2  # seconds between search calls (30 a minute)
DESCRIPTION_LIMIT = 200
TOPICS_LIMIT = 8
MAX_BYTES = 1_900_000  # the shipped, compressed file
SHIPPED_FIELDS = (
    "id", "kind", "description", "topics", "stars", "pushed", "created", "license", "fork", "marketplace", "external"
)  # fmt: skip
SHIPPED_DESCRIPTION = 160
SHIPPED_TOPICS = 6

TOPICS = (
    "claude-skills",
    "claude-skill",
    "claude-code-skills",
    "claude-code-skill",
    "agent-skills",
    "agent-skill",
    "anthropic-skills",
    "claude-agent-skills",
    "claude-code-plugin",
    "claude-code-plugins",
    "claude-plugin",
    "claude-plugins",
    "claude-code-subagents",
    "claude-code-agents",
    "claude-code-commands",
)
BROAD_TOPICS = ("claude-code", "mcp-server")
KEYWORDS = ("claude skill", "claude code plugin", "agent skills")
SEARCH_QUERIES: tuple[tuple[str, int], ...] = (
    tuple((f"topic:{t}", MIN_STARS) for t in TOPICS)
    + tuple((f"topic:{t}", MIN_STARS_BROAD) for t in BROAD_TOPICS)
    + tuple((f"{k} in:name,description", MIN_STARS) for k in KEYWORDS)
)
# Curated lists published under an open license (checked when added; the build skips a list whose license changed).
LISTS = (
    ("hesreallyhim/awesome-claude-code", "README.md"),
    ("ccplugins/awesome-claude-code-plugins", "README.md"),
    ("heilcheng/awesome-agent-skills", "README.md"),
    ("jqueryscript/awesome-claude-code", "README.md"),
    ("webfuse-com/awesome-claude", "README.md"),
    ("karanb192/awesome-claude-skills", "README.md"),
    ("rohitg00/awesome-claude-code-toolkit", "README.md"),
)
IN_CATALOG = frozenset({"anthropics/claude-plugins-official", "anthropics/skills"})  # see build_catalog.py
OPEN_LICENSES = frozenset({"MIT", "Apache-2.0", "CC0-1.0", "CC-BY-4.0", "BSD-3-Clause", "BSD-2-Clause", "Unlicense"})
_LINK = re.compile(r"https?://github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9._-]+)")
_NOT_REPOS = frozenset({"topics", "orgs", "sponsors", "marketplace", "features", "apps", "settings", "login", "about"})


class GitHub:
    """GitHub API calls through ``gh`` (or ``GITHUB_TOKEN``), with an optional cache folder for raw answers."""

    def __init__(self, cache: Path | None = None):
        self.cache = cache
        self.gh = shutil.which("gh")
        self.token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        self.last_search = 0.0
        self.calls = {"search": 0, "core": 0, "graphql": 0}

    def _cached(self, key: str) -> object | None:
        if self.cache is None:
            return None
        path = self.cache / f"{hashlib.sha256(key.encode()).hexdigest()[:32]}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def _store(self, key: str, value: object) -> None:
        if self.cache is not None:
            self.cache.mkdir(parents=True, exist_ok=True)
            path = self.cache / f"{hashlib.sha256(key.encode()).hexdigest()[:32]}.json"
            path.write_text(json.dumps(value), encoding="utf-8")

    def _call(self, args: list[str], url: str, body: dict | None = None) -> object:
        if self.gh:
            command = [self.gh, "api", *args]
            done = subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)
            if done.returncode == 0:
                return json.loads(done.stdout)
            if "Not Found" in done.stdout + done.stderr or "HTTP 404" in done.stderr:
                return None
            raise OSError(f"gh api failed: {done.stderr.strip()[:200]}")
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "critical-thinking-claude"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed https API URL
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            raise

    def search(self, query: str, page: int) -> dict:
        key = f"search|{query}|{page}"
        cached = self._cached(key)
        if isinstance(cached, dict):
            return cached
        wait = PAUSE - (time.monotonic() - self.last_search)
        if wait > 0:
            time.sleep(wait)
        self.last_search = time.monotonic()
        params = {"q": query, "sort": "stars", "order": "desc", "per_page": "100", "page": str(page)}
        args = ["-X", "GET", "search/repositories"] + [x for k, v in params.items() for x in ("-f", f"{k}={v}")]
        result = self._call(args, "https://api.github.com/search/repositories?" + urllib.parse.urlencode(params))
        self.calls["search"] += 1
        result = result if isinstance(result, dict) else {"items": [], "total_count": 0}
        self._store(key, result)
        return result

    def get(self, path: str) -> object:
        key = f"get|{path}"
        cached = self._cached(key)
        if cached is not None:
            return cached.get("value") if isinstance(cached, dict) else None
        result = self._call([path], f"https://api.github.com/{path}")
        self.calls["core"] += 1
        self._store(key, {"value": result})
        return result

    def graphql(self, query: str) -> dict:
        key = f"graphql|{query}"
        cached = self._cached(key)
        if isinstance(cached, dict):
            return cached
        result = self._call(["graphql", "-f", f"query={query}"], "https://api.github.com/graphql", {"query": query})
        self.calls["graphql"] += 1
        result = result if isinstance(result, dict) else {}
        self._store(key, result)
        return result


# --------------------------------------------------------------------------- entries


def round_stars(stars: int) -> int:
    """Down to two significant digits: 1234 -> 1200, 99 -> 99. Exact for the thresholds 20 and 100."""
    if stars < 100:
        return max(0, stars)
    step = 10 ** (len(str(stars)) - 2)
    return stars // step * step


def month(value: object) -> str | None:
    return value[:7] if isinstance(value, str) and re.match(r"\d{4}-\d{2}", value) else None


def clean(text: object, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def kind_of(name: str, description: str, topics: list[str]) -> str:
    """``skill``, ``plugin``, ``mcp`` or ``repo``, from the words the repository uses about itself."""
    words = set(index.words(" ".join([name, description, " ".join(topics)])))
    if words & {"marketplace", "plugin", "plugins"}:
        return "plugin"
    if words & {"skill", "skills"} or any("skill" in t for t in topics):
        return "skill"
    if "mcp" in words or any(t.startswith("mcp") for t in topics):
        return "mcp"
    return "repo"


def repo_entry(repo: dict, source: str) -> dict:
    name = str(repo.get("full_name") or "")
    description = clean(repo.get("description"), DESCRIPTION_LIMIT)
    topics = [str(t) for t in (repo.get("topics") or [])][:TOPICS_LIMIT]
    license_info = repo.get("license") or {}
    entry = {
        "id": name,
        "kind": kind_of(name.split("/")[-1], description, topics),
        "description": description,
        "topics": topics,
        "stars": round_stars(int(repo.get("stargazers_count") or 0)),
        "pushed": month(repo.get("pushed_at")),
        "created": month(repo.get("created_at")),
        "license": license_info.get("spdx_id") if isinstance(license_info, dict) else None,
        "owner_type": ((repo.get("owner") or {}).get("type")),
        "sources": [source],
    }
    if repo.get("fork"):
        entry["fork"] = True
    return entry


def graphql_repo(node: dict) -> dict:
    """A GraphQL repository node in the shape of a REST search item."""
    return {
        "full_name": node.get("nameWithOwner"),
        "description": node.get("description"),
        "topics": [t["topic"]["name"] for t in ((node.get("repositoryTopics") or {}).get("nodes") or [])],
        "stargazers_count": node.get("stargazerCount") or 0,
        "pushed_at": node.get("pushedAt"),
        "created_at": node.get("createdAt"),
        "license": {"spdx_id": (node.get("licenseInfo") or {}).get("spdxId")} if node.get("licenseInfo") else None,
        "owner": {"type": "Organization" if (node.get("owner") or {}).get("__typename") == "Organization" else "User"},
        "archived": node.get("isArchived"),
        "fork": node.get("isFork"),
    }


def keep(repo: dict, min_stars: int, now: datetime) -> bool:
    if repo.get("archived") or int(repo.get("stargazers_count") or 0) < min_stars:
        return False
    pushed = repo.get("pushed_at") or ""
    return bool(pushed) and pushed[:10] >= (now - timedelta(days=ACTIVE_DAYS)).strftime("%Y-%m-%d")


# --------------------------------------------------------------------------- sources


def search_all(api: GitHub, base: str, min_stars: int, now: datetime, log) -> list[dict]:
    """Every repository a query finds, splitting the star range while GitHub caps an answer at 1000 results."""
    since = (now - timedelta(days=ACTIVE_DAYS)).strftime("%Y-%m-%d")
    found: list[dict] = []
    ranges: list[tuple[int, int | None]] = [(min_stars, None)]
    while ranges:
        low, high = ranges.pop()
        stars = f"stars:>={low}" if high is None else f"stars:{low}..{high}"
        query = f"{base} {stars} pushed:>={since} archived:false"
        first = api.search(query, 1)
        total = int(first.get("total_count") or 0)
        items = list(first.get("items") or [])
        top = high if high is not None else (int(items[0].get("stargazers_count") or low) if items else low)
        if total > 1000 and top > low:
            middle = max(low, min(top - 1, int((low * top) ** 0.5)))  # star counts are skewed: split geometrically
            ranges += [(low, middle), (middle + 1, high)]
            continue
        page = 2
        while len(items) < min(total, 1000) and page <= 10:
            more = api.search(query, page).get("items") or []
            if not more:
                break
            items += more
            page += 1
        log(f"{query}: {len(items)} of {total}")
        found += items
    return found


def list_links(api: GitHub, repo: str, path: str) -> list[str]:
    """``owner/name`` of every GitHub repository linked in a list's README (only when the list has an open license)."""
    meta = api.get(f"repos/{repo}")
    spdx = ((meta or {}).get("license") or {}).get("spdx_id") if isinstance(meta, dict) else None
    if spdx not in OPEN_LICENSES:
        return []
    data = api.get(f"repos/{repo}/contents/{path}")
    if not isinstance(data, dict) or "content" not in data:
        return []
    text = base64.b64decode(data["content"]).decode("utf-8", "replace")
    names = []
    for owner, name in _LINK.findall(text):
        name = name.removesuffix(".git").rstrip(".")
        if owner.lower() in _NOT_REPOS or not name:
            continue
        names.append(f"{owner}/{name}")
    return list(dict.fromkeys(n for n in names if n.lower() != repo.lower()))


def lookup(api: GitHub, names: list[str]) -> list[dict]:
    """Repository metadata for many ``owner/name`` at once (GraphQL, 50 per call)."""
    found = []
    fields = (
        "nameWithOwner description stargazerCount pushedAt createdAt isArchived isFork licenseInfo { spdxId } "
        "owner { __typename } repositoryTopics(first: 10) { nodes { topic { name } } }"
    )
    for start in range(0, len(names), 50):
        chunk = names[start : start + 50]
        parts = []
        for i, name in enumerate(chunk):
            owner, repo = name.split("/", 1)
            parts.append(f"r{i}: repository(owner: {json.dumps(owner)}, name: {json.dumps(repo)}) {{ {fields} }}")
        try:
            data = api.graphql("query { " + " ".join(parts) + " }")
        except OSError:
            continue  # a renamed or deleted repository makes gh fail the whole call: skip that chunk
        for node in (data.get("data") or {}).values():
            if isinstance(node, dict) and node.get("nameWithOwner"):
                found.append(graphql_repo(node))
    return found


def lives_elsewhere(source: object, host_id: str) -> bool:
    """Is a marketplace plugin's code in another repository? ``source`` is the plugin's field in marketplace.json:
    a relative path (``./plugins/x``) is the marketplace's own repository; a URL or a ``{"repo": ...}`` object
    that names a different repository is somewhere else."""
    if isinstance(source, dict):
        source = source.get("repo") or source.get("url") or ""
        source = f"github.com/{source}" if isinstance(source, str) and re.fullmatch(r"[\w.-]+/[\w.-]+", source) else source
    if not isinstance(source, str) or not ("://" in source or source.startswith(("git@", "github.com/"))):
        return False  # a plain string is a path inside the marketplace's own repository
    match = re.search(r"(?:github\.com[/:])?([A-Za-z0-9-]+/[A-Za-z0-9._-]+?)(?:\.git)?/?$", source.strip())
    return not (match and match.group(1).lower() == host_id.lower())


def marketplace_entries(api: GitHub, host: dict) -> list[dict]:
    """One entry per plugin of a repository's ``.claude-plugin/marketplace.json``.

    The stars, dates and license are the marketplace repository's, not the plugin's: the search marks them so
    (``stars_of: "marketplace"``). ``external`` says that the plugin's code is in another repository, and then the
    search does not let those numbers make it "established"."""
    data = api.get(f"repos/{host['id']}/contents/.claude-plugin/marketplace.json")
    if not isinstance(data, dict) or "content" not in data:
        return []
    try:
        market = json.loads(base64.b64decode(data["content"]).decode("utf-8"))
    except ValueError:
        return []
    plugins = market.get("plugins") if isinstance(market, dict) else None
    if not isinstance(plugins, list) or len(plugins) < 2:  # a single plugin is the repository itself
        return []
    entries = []
    for plugin in plugins[:MAX_PLUGINS_PER_MARKETPLACE]:
        if not isinstance(plugin, dict) or not plugin.get("name") or not plugin.get("description"):
            continue
        name = re.sub(r"[^A-Za-z0-9._-]+", "-", str(plugin["name"]))[:80]
        keywords = [str(k) for k in (plugin.get("keywords") or plugin.get("tags") or []) if isinstance(k, str)]
        if isinstance(plugin.get("category"), str):
            keywords.append(plugin["category"])
        entries.append(
            {
                **{k: host[k] for k in ("stars", "pushed", "created", "license", "owner_type")},
                "id": f"{host['id']}:{name}",
                "kind": "plugin",
                "description": clean(plugin["description"], DESCRIPTION_LIMIT),
                "topics": keywords[:TOPICS_LIMIT],
                "sources": ["marketplace"],
                "marketplace": str(market.get("name") or host["id"].split("/")[-1])[:80],
                "external": lives_elsewhere(plugin.get("source"), host["id"]),
            }
        )
    return entries


def build(api: GitHub, now: datetime, log=print) -> dict:
    entries: dict[str, dict] = {}

    def add(repo: dict, source: str, min_stars: int) -> None:
        if not keep(repo, min_stars, now) or not repo.get("full_name"):
            return
        name = repo["full_name"]
        if name in entries:
            if source not in entries[name]["sources"]:
                entries[name]["sources"].append(source)
            return
        entries[name] = repo_entry(repo, source)

    for base, min_stars in SEARCH_QUERIES:
        for repo in search_all(api, base, min_stars, now, log):
            add(repo, base.split(" in:")[0], min_stars)
    lists = []
    for list_repo, path in LISTS:
        names = list_links(api, list_repo, path)
        if not names:
            log(f"{list_repo}: skipped (no open license or no links)")
            continue
        lists.append(f"https://github.com/{list_repo}")
        missing = [n for n in names if n not in entries]
        for found in lookup(api, missing):
            add(found, f"list:{list_repo}", MIN_STARS)
        for name in names:
            if name in entries and f"list:{list_repo}" not in entries[name]["sources"]:
                entries[name]["sources"].append(f"list:{list_repo}")
        log(f"{list_repo}: {len(names)} links")
    hosts = [
        e
        for e in entries.values()
        if e["stars"] >= MIN_STARS_MARKETPLACE and e["kind"] == "plugin" and e["id"].lower() not in IN_CATALOG
    ]
    plugins = 0
    for host in hosts:
        for entry in marketplace_entries(api, host):
            if entry["id"] not in entries:
                entries[entry["id"]] = entry
                plugins += 1
    log(f"marketplaces: {len(hosts)} looked at, {plugins} plugins")
    return {
        "schema_version": 1,
        "kind": "candidate-index",
        "generated_at": now.strftime("%Y-%m-%d"),
        "sources": {
            "github_search": [f"{q} stars:>={s}" for q, s in SEARCH_QUERIES],
            "lists": lists,
            "marketplaces": f".claude-plugin/marketplace.json of indexed plugin repositories with {MIN_STARS_MARKETPLACE}+ stars",
        },
        "entries": sorted(entries.values(), key=lambda e: e["id"].lower()),
    }


def compact(entry: dict) -> dict:
    """What is shipped of an entry: no per-entry source list, short description and topics."""
    found = {k: entry[k] for k in SHIPPED_FIELDS if entry.get(k) not in (None, "", [], False)}
    if "description" in found:
        found["description"] = clean(found["description"], SHIPPED_DESCRIPTION)
    if "topics" in found:
        found["topics"] = found["topics"][:SHIPPED_TOPICS]
    return found


def core(entry: dict) -> bool:
    """Found through a skill or plugin topic or a curated list (always kept), not only through a broad search."""
    return any((s.startswith("topic:") and s[6:] in TOPICS) or s.startswith("list:") for s in entry.get("sources", []))


def pack(header: dict, entries: list[dict]) -> bytes:
    lines = [json.dumps({**header, "count": len(entries)}, ensure_ascii=False, sort_keys=True)]
    lines += [json.dumps(compact(e), ensure_ascii=False, sort_keys=True, separators=(",", ":")) for e in entries]
    return gzip.compress(("\n".join(lines) + "\n").encode("utf-8"), compresslevel=9, mtime=0)


def write(data: dict, path: Path, budget: int = MAX_BYTES) -> int:
    """Gzipped JSON lines (a header, then one entry per line, sorted by id), at most ``budget`` bytes: entries from
    the skill and plugin topics and the lists always go in; the rest (broad topics, keyword searches, marketplace
    plugins) by stars, as many as fit. Returns the number of entries written."""
    header = {k: v for k, v in data.items() if k != "entries"}
    entries = data["entries"]
    kept = [e for e in entries if core(e)]
    rest = sorted((e for e in entries if not core(e)), key=lambda e: (-(e.get("stars") or 0), e["id"]))

    def build(count: int) -> tuple[bytes, list[dict]]:
        chosen = sorted(kept + rest[:count], key=lambda e: e["id"].lower())
        return pack(header, chosen), chosen

    low, high = 0, len(rest)
    blob, chosen = build(high)
    if len(blob) > budget:
        while low < high:  # the largest number of extra entries that still fits
            middle = (low + high + 1) // 2
            if len(build(middle)[0]) <= budget:
                low = middle
            else:
                high = middle - 1
        blob, chosen = build(low)
    path.write_bytes(blob)
    return len(chosen)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="build_index.py", description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=index.INDEX_FILE)
    parser.add_argument("--cache", type=Path, help="folder for the raw API answers (reused on the next run)")
    parser.add_argument("--check", action="store_true", help=f"fail if the index is older than {MAX_AGE_DAYS} days")
    args = parser.parse_args(argv)
    if args.check:
        stamp = index.load().get("generated_at")
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(f"{stamp}T00:00:00+00:00")).days if stamp else None
        print(json.dumps({"generated_at": stamp, "age_days": age, "entries": len(index.load()["entries"])}))
        return 0 if age is not None and age <= MAX_AGE_DAYS else 1
    api = GitHub(args.cache)
    data = build(api, datetime.now(timezone.utc), log=lambda m: print(m, file=sys.stderr))
    written = write(data, args.output)
    print(
        json.dumps({"found": len(data["entries"]), "entries": written, "bytes": args.output.stat().st_size, "calls": api.calls})
    )
    return 0


if __name__ == "__main__":
    import textio  # a sibling file; imported here so the module also loads on its own

    textio.utf8_stdout()
    sys.exit(main())
