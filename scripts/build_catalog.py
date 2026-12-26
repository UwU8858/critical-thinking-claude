#!/usr/bin/env python3
"""Rebuild ``data/catalog.json`` from Anthropic's official sources (needs the network; uses ``gh`` when logged in).

Sources: the official plugin marketplace (``anthropics/claude-plugins-official``, file
``.claude-plugin/marketplace.json``) and the skills repository (``anthropics/skills``: each ``skills/<name>/SKILL.md``).
Nothing is picked by hand: every plugin and every skill listed there goes in, with its own description.

    python3 scripts/build_catalog.py            # writes data/catalog.json
    python3 scripts/build_catalog.py --check    # exits 1 if the shipped catalog is older than 90 days

Python 3.10+, standard library only.
"""

from __future__ import annotations

import argparse
import base64
import json
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog  # noqa: E402

MARKETPLACE = ("anthropics/claude-plugins-official", ".claude-plugin/marketplace.json")
SKILLS_REPO = "anthropics/skills"
SKILLS_MARKETPLACE = ".claude-plugin/marketplace.json"
MAX_AGE_DAYS = 90


def github_api(path: str) -> object:
    """``GET https://api.github.com/<path>`` through gh when available, else the public API."""
    gh = shutil.which("gh")
    if gh:
        done = subprocess.run([gh, "api", path], capture_output=True, text=True, timeout=30, check=False)
        if done.returncode == 0:
            return json.loads(done.stdout)
    request = urllib.request.Request(f"https://api.github.com/{path}", headers={"User-Agent": "critical-thinking-claude"})
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - fixed https API URL
        return json.loads(response.read().decode("utf-8"))


def file_text(repo: str, path: str) -> str:
    data = github_api(f"repos/{repo}/contents/{path}")
    assert isinstance(data, dict)
    return base64.b64decode(data["content"]).decode("utf-8")


def front_matter(text: str) -> dict:
    """``name`` and ``description`` of a SKILL.md front matter (``key: value`` lines, or a folded ``key: >`` block)."""
    found: dict[str, str] = {}
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return found
    key = None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if key and line[:1] in (" ", "\t"):
            found[key] = (found.get(key, "") + " " + line.strip()).strip()
            continue
        name, _, value = line.partition(":")
        key = None
        if name.strip() in ("name", "description"):
            value = value.strip()
            if value in (">", "|", ">-", "|-", ">+", "|+"):
                key, found[name.strip()] = name.strip(), ""
            elif value:
                found[name.strip()] = value.strip('"')
    return found


def source_url(plugin: dict, repo: str) -> str:
    source = plugin.get("source")
    if isinstance(source, dict):
        url = source.get("url") or (f"https://github.com/{source['repo']}" if source.get("repo") else None)
        if url:
            return str(url).removesuffix(".git")
    if isinstance(source, str) and source.startswith("./"):
        return f"https://github.com/{repo}/tree/main/{source[2:]}"
    return str(plugin.get("homepage") or f"https://github.com/{repo}")


def build() -> dict:
    entries = []
    repo, path = MARKETPLACE
    market = json.loads(file_text(repo, path))
    market_name = market.get("name", "claude-plugins-official")
    for plugin in market.get("plugins", []):
        author = plugin.get("author") if isinstance(plugin.get("author"), dict) else {}
        keywords = [str(k) for k in (plugin.get("tags") or plugin.get("keywords") or [])]
        if plugin.get("category"):
            keywords.append(str(plugin["category"]))
        entries.append(
            {
                "id": f"{market_name}:{plugin['name']}",
                "name": plugin["name"],
                "kind": "plugin",
                "description": " ".join(str(plugin.get("description") or "").split()),
                "keywords": keywords,
                "publisher": author.get("name") or "Anthropic",
                "marketplace": market_name,
                "url": source_url(plugin, repo),
                "install": f"/plugin install {plugin['name']}@{market_name}",
            }
        )
    skills_market = json.loads(file_text(SKILLS_REPO, SKILLS_MARKETPLACE))
    skills_name = skills_market.get("name", "anthropic-agent-skills")
    for bundle in skills_market.get("plugins", []):
        for skill_path in bundle.get("skills", []):
            folder = skill_path.removeprefix("./")
            meta = front_matter(file_text(SKILLS_REPO, f"{folder}/SKILL.md"))
            name = meta.get("name") or folder.rsplit("/", 1)[-1]
            entries.append(
                {
                    "id": f"{skills_name}:{name}",
                    "name": name,
                    "kind": "skill",
                    "description": " ".join(meta.get("description", "").split()),
                    "keywords": [],
                    "publisher": "Anthropic",
                    "marketplace": skills_name,
                    "url": f"https://github.com/{SKILLS_REPO}/tree/main/{folder}",
                    "install": f"/plugin install {bundle['name']}@{skills_name}",
                }
            )
    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "sources": [f"https://github.com/{repo}", f"https://github.com/{SKILLS_REPO}"],
        "entries": sorted(entries, key=lambda e: e["id"]),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="build_catalog.py", description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help=f"fail if the catalog is older than {MAX_AGE_DAYS} days")
    args = parser.parse_args(argv)
    if args.check:
        stamp = catalog.version()
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(f"{stamp}T00:00:00+00:00")).days if stamp else None
        print(json.dumps({"generated_at": stamp, "age_days": age, "entries": len(catalog.load()["entries"])}))
        return 0 if age is not None and age <= MAX_AGE_DAYS else 1
    data = build()
    catalog.CATALOG_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(data['entries'])} entries written to {catalog.CATALOG_FILE}")
    return 0


if __name__ == "__main__":
    import textio  # a sibling file; imported here so the module also loads on its own

    textio.utf8_stdout()
    sys.exit(main())
