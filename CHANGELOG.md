# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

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
