# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [0.5.0] - 2026-12-15

Fixes the findings of an independent review, adds five task categories and makes the documentation shorter. Everything
only **adds** fields: `schema_version` stays 1 and no JSON field was renamed or removed.

### Fixed
- **The budget was not a hard limit.** `budget_usd` was compared only with the up-front estimate, so real spending could
  pass it (an offer of $0.50 spent $0.60 with the simulated Claude). Now, before each run, `compare.py` adds what was
  already spent (an unknown cost counts as the per-run cap) to the cap of the next run and stops with a warning in
  `results.json` if the total could pass the budget. The per-run cap never exceeds the whole budget. Two tests.
- The journal stores redacted text, and the marker `[EMAIL]` (or `[REDACTED_KEY]`...) was classified as the `email`
  category. Markers are now dropped before classifying.
- Candidates dropped by the trust check before the scan were stored with `risk: "none"` and `kind: ""`, which read as
  "scanned and clean". They now have `risk`, `score` and `kind` as `null` and a new `scanned: false`.
- GitHub search ranked by popularity only (a PDF request put SEO repositories in the top five). The score now
  multiplies in a `relevance` (name, description and topics against your English query, the category terms and the
  words and word pairs of the request itself), and results below `--min-relevance` (0.3) are hidden
  (`hidden_by_relevance`).
- `scan_skill.py` false positives: findings of the rules "instruction injection" and "dangerous command" inside README,
  CHANGELOG, `docs/`, `examples/` and `tests/` are lowered to `low`; a code-review sentence such as "retry logic that
  gives up without informing the user" is `medium`, not `high`. An official candidate flagged `high` now says it is
  probably a false positive.
- Unclosed `HTTPError` objects in the tests raised `ResourceWarning`.

### Added
- Five task categories (20 in total): `mobile`, `ai-llm`, `media`, `translation` and `user-research` (usability tests,
  personas, simulated users: "simular usuarios con agentes para probar mi herramienta" used to be classified as
  debugging and testing). 73 invented requests added to `tests/data/prompts_eval.jsonl` (598 in total). Test split
  macro F1: 0.944.
- `search_github.py` uses `gh api` when the GitHub CLI is logged in (30 searches a minute) and runs at most four
  queries instead of seven, so the unauthenticated limit of 10 a minute is not hit by the second search.
- `evals/`: ten activation cases for `claude plugin eval` (six where the skill should fire, four where it should not).
- `.claude-plugin/icon.png`, `SECURITY.md`, `CONTRIBUTING.md`, issue and pull request templates, Dependabot, ruff
  (`pyproject.toml`), `docs/glossary.md`.
- CI: Ubuntu, macOS and Windows with Python 3.10 to 3.14, actions pinned by commit SHA, ruff, the classifier check, and
  a check that `.gitignore` cannot hide a file under `tests/` (what broke 0.4.0).
- GitHub releases for v0.4.1 and v0.5.0.

### Changed
- `skills/critical-thinking/SKILL.md` went from 202 to about 60 lines of plain steps; the heavy parts moved to
  `skills/critical-thinking/references/`. Step numbers changed (the measured test is step 6, recommend is step 7).
- The README is 77 lines (it was 340): what it does, the report, install, a real example, FAQ, links. The long text is
  in `docs/reference.md` and `docs/reference.es.md`.
- `compare.py` (845 lines) is split: everything about storing results moved to `scripts/compare_results.py`
  (re-exported from `compare.py`).
- Wording for users says "test" where it said "trial" (the JSON names are unchanged).

## [0.4.1] - 2026-12-15

### Fixed
- The evaluation dataset `tests/data/prompts_eval.jsonl` was missing from the 0.4.0 commit and tag (the `*.jsonl`
  ignore rule hid it), so CI failed on the classifier tests. It is tracked now, with an exception in `.gitignore`.
  No code changed; use 0.4.1 rather than the 0.4.0 tag.

## [0.4.0] note

The 0.4.0 release came out **incomplete**: its commit lacked the evaluation dataset, so CI was red and the classifier
tests failed. Its Git tag points at that commit and cannot be moved (published tags are never rewritten); use 0.4.1 or
later. The notes of 0.4.0 below describe what it was meant to contain.

## [0.4.0] - 2026-12-15

Better task detection and a trust check on everything that gets offered. Everything here only **adds** fields, files
and commands: `schema_version` stays 1 and records written by older versions still read and display fine.

### Added
- `scripts/classify.py`: the task classifier, rewritten. It lower-cases and strips accents (`diseño` = `diseno`), matches
  word stems (`prueb*`), two-word phrases (`base de datos`, `pull request`), gives each rule a weight (one strong word,
  or two weak ones, to fire) and has exclusion lists for traps (`prueba esta idea` is not testing, `la página 3 del PDF`
  is not front-end). Spanish, English, spanglish, typos and very short requests (`ya jala?`) are covered.
  `journal.categorize` now calls it, so old journal entries are re-read with the better rules.
- Four new categories: `documents` (PDF, Word, Excel, slides), `email`, `marketing-copy` and `scraping`.
- Each category has English search terms (`classify.SEARCH_TERMS`), because repositories are in English. `journal.py
  classify "<request>"` prints the categories and the terms; `gaps` in the profile summary carry `search_terms`.
- `tests/data/prompts_eval.jsonl`: 525 invented requests with their correct categories, split 60 % dev / 40 % test with
  a fixed seed (20261215), and `scripts/eval_categorize.py` (precision, recall and F1 per category, macro average,
  `--json`, `--split`, `--errors` for dev only, `--journal` to measure an older `journal.py`).
  Test split, macro F1: 0.430 (0.3.1) to 0.934.
- `scripts/reputation.py`: stars, forks, last push, archived, license, owner type, creation date and open issues of a
  GitHub repository, from `gh api` when the GitHub CLI is logged in and from the public API (no token) otherwise;
  5 second limit, 24 hour cache in `~/.critical-thinking/cache/`, `unknown` instead of an error when offline, rate
  limited (403/429) or the answer is broken. A `trust` level: `official` (official Anthropic marketplace or
  `anthropics/*`), `established` (100+ stars, pushed in the last 12 months, not archived, licensed), `emerging` (20 to
  99 stars and active), `unknown` (under 20 stars or no data) and `stale` (archived or no push for 18 months).
  The thresholds are constants at the top of the file.
- `search_github.py`: `--task "<request>"` and `--category` search with the category's English terms (the query becomes
  optional), every result has `trust` and `trust_reason`, `--min-trust` hides weaker results (default `emerging`,
  `hidden_by_trust` says how many), and answers are cached for 24 hours (`--refresh`, `--no-cache`).
- Offers: every candidate carries `stars`, `pushed_at`, `license`, `owner_type` and `trust` (plus `repo`, `installed` and
  `trust_reason`). `unknown` and `stale` candidates are not offered: they go to `excluded` with the reason, unless they
  are already installed (`"installed": true`) or official. `offer.py create --min-trust`, `CT_MIN_TRUST` and
  `"min_trust"` in `~/.critical-thinking/config.json` change the bar. The offer message shows the stars: "Found X
  (★ 1.2k, updated 2 weeks ago, MIT) for this." `report.py --json` carries the same fields and a `trust_policy` block.
- Recommendations (`journal.py log-recommendation`) accept the optional `stars`, `pushed_at`, `license`, `owner_type`
  and `trust`.
- The skill tells Claude to search with the detected category and its terms, to state stars, last update and trust for
  every option and not to recommend `unknown` or `stale` ones unless the user asks.
- Tests: 289 in total, including the classifier, the evaluation thresholds, the reputation logic with simulated network
  failures, and an optional live check against three public repositories (skipped without internet).

### Changed
- `search_github.py` hides results below `emerging` by default (use `--min-trust stale` for the old behaviour).
- The `no candidate left` error of `offer.py create` (exit 4) now also covers the trust check.

## [0.3.1] - 2026-12-15

### Fixed
- `~/.critical-thinking` is now created with mode 700 whatever the umask (before, a first run left it at 755 while
  its subfolders were 700). A folder that already exists with looser permissions is left unchanged and a single
  warning goes to stderr.
- `offer.py run ID --yes` accepts `--budget-per-run`, like `compare.py`, and passes it to `--max-budget-usd`.

## [0.3.0] - 2026-12-15

Offers and visible results. Everything here only **adds** fields, files and commands: `schema_version` stays 1.

### Added
- `scripts/offer.py`: comparison offers. `create` (JSON on stdin) builds a ready-to-run `trial.json` (3 runs, `haiku`
  by default) in `~/.critical-thinking/offers/<id>/` from the current task, the baseline and up to 3 scanned
  candidates (high-risk ones never enter), appends a `"type":"offer"` record to `offers.jsonl` and prints "Found X
  for this. Want to see the difference? It costs about $Y". `list`, `show`, `dismiss` and `run <id> [--yes]`
  (without `--yes` it only prints the estimate). Statuses: `pending`, `running`, `done`, `dismissed`, `failed`.
- `compare.py` stores what each option produced, per run, under the results folder: the diff against the start
  (`runs/<option>/<run>/diff.patch`, 200 KB cap, marked truncated), the list of changed files and the tests that
  passed and failed. Design trials (`"kind": "design"` with an `entry` such as `index.html`) also keep a copy of the
  html, css, svg and image files the run produced in `artifacts/<option>/<run>/` (size caps; nothing executable).
  All paths in `results.json` are relative and validated against `..` and symbolic links (`scripts/safepath.py`).
- `compare.py` writes `progress.json` while it runs (option, run, state, elapsed time and accumulated cost) and
  updates the status of the offer it came from.
- `report.py` adds `offers` and, in each comparison, `results_path` and `progress_path`.
- `report_html.py` adds the section "What each option produced": diff, files and tests per option and, for design
  tasks, the page in an `<iframe sandbox>` without scripts, with a restrictive CSP.
- The `critical-thinking` skill and `/ct` create an offer when they recommend something and never run it without a yes.

### Fixed
- Temporary run folders are named after a safe version of the option name.

## [0.2.0] - 2026-12-14

Comparison mode: measure what a candidate changes against using nothing.

### Added
- `scripts/compare.py`: runs a small trial (`trial.json`) of baseline versus candidate skills or plugins in
  isolated temporary copies of a seed project, with `claude -p` limited to Read, Edit, Write, Skill and Bash
  restricted to the verification command. Records success, duration, cost and tokens, files and lines changed
  and the diff. Every candidate is scanned first and high-risk ones are never run. Nothing runs without
  `--yes`; without it the script prints the estimate and exits with code 3. The Claude command can be replaced
  with `CT_CLAUDE_BIN` for tests.
- `scripts/stats.py`: Wilson intervals for success rates, bootstrap intervals (fixed seed) for duration and
  cost and for differences against the baseline, Fisher exact test, an estimate of the runs needed to detect the
  observed difference, and honest verdicts ("clear improvement", "worse", "not enough evidence").
- `scripts/report_html.py`: one self-contained HTML report (no JavaScript, no external resources, light and dark
  themes) with hand-made SVG charts, a verdict table, side-by-side diffs and a closing recommendation line.
  English and Spanish.
- Optional step 5 in the `critical-thinking` skill ("Compare against doing nothing") and the `/ct <task>` command
  that runs the whole flow in one go, asking permission before spending anything.
- `report.py --json` now includes the latest `comparisons`; recommendation options accept an optional
  `evidence` field. New document kinds `comparison-result` and `comparison-estimate`, documented in
  `docs/integration.md` (all `schema_version` 1; existing fields are unchanged).
- `examples/utils-fix`: a real trial (haiku, 2 runs per arm, about $0.02 in total) with its report and
  screenshots.

### Changed
- Skill steps after the safety check are renumbered (compare is 5, recommend is 6, create is 7).
- CI also scans `examples/` with `scan_skill.py`.

## [0.1.0] - 2026-12-14

First public version.

### Added
- Claude Code plugin and single-plugin marketplace manifests.
- `critical-thinking` skill: summarize the task, check what is installed, search the open skills
  registry, plugin marketplaces and GitHub, vet candidates, recommend up to three options or
  propose a new skill.
- `ct-profile` skill: shows what the local journal has learned (task types, skills, gaps, suggestions).
- Hooks (`UserPromptSubmit`, `PostToolUse` on `Skill`) that write a local, secret-scrubbed journal in
  `~/.critical-thinking/`. Disable with `CT_JOURNAL=off`.
- `scripts/journal.py`: `log-prompt`, `log-skill`, `log-recommendation`, `summary`, `export`
  (versioned JSON, `schema_version` 1).
- `scripts/search_github.py`: GitHub repository search ranked by stars, recent activity and growth.
- `scripts/scan_skill.py`: static scanner for invisible Unicode, remote-execution one-liners, hidden
  payloads, dynamic execution, data exfiltration, credential reads, hook network calls and
  instruction-injection phrases.
- `scripts/report.py`: one JSON document with profile, latest recommendations and latest scans.
- Unit tests (standard library `unittest`) and a GitHub Actions workflow for Python 3.10 to 3.12.
