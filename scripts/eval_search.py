#!/usr/bin/env python3
"""Measure the search (``search_github.py``) against recorded GitHub answers: precision@5, with no API calls.

Data, in ``tests/data/search_eval/``:

* ``prompts.jsonl``: ``{"id", "text", "lang", "origin", "split", "queries", "tech"}``. ``split`` is ``dev`` (for
  tuning) or ``holdout`` (only for the final number: ``--details`` refuses to list it). ``queries`` and ``tech`` are
  what Claude wrote for the request when following the skill's instructions, written without seeing any results.
* ``responses.json.gz``: the GitHub answers, recorded once (``recorded_at``) and replayed: ``{"queries": {key: [names]},
  "repos": {name: payload}, "by_prompt": {id: [keys]}}``. A query that was never recorded answers nothing. Since
  0.7.0 it keeps only the queries the current search makes and the repositories they or the labels name.
* ``rerank_picks.json`` (since 0.7.0): ``{id: [names]}``, what Claude chose from the first 20 candidates when
  following the skill's step 4, recorded once (see ``docs/evals.md``). ``--picks`` measures them as mode ``rerank``.
* The offline candidate index ``data/index.jsonl`` is searched too (``--no-index`` leaves it out).
* ``labels.json``: ``{prompt id: {result id: 0, 1 or 2}}``, marked by hand from the name, description and topics
  only: 2 made for this task, 1 useful for it, 0 not useful. A result counts as acceptable with 1 or 2.

Two modes: ``task`` runs the search with the request only (``--task``), as when Claude passes nothing else;
``claude`` adds Claude's ``--query`` phrases and ``--tech``, as the skill asks.

precision@5 of one request = acceptable results among the first five / max(results shown, min(5, acceptable results
known for that request)). Showing fewer results does not help when more acceptable ones exist, and showing nothing is
right (1.0) only when no acceptable result is known. Unlabeled results count as not acceptable and are reported.

    python3 scripts/eval_search.py                          table: dev and holdout, both modes
    python3 scripts/eval_search.py --split holdout --mode claude --min 0.7    (CI)
    python3 scripts/eval_search.py --impl /path/to/old/search_github.py      measure another version
    python3 scripts/eval_search.py --split dev --details                     per-request results (dev only)
    python3 scripts/eval_search.py --record                                   record missing answers (network)
    python3 scripts/eval_search.py --split holdout --picks tests/data/search_eval/rerank_picks.json   (with Claude)
    python3 scripts/eval_search.py --export-pools pools.json     the first 20 candidates per request, without labels

Python 3.10+, standard library only.
"""

from __future__ import annotations

import argparse
import contextlib
import gzip
import importlib.util
import io
import json
import os
import sys
import tempfile
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "tests" / "data" / "search_eval"
K = 5
POOL = 20  # candidates Claude reranks in the session (``--brief`` output of the search)
MODES = ("task", "claude")
EXTRA_ARGS: list[str] = []  # passed to every search (``--no-catalog`` in tests)


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_responses(folder: Path) -> dict:
    """``responses.json.gz`` (shipped, compressed) or ``responses.json``."""
    packed = folder / "responses.json.gz"
    if packed.exists():
        return json.loads(gzip.decompress(packed.read_bytes()).decode("utf-8"))
    return json.loads((folder / "responses.json").read_text(encoding="utf-8"))


def save_responses(folder: Path, responses: dict) -> Path:
    """Compressed, with a fixed timestamp so the same data gives the same bytes."""
    path = folder / "responses.json.gz"
    raw = json.dumps(responses, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    path.write_bytes(gzip.compress(raw, compresslevel=9, mtime=0))
    (folder / "responses.json").unlink(missing_ok=True)
    return path


def load_data(folder: Path = DATA) -> tuple[list[dict], dict, dict]:
    prompts = load_jsonl(folder / "prompts.jsonl")
    responses = load_responses(folder)
    labels_file = folder / "labels.json"
    labels = json.loads(labels_file.read_text(encoding="utf-8")) if labels_file.exists() else {}
    return prompts, responses, labels


def response_key(url: str) -> str:
    params = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
    sort = params.get("sort")
    return f"{sort}|{params.get('q', '')}" if sort else params.get("q", "")


class Replay:
    """A ``fetch`` that answers from ``responses``; with ``live`` it asks GitHub for what is missing and stores it."""

    def __init__(self, responses: dict, live=None, pause: float = 2.2, prompt_id: str | None = None):
        self.responses = responses
        self.live = live
        self.pause = pause
        self.prompt_id = prompt_id
        self.missing: list[str] = []
        self.recorded = 0

    def __call__(self, url: str, headers: dict, timeout: float) -> tuple[dict, dict]:
        key = response_key(url)
        queries = self.responses.setdefault("queries", {})
        if key not in queries and self.live is not None:
            time.sleep(self.pause)
            data, _ = self.live(url, headers, timeout)
            repos = self.responses.setdefault("repos", {})
            names = []
            for item in data.get("items", []):
                name = item.get("full_name")
                if name:
                    names.append(name)
                    repos.setdefault(name, trim(item))
            queries[key] = names
            self.recorded += 1
        if self.prompt_id is not None:
            keys = self.responses.setdefault("by_prompt", {}).setdefault(self.prompt_id, [])
            if key not in keys:
                keys.append(key)
        if key not in queries:
            self.missing.append(key)
            return {"items": []}, {}
        repos = self.responses.get("repos", {})
        return {"items": [repos[n] for n in queries[key] if n in repos]}, {}


def trim(item: dict) -> dict:
    """Only the fields the search reads, to keep the recordings small."""
    license_info = item.get("license") or {}
    owner = item.get("owner") or {}
    return {
        "full_name": item.get("full_name"),
        "name": item.get("name"),
        "html_url": item.get("html_url"),
        "description": item.get("description"),
        "stargazers_count": item.get("stargazers_count", 0),
        "forks_count": item.get("forks_count", 0),
        "open_issues_count": item.get("open_issues_count", 0),
        "license": {"spdx_id": license_info.get("spdx_id")} if license_info else None,
        "topics": item.get("topics") or [],
        "owner": {"login": owner.get("login"), "type": owner.get("type")},
        "created_at": item.get("created_at"),
        "pushed_at": item.get("pushed_at"),
        "archived": bool(item.get("archived")),
        "fork": bool(item.get("fork")),
    }


def load_impl(path: Path | None) -> ModuleType:
    """``search_github`` of this checkout, or of another copy (its folder must hold its sibling modules)."""
    path = (path or ROOT / "scripts" / "search_github.py").resolve()
    siblings = {p.stem for p in path.parent.glob("*.py")}
    saved = {name: sys.modules.pop(name) for name in list(sys.modules) if name in siblings}  # use its own siblings
    sys.path.insert(0, str(path.parent))
    try:
        spec = importlib.util.spec_from_file_location(f"search_under_test_{abs(hash(path))}", path)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(path.parent))
        for name in siblings:
            sys.modules.pop(name, None)
        sys.modules.update(saved)
    return module


def fixed_datetime(moment: datetime) -> type:
    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ANN001 - same signature as datetime.now
            return moment if tz else moment.replace(tzinfo=None)

    return Fixed


def argv_for(prompt: dict, mode: str, impl: ModuleType, limit: int = K) -> list[str]:
    argv = ["--task", prompt["text"], "--limit", str(limit), "--no-cache", *EXTRA_ARGS]
    if mode == "claude":
        queries = prompt.get("queries") or []
        if "--query" in impl.build_parser().format_help():  # 0.6.0 and later
            for query in queries:
                argv += ["--query", query]
            if prompt.get("tech"):
                argv += ["--tech", ",".join(prompt["tech"])]
        elif queries:  # older versions took one English query as the first argument
            argv = [queries[0]] + argv
    return argv


def run_one(impl: ModuleType, prompt: dict, mode: str, fetch: Replay, now: datetime, limit: int = K) -> dict:
    """The search's JSON for one request (``{"results": []}`` if it exits with an error, as 0.5.0 did)."""
    out = io.StringIO()
    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch.object(impl, "default_fetch", fetch))
        stack.enter_context(mock.patch.object(impl, "http_get_json", fetch))
        stack.enter_context(mock.patch.object(impl, "datetime", fixed_datetime(now)))
        stack.enter_context(contextlib.redirect_stdout(out))
        stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
        try:
            impl.main(argv_for(prompt, mode, impl, limit))
        except SystemExit:
            return {"results": [], "exit": "usage error"}
    return json.loads(out.getvalue())


def offerable(responses: dict, now: datetime, minimum: str = "emerging") -> set[str]:
    """Recorded repositories and index entries the default trust policy lets the search show (catalog entries, named
    ``marketplace:plugin``, always pass)."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import index  # noqa: PLC0415
    import reputation  # noqa: PLC0415  (the current version: the policy is the yardstick, not the code under test)

    repos = dict(responses.get("repos", {}))
    for entry in index.load()["entries"]:
        repos.setdefault(entry["id"], index.as_repo(entry))
    allowed = set()
    for name, repo in repos.items():
        trust, _ = reputation.trust_level(
            repo.get("stargazers_count"),
            repo.get("pushed_at"),
            repo.get("archived"),
            (repo.get("license") or {}).get("spdx_id"),
            official=reputation.is_official(name.split(":")[0]),
            now=now,
        )
        if reputation.meets_minimum(trust, minimum):
            allowed.add(name)
    return allowed


def is_catalog(name: str) -> bool:
    """``claude-plugins-official:render`` (catalog) but not ``owner/repo:plugin`` (an index marketplace entry)."""
    return ":" in name and "/" not in name.split(":")[0]


def precision(shown: list[str], labels: dict, allowed: set[str] | None = None) -> tuple[float, int, list[str]]:
    """precision@5 as defined above, the number of acceptable results shown, and the unlabeled ones.

    ``allowed``: the results the trust policy lets through (``None`` = all). An acceptable result the policy hides
    (a 3-star repository) cannot be asked of the ranking, so it does not count as a known acceptable result."""
    top = shown[:K]
    hits = sum(1 for name in top if labels.get(name, 0) >= 1)
    known = sum(1 for name, value in labels.items() if value >= 1 and (allowed is None or is_catalog(name) or name in allowed))
    denominator = max(len(top), min(K, known))
    unlabeled = [name for name in top if name not in labels]
    return (1.0 if denominator == 0 else hits / denominator), hits, unlabeled


def evaluate(
    impl: ModuleType,
    prompts: list[dict],
    responses: dict,
    labels: dict,
    modes: tuple[str, ...],
    record=None,
    picks: dict | None = None,
    pool_size: int = K,
) -> dict:
    """One row per request and mode. With ``picks`` (``{request id: [names]}``, what Claude chose from the pool in
    the session), also a ``rerank`` row per request: the picks are what is shown, and ``stale`` lists the picks
    that are not in the current ``claude`` pool (recorded against another ranking)."""
    now = datetime.fromisoformat(responses.get("now") or "2026-12-16T00:00:00+00:00")
    allowed = offerable(responses, now)
    rows = []
    missing: set[str] = set()
    with tempfile.TemporaryDirectory() as journal_dir:
        env = {"CT_JOURNAL_DIR": journal_dir}
        if record is None:
            env["CT_NO_GH"] = "1"  # replaying: nothing may reach the network
        with mock.patch.dict(os.environ, env):
            os.environ.pop("CT_MIN_TRUST", None)
            os.environ.pop("GITHUB_TOKEN", None)
            for prompt in prompts:
                claude_pool: set[str] = set()
                for mode in modes:
                    fetch = Replay(responses, live=record, prompt_id=str(prompt["id"]))
                    payload = run_one(impl, prompt, mode, fetch, now, max(K, pool_size))
                    missing.update(fetch.missing)
                    shown = [r.get("full_name") for r in payload.get("results", []) if r.get("full_name")]
                    mine = labels.get(str(prompt["id"]), {})
                    value, hits, unlabeled = precision(shown, mine, allowed)
                    reachable = any(v >= 1 and (is_catalog(n) or n in allowed) for n, v in mine.items())
                    if mode == "claude":
                        claude_pool = set(shown[:POOL])
                    rows.append(
                        {
                            "id": prompt["id"],
                            "split": prompt["split"],
                            "origin": prompt.get("origin"),
                            "mode": mode,
                            "p_at_5": round(value, 3),
                            "hits": hits,
                            "reachable": reachable,
                            "shown": shown[:K],
                            "unlabeled": unlabeled,
                            "pool": [
                                impl.brief_result(r, n) if hasattr(impl, "brief_result") else brief(r)
                                for n, r in enumerate(payload.get("results", [])[: max(K, pool_size)], 1)
                            ],
                        }
                    )
                if picks is not None and str(prompt["id"]) in picks:
                    chosen = [str(n) for n in picks[str(prompt["id"])]][:K]
                    mine = labels.get(str(prompt["id"]), {})
                    value, hits, unlabeled = precision(chosen, mine, allowed)
                    rows.append(
                        {
                            "id": prompt["id"],
                            "split": prompt["split"],
                            "origin": prompt.get("origin"),
                            "mode": "rerank",
                            "p_at_5": round(value, 3),
                            "hits": hits,
                            "reachable": any(v >= 1 and (is_catalog(n) or n in allowed) for n, v in mine.items()),
                            "shown": chosen,
                            "unlabeled": unlabeled,
                            "stale": [n for n in chosen if n not in claude_pool],
                            "pool": [],
                        }
                    )
    return {"rows": rows, "missing_queries": sorted(missing)}


def brief(result: dict) -> dict:
    """What Claude sees of a candidate when it reranks: name, kind, description, topics, stars, trust."""
    return {
        "full_name": result.get("full_name"),
        "kind": result.get("kind") or ("plugin" if result.get("source") == "catalog" else None),
        "description": (result.get("description") or "")[:200],
        "topics": (result.get("topics") or [])[:6],
        "stars": result.get("stars"),
        "trust": result.get("trust"),
        "source": result.get("source"),
    }


def summary(rows: list[dict]) -> dict:
    """Per split and mode: mean precision@5, and useful@5 = share of requests with at least one acceptable result in
    the first five, among the requests where the trust policy lets at least one acceptable result through."""
    table: dict[str, dict] = {}
    for row in rows:
        for split in (row["split"], "all"):
            cell = table.setdefault(f"{split}/{row['mode']}", {"n": 0, "sum": 0.0, "unlabeled": 0, "reach": 0, "hit": 0})
            cell["n"] += 1
            cell["sum"] += row["p_at_5"]
            cell["unlabeled"] += len(row["unlabeled"])
            if row["reachable"]:
                cell["reach"] += 1
                cell["hit"] += row["hits"] > 0
    return {
        key: {
            "n": c["n"],
            "p_at_5": round(c["sum"] / c["n"], 3),
            "useful_at_5": round(c["hit"] / c["reach"], 3) if c["reach"] else None,
            "unlabeled": c["unlabeled"],
        }
        for key, c in table.items()
    }


def wide_queries(impl: ModuleType, prompt: dict, mode: str) -> list[str]:
    """For recording: besides the queries the search makes, the first phrase without suffix (for later tuning)."""
    explicit = list(prompt.get("queries") or []) if mode == "claude" else []
    cats = [c for c in impl.classify.categorize(prompt["text"]) if c != "other"]
    phrases, _ = impl.search_phrases(explicit, prompt.get("tech") if mode == "claude" else None, prompt["text"], cats)
    return impl.build_queries([p["text"] for p in phrases[:1]], None, ("",))


def record(impl: ModuleType, prompts: list[dict], responses: dict, wide: bool) -> int:
    """Ask GitHub for every query the search (and, with ``wide``, its variants) needs that is not recorded yet."""
    live = impl.default_fetch
    before = len(responses.get("queries", {}))
    evaluate(impl, prompts, responses, {}, MODES, record=live)
    if wide and hasattr(impl, "search_phrases"):
        for prompt in prompts:
            fetch = Replay(responses, live=live, prompt_id=str(prompt["id"]))
            for mode in MODES:
                for q in wide_queries(impl, prompt, mode):
                    fetch(f"{impl.API_URL}?{urllib.parse.urlencode({'q': q, 'per_page': 20})}", {}, 15.0)
    responses.setdefault("recorded_at", datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    responses.setdefault("now", datetime.now(timezone.utc).replace(microsecond=0).isoformat())
    return len(responses.get("queries", {})) - before


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="eval_search.py", description=__doc__.splitlines()[0])
    parser.add_argument("--split", choices=("dev", "holdout", "all"), default="all")
    parser.add_argument("--mode", choices=(*MODES, "both"), default="both")
    parser.add_argument("--impl", type=Path, help="another search_github.py to measure (e.g. an older release)")
    parser.add_argument("--data", type=Path, default=DATA, help="folder with prompts.jsonl, responses.json, labels.json")
    parser.add_argument("--min", type=float, help="exit 1 if precision@5 of the chosen split and mode is lower")
    parser.add_argument("--details", action="store_true", help="per-request results (refused for the holdout split)")
    parser.add_argument("--json", action="store_true", help="print everything as JSON")
    parser.add_argument("--no-catalog", action="store_true", help="leave out the curated catalog")
    parser.add_argument("--no-index", action="store_true", help="leave out the offline candidate index")
    parser.add_argument("--index", type=Path, help="another candidate index file (default: data/index.jsonl)")
    parser.add_argument(
        "--picks", type=Path, help="JSON {request id: [names]}: what Claude picked from the pool; adds the 'rerank' mode"
    )
    parser.add_argument(
        "--export-pools",
        type=Path,
        metavar="FILE",
        help=f"write the first {POOL} candidates per request and mode (no labels) for labeling or reranking",
    )
    parser.add_argument("--record", action="store_true", help="ask GitHub for missing answers and save them")
    parser.add_argument("--wide", action="store_true", help="with --record: also record query variants")
    args = parser.parse_args(argv)
    if args.details and args.split != "dev":
        parser.error("--details only for --split dev: the holdout split must not be used for tuning")

    EXTRA_ARGS[:] = (["--no-catalog"] if args.no_catalog else []) + (["--no-index"] if args.no_index else [])
    if args.index:
        os.environ["CT_INDEX_FILE"] = str(args.index.resolve())
    prompts, responses, labels = load_data(args.data)
    impl = load_impl(args.impl)
    if args.record:
        added = record(impl, prompts, responses, args.wide)
        save_responses(args.data, responses)
        print(f"recorded {added} new queries")
        return 0

    chosen = [p for p in prompts if args.split == "all" or p["split"] == args.split]
    modes = MODES if args.mode == "both" else (args.mode,)
    picks = json.loads(args.picks.read_text(encoding="utf-8")) if args.picks else None
    if picks is not None and "claude" not in modes:
        modes = ("claude", *modes)  # the picks are checked against the claude pool
    pool_size = POOL if args.export_pools or picks is not None else K
    result = evaluate(impl, chosen, responses, labels, modes, picks=picks, pool_size=pool_size)
    if args.export_pools:
        texts = {p["id"]: p["text"] for p in chosen}
        pools = [
            {"id": r["id"], "mode": r["mode"], "request": texts[r["id"]], "candidates": r["pool"]}
            for r in result["rows"]
            if r["pool"]
        ]
        args.export_pools.write_text(json.dumps(pools, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    table = summary(result["rows"])
    if args.json:
        print(json.dumps({"summary": table, **result}, ensure_ascii=False, indent=1))
    else:
        print(f"{'split/mode':<16} {'n':>4} {'p@5':>6} {'useful@5':>9} {'unlabeled':>9}")
        for key in sorted(table):
            cell = table[key]
            useful = "-" if cell["useful_at_5"] is None else f"{cell['useful_at_5']:.3f}"
            print(f"{key:<16} {cell['n']:>4} {cell['p_at_5']:>6.3f} {useful:>9} {cell['unlabeled']:>9}")
        if result["missing_queries"]:
            print(f"\n{len(result['missing_queries'])} queries were never recorded (they answered nothing).")
        if args.details:
            for row in result["rows"]:
                print(f"\n#{row['id']} [{row['mode']}] p@5={row['p_at_5']}")
                for name in row["shown"]:
                    print(f"   {labels.get(str(row['id']), {}).get(name, '?')}  {name}")
    stale = sorted({n for r in result["rows"] for n in r.get("stale", [])})
    if args.min is not None:
        if stale:
            print(f"FAIL: {len(stale)} recorded picks are not in the current pool; record the picks again")
            return 1
        if picks is not None:
            modes = ("rerank",)
        key = f"{args.split}/{modes[0]}" if len(modes) == 1 else None
        values = [table[f"{args.split}/{m}"]["p_at_5"] for m in modes] if key is None else [table[key]["p_at_5"]]
        if min(values) < args.min:
            print(f"FAIL: precision@5 {min(values):.3f} is below {args.min}")
            return 1
    return 0


if __name__ == "__main__":
    import textio  # a sibling file; imported here so the module also loads on its own

    textio.utf8_stdout()
    sys.exit(main())
