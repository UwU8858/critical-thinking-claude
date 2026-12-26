# Integration guide

Everything this plugin knows is stored as plain files on the user's machine, and every script prints
JSON. That makes it easy to read the data from another tool, such as a dashboard, a status bar or a
script. This page documents the stable parts.

## Where the data lives

| File | Written by | Content |
| --- | --- | --- |
| `~/.critical-thinking/journal.jsonl` | the hooks | one task note or skill use per line |
| `~/.critical-thinking/recommendations.jsonl` | the `critical-thinking` skill (`journal.py log-recommendation`) | one recommendation per line |
| `~/.critical-thinking/scans.jsonl` | `scan_skill.py --record` | one compact scan result per line |
| `~/.critical-thinking/comparisons.jsonl` | `compare.py` (since 0.2.0) | one compact trial summary per line, no diffs |
| `~/.critical-thinking/offers.jsonl` | `offer.py` (since 0.3.0) | event log of comparison offers: each change appends the whole record again, the last line per `id` wins |
| `~/.critical-thinking/cache/` | `reputation.py`, `search_github.py` (since 0.4.0) | 24 hour cache of GitHub answers (`repo-*.json`, `search-*.json`); safe to delete |
| `~/.critical-thinking/config.json` | `reputation.py --set-min-trust` (since 0.4.0) | optional settings: `{"min_trust": "emerging"}` |
| `~/.critical-thinking/offers/<id>/` | `offer.py`, `compare.py` (since 0.3.0) | `trial.json`, `seed/`, `candidates/` and, after a run, `results/` (see "Results folder") |

Set `CT_JOURNAL_DIR` to use another folder. Set `CT_JOURNAL=off` to stop all writing. Files are created
with owner-only permissions (`0700` folder, `0600` files).

## Commands

All commands are read-only unless noted (`compare.py` spends API credit and runs files on the machine: see below; `reputation.py` and `search_github.py` only write their 24 hour cache), use only the Python standard library and always print JSON.

```bash
python3 scripts/journal.py summary [--days N] [--top N]   # profile summary
python3 scripts/journal.py classify "request"              # task categories + English search terms (since 0.4.0)
python3 scripts/journal.py export [--anonymize] [--format json|jsonl] [--output FILE]
python3 scripts/report.py [--limit N] [--days N] [--top N] # profile + recommendations + scans
python3 scripts/scan_skill.py PATH [--record]              # --record appends to scans.jsonl
python3 scripts/search_github.py "query" [--limit N]       # calls the GitHub search API
python3 scripts/search_github.py --task "request" [--category C] [--min-trust L] [--refresh|--no-cache]  # since 0.4.0
python3 scripts/reputation.py owner/name [...] [--refresh] [--set-min-trust L]   # since 0.4.0; calls GitHub, cached 24 h
python3 scripts/eval_categorize.py [--split dev|test] [--json]   # classifier quality (reads tests/data only)
python3 scripts/compare.py TRIAL.json [--yes] [--out DIR]  # without --yes: prints the estimate, exit 3
python3 scripts/offer.py create [--model M] [--repetitions N] [--min-trust L]  # JSON on stdin; writes an offer, runs nothing
python3 scripts/offer.py list [--status S] | show ID | dismiss ID
python3 scripts/offer.py run ID [--yes]                    # without --yes: prints the estimate, exit 3
python3 scripts/stats.py RESULTS.json [--lang en|es]       # statistics of a result file
python3 scripts/report_html.py RESULTS.json -o report.html # self-contained HTML report
```

`--json` is accepted by `summary`, `export` and `report.py` for readability in scripts; output is JSON
either way.

## Versioning

Every document has a top-level `schema_version` (integer) and a `kind` string. Within a major
`schema_version`, fields are only added, never removed or retyped. Consumers should ignore unknown
fields and refuse (or warn on) a higher `schema_version` than they know. The current version is **1**.

| `kind` | Produced by |
| --- | --- |
| `critical-thinking-report` | `report.py` |
| `journal-summary` | `journal.py summary` (also embedded as `profile` in the report) |
| `journal-export` | `journal.py export` (JSON format) |
| `skill-scan` | `scan_skill.py` |
| `github-search` | `search_github.py` |
| `comparison-estimate` | `compare.py` without `--yes` (since 0.2.0) |
| `comparison-result` | `results.json` written by `compare.py` (since 0.2.0) |
| `comparison-progress` | `progress.json` written by `compare.py` while it runs (since 0.3.0) |
| `comparison-offer` | printed by `offer.py create` (since 0.3.0); the record itself is the `offer` object |
| `offer-list` | `offer.py list` (since 0.3.0) |

Lines in the `.jsonl` files carry `"v": 1` and a `"type"` (`prompt`, `skill`, `recommendation`, `scan`,
`comparison`, `offer`).

**Paths.** Every stored path is a string. A path that does not start with `/` or `~` is relative to the data folder
(`data_dir`, usually `~/.critical-thinking`); paths inside `results.json` are relative to the folder that holds
`results.json`. A consumer must resolve them under that folder and reject anything that leaves it (`..`, absolute
paths, symbolic links): `compare.py` and `report_html.py` do the same.

Version 0.3.0 also only **added** things (the `offers` key and the comparison fields `results_path`,
`progress_path`, `offer_id` and `task_kind`, the per-run `outputs`, `progress.json`, `offers.jsonl` and
`offer.py`), so `schema_version` stays **1**.

Version 0.2.0 only **added** things (the `comparisons` key of the report, the `evidence` option field and the two
new kinds), so `schema_version` stays **1**.

## `critical-thinking-report`

Example with invented data (lists shortened):

```json
{
  "schema_version": 1,
  "kind": "critical-thinking-report",
  "generated_at": "2026-12-14T23:16:00Z",
  "journal_enabled": true,
  "data_dir": "~/.critical-thinking",
  "profile": {
    "schema_version": 1,
    "kind": "journal-summary",
    "generated_at": "2026-12-14T23:16:00Z",
    "journal": "~/.critical-thinking/journal.jsonl",
    "window_days": null,
    "prompts": 5,
    "skill_uses": 1,
    "period": { "first": "2026-12-14T23:15:59Z", "last": "2026-12-14T23:16:00Z" },
    "projects": [{ "name": "demo-shop", "prompts": 5 }],
    "task_types": [
      { "category": "testing", "prompts": 3, "share": 0.6 },
      { "category": "frontend", "prompts": 1, "share": 0.2 }
    ],
    "top_skills": [{ "skill": "frontend-design", "uses": 1 }],
    "top_keywords": [{ "word": "tests", "count": 2 }],
    "gaps": [
      {
        "category": "testing",
        "prompts_without_skill": 3,
        "suggestion": "a testing skill that knows your test runner, fixtures and conventions"
      }
    ],
    "suggestions": [
      "Fewer than 10 prompts recorded so far: the profile will get sharper with use."
    ]
  },
  "recommendations": {
    "total": 1,
    "latest": [
      {
        "v": 1,
        "ts": "2026-12-14T23:16:00Z",
        "type": "recommendation",
        "project": "demo-shop",
        "task": "extract tables from PDF reports",
        "outcome": "reuse",
        "options": [
          {
            "name": "pdf-tables",
            "kind": "plugin",
            "source": "example-marketplace",
            "url": "https://github.com/example-org/pdf-tables",
            "signal": "1.2k stars, +40/week, pushed 3 days ago",
            "risk": "low",
            "why": "Covers table extraction and CSV output"
          }
        ]
      }
    ]
  },
  "scans": {
    "total": 1,
    "latest": [
      {
        "v": 1,
        "ts": "2026-12-14T23:16:00Z",
        "type": "scan",
        "target": "clean-skill",
        "risk": "none",
        "score": 0,
        "counts": { "high": 0, "medium": 0, "low": 0 },
        "files_scanned": 2,
        "top_findings": []
      }
    ]
  }
}
```

### Fields

| Field | Type | Notes |
| --- | --- | --- |
| `generated_at` | string | UTC, `YYYY-MM-DDTHH:MM:SSZ` |
| `journal_enabled` | boolean | `false` when `CT_JOURNAL=off` |
| `data_dir` | string | display path of the data folder; the home folder is shown as `~` |
| `profile` | object | the `journal-summary` document, see below |
| `recommendations.total` | integer | all recommendations ever stored |
| `recommendations.latest` | array | newest first, at most `--limit` |
| `scans.total` / `scans.latest` | integer / array | same convention |
| `comparisons.total` / `comparisons.latest` | integer / array | same convention; entries are described under "Comparison entries" (since 0.2.0) |
| `offers.total` / `offers.pending` / `offers.latest` | integer / integer / array | one record per offer (latest state), newest first, at most `--limit`; see "Offers" (since 0.3.0) |

### `journal-summary`

| Field | Type | Notes |
| --- | --- | --- |
| `window_days` | integer or null | the `--days` filter, if any |
| `prompts`, `skill_uses` | integer | counts inside the window |
| `period.first`, `period.last` | string or null | first and last entry timestamps |
| `projects[]` | `{name, prompts}` | project folder names only, never full paths |
| `task_types[]` | `{category, prompts, share}` | a prompt can belong to several categories; `other` is the fallback |
| `top_skills[]` | `{skill, uses}` | names as reported by Claude Code, for example `plugin:skill` |
| `top_keywords[]` | `{word, count}` | stop-words removed |
| `gaps[]` | `{category, prompts_without_skill, suggestion}` | categories with at least 3 prompts in sessions where no skill ran (this plugin's own skills do not count as coverage) |
| `suggestions[]` | string | human-readable hints |

Task categories: `testing`, `debugging`, `frontend`, `backend-api`, `data`, `devops`, `docs`, `refactor`,
`security`, `git`, `research`, `other`.

### Recommendation entries

| Field | Type | Notes |
| --- | --- | --- |
| `task` | string | one-line task, secret-scrubbed, at most 300 characters |
| `outcome` | `reuse` / `create` / `none` | `reuse`: an option fits; `create`: a new skill was proposed |
| `options[]` | array of up to 5 | `name`, `kind` (`skill`, `plugin`, `repository`), `source`, `url`, `signal`, `risk` (`none`, `low`, `medium`, `high`), `why`, and since 0.2.0 an optional `evidence` (one line with the result of a comparison trial, empty when none ran) |

### Scan entries (`scans.latest`)

A compact record, not the full scan: `target` (folder name), `risk` (`none`, `low`, `medium`, `high`),
`score` (0 to 100), `counts` per severity, `files_scanned` and up to five `top_findings`
(`rule`, `severity`, `file`, `line`). Code snippets are not stored. The full document printed by
`scan_skill.py` has the `skill-scan` kind and includes every finding with its snippet.

## Comparison mode (since 0.2.0)

### Comparison entries (`comparisons.latest`)

Compact summary saved by `compare.py` after a trial. Diffs and run output are not stored in the journal.

```json
{
  "v": 1,
  "ts": "2026-12-14T23:35:02Z",
  "type": "comparison",
  "name": "utils-fix: make four failing helper functions pass",
  "task": "The unit tests in this folder fail. Fix utils.py so that every test passes.",
  "model": "haiku",
  "repetitions": 2,
  "simulated": false,
  "arms": [
    { "name": "baseline", "kind": "baseline", "risk": "none", "runs": 2, "successes": 2,
      "success_rate": 1.0, "mean_cost_usd": 0.0039, "mean_duration_s": 11.4 },
    { "name": "test-first-fixer", "kind": "skill", "risk": "none", "runs": 2, "successes": 2,
      "success_rate": 1.0, "mean_cost_usd": 0.0043, "mean_duration_s": 12.5 }
  ],
  "verdicts": { "test-first-fixer": "insufficient" },
  "recommendation": "Recommendation: do not install anything for this task; ...",
  "report": "report.html",
  "task_kind": "code",
  "offer_id": null,
  "results_path": "offers/20261215-101500-a1b2c3/results/results.json",
  "progress_path": "offers/20261215-101500-a1b2c3/results/progress.json"
}
```

Since 0.3.0 each entry also has `task_kind` (`code` or `design`), `offer_id` (string or null), and `results_path` /
`progress_path` (see "Paths"; `null` in entries written before 0.3.0, and in `report.py` output they are always
present). Open `results_path` for the full detail of that comparison.

`verdicts` values: `clear_improvement`, `worse`, `insufficient`, `blocked` (high-risk candidate, not run),
`no_runs` or, since 0.7.2, `not_measured` (every run of that candidate or of the baseline ended in an error). `mean_*` are `null` when Claude did not report them. `simulated` is `true` for trials that used a
scripted stand-in instead of Claude.

### `comparison-estimate`

Printed by `compare.py` when `--yes` is missing (exit code 3), and also on stderr before a confirmed run.

```json
{
  "schema_version": 1,
  "kind": "comparison-estimate",
  "name": "utils-fix: make four failing helper functions pass",
  "model": "haiku",
  "repetitions": 2,
  "arms": [{ "name": "baseline", "kind": "baseline", "risk": "none", "blocked": false },
           { "name": "test-first-fixer", "kind": "skill", "risk": "none", "blocked": false }],
  "runs": 4,
  "approx_cost_per_run_usd": 0.02,
  "approx_total_usd": 0.08,
  "budget_usd": 1.0,
  "status": "needs-confirmation"
}
```

`runs` leaves out blocked arms. `status` is `needs-confirmation` or `over-budget` (exit code 5, when
`approx_total_usd` is above the trial's `budget_usd`).

### `comparison-result`

The `results.json` file. Example with invented data (one run per arm, diffs shortened):

```json
{
  "schema_version": 1,
  "kind": "comparison-result",
  "generated_at": "2026-12-14T23:35:02Z",
  "name": "utils-fix",
  "task": "Fix utils.py so that every test in test_utils.py passes.",
  "verify": "python3 -m unittest",
  "model": "haiku",
  "repetitions": 1,
  "simulated": false,
  "lang": "en",
  "warnings": [],
  "arms": [
    { "name": "baseline", "kind": "baseline", "folder": null, "risk": "none", "score": 0,
      "blocked": false, "block_reason": "",
      "runs": [{ "rep": 1, "success": false, "verify_exit": 1, "verify_tail": "FAILED (failures=4)",
                 "duration_s": 11.7, "api_duration_s": 10.9, "cost_usd": 0.0044,
                 "input_tokens": 52057, "output_tokens": 2309, "num_turns": 5,
                 "files_changed": 0, "lines_added": 0, "lines_removed": 0, "diff": "",
                 "claude_exit": 0, "error": null }] },
    { "name": "test-first-fixer", "kind": "skill", "folder": "test-first-fixer", "risk": "none", "score": 0,
      "blocked": false, "block_reason": "", "runs": [ "... same shape as above ..." ] }
  ],
  "analysis": {
    "method": { "success_rate": "Wilson score interval, 95 %", "duration_and_cost": "...", "difference": "...", "needed_n": "..." },
    "arms": { "baseline": { "name": "baseline", "kind": "baseline", "blocked": false, "n": 1, "successes": 0,
                            "rate": 0.0, "rate_ci": [0.0, 0.7935],
                            "duration": { "mean": 11.7, "low": 11.7, "high": 11.7 }, "cost": { "mean": 0.0044, "low": 0.0044, "high": 0.0044 } } },
    "comparisons": [{ "name": "test-first-fixer", "verdict": "insufficient", "label": "Not enough evidence",
                      "detail": "...", "need_n_text": "...", "p_value": 1.0, "rate_diff": 1.0, "need_n": 6,
                      "duration_diff": { "mean": 1.1, "low": 1.1, "high": 1.1 },
                      "cost_diff": null, "duration_change": 0.09, "cost_change": null }],
    "recommendation": { "action": "inconclusive", "candidate": "test-first-fixer", "strength": "weak",
                        "text": "Recommendation: no conclusion yet about test-first-fixer; in this test it went from 0/1 to 1/1 ..." }
  }
}
```

| Field | Type | Notes |
| --- | --- | --- |
| `arms[].kind` | `baseline` / `skill` / `plugin` | the first arm is always the baseline |
| `arms[].folder` | string or null | only the folder name of the candidate, never a full path |
| `arms[].risk`, `score` | string, integer | `scan_skill.py` result; `high` sets `blocked` and the arm has no runs |
| `runs[].success` | boolean | the verification command exited with 0 |
| `runs[].cost_usd`, `api_duration_s`, `num_turns`, `input_tokens`, `output_tokens` | number or null | as reported by `claude -p --output-format json`; `input_tokens` includes cache tokens |
| `runs[].duration_s` | number | wall-clock seconds for the Claude run |
| `runs[].diff` | string | unified diff of the project folder, at most 30 000 characters; local folder names are replaced by `<dir>` |
| `runs[].error` | string or null | timeout, crash or an error reported by Claude |
| `runs[].error_kind` | `limit` / `infrastructure` / null | since 0.7.2. `limit`: the run hit the time, turn or budget limit and counts as a failed attempt. `infrastructure`: Claude itself did not work (not logged in, API error, crash); the run measured nothing and is left out of the statistics |
| `analysis.errors` | object | since 0.7.2: `count` (runs left out), `runs` (runs started), `first` (first error message) and `note` (a sentence for people, or null) |
| `analysis.arms.<name>.n`, `runs`, `errors` | integers | `n` counts the runs that measured something; `runs` all of them; `errors` the difference |
| `analysis.comparisons[].verdict` | string | see the `verdicts` values above |
| `analysis.comparisons[].p_value` | number or null | Fisher exact test, two-sided |
| `analysis.comparisons[].need_n` | integer or null | runs per arm needed to detect the observed difference (80 % power) |
| `analysis.recommendation.action` | `install` / `optional` / `inconclusive` / `none` / `not_measured` | `install` only when the verdict is clear; `inconclusive`: better numbers but not enough evidence; `optional`: same success rate but surely cheaper (5 runs per arm or more); `not_measured` (since 0.7.2): the test could not be measured |

Intervals are 95 %: Wilson for rates, percentile bootstrap (4000 resamples, fixed seed) for means and differences.
The statistics are recomputed from `arms[].runs` by `stats.py`, so a consumer may ignore `analysis`.

### What each option produced (since 0.3.0)

Every run in `results.json` has an extra `outputs` object, and the document has `task_kind`
(`code` or `design`), `entry` (string or null) and `offer_id` (string or null). Every arm has `dir`, the
folder-safe name used under `runs/` and `artifacts/` (the arm `name` with anything but letters, digits, `.`, `_`
and `-` replaced; made unique).

```json
"outputs": {
  "dir": "runs/test-first-fixer/1",
  "diff_path": "runs/test-first-fixer/1/diff.patch",
  "diff_truncated": false,
  "diff_bytes": 1432,
  "changed_files": [{ "path": "utils.py", "status": "modified" }],
  "changed_files_truncated": false,
  "tests": { "command": "python3 -m unittest", "passed": 4, "failed": 0, "total": 4 },
  "artifacts": [
    { "path": "artifacts/test-first-fixer/1/index.html", "name": "index.html", "bytes": 2210,
      "type": "text/html", "changed": true, "scripts": false }
  ],
  "entry": "artifacts/test-first-fixer/1/index.html",
  "artifacts_skipped": 0
}
```

| Field | Type | Notes |
| --- | --- | --- |
| `dir` | string or null | folder of this run under the results folder; `null` when no results folder was used |
| `diff_path` | string or null | unified diff of the project against its start, UTF-8 text; `null` if it could not be stored |
| `diff_truncated`, `diff_bytes` | boolean, integer | the stored diff is cut at 200 KB (`diff_truncated` is then `true`, and the file ends with `... patch truncated at 200 KB ...`); `diff_bytes` is the stored size |
| `changed_files[]` | `{path, status}` | `status` is `added`, `modified` or `deleted`; at most 500 (`changed_files_truncated`) |
| `tests` | object | `command` is the verification command; `passed`, `failed`, `total` are integers, or `null` when the output of the command is not unittest or pytest. The command's exit code (`success`) is what decides success. |
| `artifacts[]` | array | only in design trials. `path` is relative to the results folder, `name` is the path inside the project, `type` a MIME type, `changed` whether the run changed or created it, `scripts` whether an html or svg file contains script or event handlers (they are never executed by the report) |
| `entry` | string or null | the trial's `entry` page as stored under `artifacts/`; `null` if the run did not produce it |
| `artifacts_skipped` | integer | web files left out because of the caps |
| `storage_error` | string (optional) | present only when something could not be stored |

Artifacts are limited to `.html`, `.htm`, `.css`, `.svg`, `.png`, `.jpg`, `.jpeg`, `.gif`, `.webp`, `.ico` and
`.avif`; at most 1 MB per file, 3 MB and 60 files per run. Symbolic links are never copied. No screenshots are taken:
a viewer shows the html itself, ideally in an `<iframe sandbox>` with no `allow-scripts` and a CSP such as
`default-src 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:`.

A design trial is a normal `trial.json` with two more keys: `"kind": "design"` and `"entry": "index.html"` (a
relative `.html`, `.htm` or `.svg` path). `verify` is still required; for design it can be a cheap check.

**Results folder** (default `<trial folder>/results`, or `offers/<id>/results`):

```text
results.json                      comparison-result
progress.json                     comparison-progress (final state: done or failed)
report.html                       self-contained report
runs/<arm.dir>/<rep>/diff.patch   one per run
artifacts/<arm.dir>/<rep>/...     design trials only
```

### `comparison-progress`

`progress.json`, rewritten atomically after every run (so a reader never sees half a file). `results.json` is
written before `state` becomes `done`.

```json
{
  "schema_version": 1,
  "kind": "comparison-progress",
  "state": "running",
  "offer_id": "20261215-101500-a1b2c3",
  "name": "Fix slugify so the tests pass.",
  "started_at": "2026-12-15T10:16:00Z",
  "updated_at": "2026-12-15T10:16:21Z",
  "elapsed_s": 21.4,
  "runs_total": 6,
  "runs_done": 2,
  "current": { "arm": "helper-skill", "rep": 1, "status": "running" },
  "cost_usd_so_far": 0.0092,
  "runs": [
    { "arm": "baseline", "rep": 1, "status": "done", "success": false, "duration_s": 9.8, "cost_usd": 0.0044 },
    { "arm": "helper-skill", "rep": 1, "status": "done", "success": true, "duration_s": 11.1, "cost_usd": 0.0048 }
  ]
}
```

`state` is `running`, `done` or `failed`. `current` is `null` between runs and at the end. `runs[].status` is
`done` or `error` (Claude failed or timed out). `cost_usd_so_far` adds the costs Claude reported (a missing cost
counts as 0). Blocked (high-risk) arms are not counted in `runs_total`.

## Offers (since 0.3.0)

When the skill finds a skill or plugin worth testing it creates an *offer*: a ready-to-run trial plus one record in
`offers.jsonl`. **Nothing runs until `offer.py run <id> --yes`.** The trial lives in
`~/.critical-thinking/offers/<id>/trial.json` (3 runs per option, `haiku`, `budget_usd` set to twice the estimate,
`offer_id` set). Candidates with a `high` scan risk never enter the trial.

`offers.jsonl` is an event log: creating, running, finishing or dismissing appends the **whole record** again with a
new `ts`/`updated_at`; the last line per `id` is the current state. `report.py` and `offer.py list` already return
only the current state.

```json
{
  "v": 1,
  "ts": "2026-12-15T10:15:00Z",
  "type": "offer",
  "id": "20261215-101500-a1b2c3",
  "status": "pending",
  "created_at": "2026-12-15T10:15:00Z",
  "updated_at": "2026-12-15T10:15:00Z",
  "project": "demo-shop",
  "task": "Fix slugify so the tests pass.",
  "task_kind": "code",
  "model": "haiku",
  "repetitions": 3,
  "candidates": [
    { "name": "helper-skill", "kind": "skill", "source": "example-marketplace",
      "url": "https://github.com/example-org/helper-skill", "risk": "none", "score": 0 }
  ],
  "excluded": [
    { "name": "evil", "kind": "skill", "source": "", "url": "", "risk": "high", "score": 90,
      "reason": "scan_skill.py reported high risk; it never enters an offer" }
  ],
  "estimate": { "runs": 6, "approx_cost_per_run_usd": 0.02, "approx_total_usd": 0.12 },
  "trial_path": "offers/20261215-101500-a1b2c3/trial.json",
  "results_path": null,
  "progress_path": null,
  "report_path": null,
  "measured_cost_usd": null,
  "error": null
}
```

| Field | Type | Notes |
| --- | --- | --- |
| `id` | string | `YYYYMMDD-HHMMSS-<6 hex>`; anything else is not an offer id |
| `status` | string | `pending` (waiting for a yes), `running`, `done`, `dismissed` (declined), `failed` |
| `task` | string | the task in one sentence, secret-scrubbed, at most 200 characters |
| `task_kind` | `code` / `design` | |
| `candidates[]` | array | what is in the trial: `name` (also the folder name under `candidates/`), `kind` (`skill`, `plugin`), `source`, `url`, `risk` (`none`, `low`, `medium`), `score`; since 0.4.0 also the reputation fields below |
| `excluded[]` | array | candidates left out (high risk, not found, not a skill or plugin, trust below the minimum) with a `reason`; since 0.4.0 they carry the reputation fields too |
| `min_trust` | string | since 0.4.0: the minimum trust that was applied when the offer was created (absent on older offers) |
| `estimate` | object | the same calculation as `compare.py` without `--yes`: `runs`, `approx_cost_per_run_usd`, `approx_total_usd` (a planning number) |
| `trial_path` | string | relative to the data folder |
| `results_path`, `progress_path`, `report_path` | string or null | set when the run starts (`progress_path`) and ends; relative to the data folder |
| `measured_cost_usd` | number or null | the real cost reported by Claude, when done |
| `error` | string or null | why it is `failed` (an exception, or every run ended in an error) |

#### Reputation fields (since 0.4.0)

Present on every `candidates[]` and `excluded[]` item of offers created by 0.4.0 or later; older offers simply lack them
(`report.py` shows them as `null`). They are the only change: `schema_version` stays 1.

| Field | Type | Notes |
| --- | --- | --- |
| `stars` | integer or null | stargazers; null when it could not be checked (offline, rate limit, not a GitHub repository) |
| `pushed_at` | string or null | ISO 8601 UTC date of the last push |
| `license` | string or null | SPDX id (for example `MIT`); null when there is none or GitHub could not tell (`NOASSERTION`) |
| `owner_type` | `"Organization"`, `"User"` or null | whether an organization or a person publishes it |
| `trust` | string | `official`, `established`, `emerging`, `unknown` or `stale` (see below); `unknown` when nothing could be checked |
| `trust_reason` | string | one line that says why |
| `repo` | string or null | `owner/name` that was looked up |
| `installed` | boolean | already installed on the machine: allowed whatever its trust |

Trust levels, best first. The numbers are constants in `scripts/reputation.py` (`ESTABLISHED_MIN_STARS = 100`,
`EMERGING_MIN_STARS = 20`, `ACTIVE_DAYS = 365`, `STALE_DAYS = 548`) and `report.py --json` echoes them in `trust_policy`.

| `trust` | Rule |
| --- | --- |
| `official` | the official Anthropic marketplace (`claude-plugins-official`) or `anthropics/*` |
| `established` | 100 stars or more, pushed within 12 months, not archived, licensed |
| `emerging` | 20 to 99 stars and pushed within 12 months (also 100+ stars without a license) |
| `unknown` | under 20 stars, no data, or idle 12 to 18 months |
| `stale` | archived, or no push for more than 18 months |

By default candidates below `emerging` are not offered. `offer.py create --min-trust L`, the `CT_MIN_TRUST` variable
and `"min_trust"` in `~/.critical-thinking/config.json` (in that order of priority: flag, variable, file) change the
bar; installed candidates and official ones always pass. The message is now
`Found X (★ 1.2k, updated 2 weeks ago, MIT) for this. Want to see the difference? It costs about $Y`.

`report.py --json` adds a top-level `trust_policy` object: `{"min_trust", "levels", "thresholds": {...}}`.
`search_github.py` results carry `trust` and `trust_reason`, and its payload adds `categories`, `terms`, `cached`,
`min_trust` and `hidden_by_trust`. `reputation.py` prints `{"kind": "reputation", "results": [...]}` where each result
has the fields above plus `status` (`ok`, `not_found`, `rate_limited`, `unreachable`, `bad_response`, `no_repo`),
`forks`, `created_at`, `archived`, `open_issues`, `cached` and `summary`. Recommendation entries accept the same
optional `stars`, `pushed_at`, `license`, `owner_type` and `trust`.

Since 0.7.1: results that are the same plugin listed by several marketplaces are reduced to the copy with most stars,
and with `--tech` at least three candidates that name the technology are shown even when they cover little of the
phrase (they carry `tech_match_only: true`). `analysis.recommendation.action` can now be `inconclusive`.

Since 0.7.0 (only additions): a `search_github.py` result may have `source: "index"` (it came from the offline
candidate index `data/index.jsonl.gz`), `kind` (`skill`, `plugin`, `mcp` or `repo`) and, for a plugin of a
third-party marketplace (`full_name` `owner/repo:plugin`), `install`. `--brief` prints the same payload with short
results (`rank`, `full_name`, `kind`, `description`, `topics`, `stars`, `pushed_at`, `trust`, `source`, `url`,
`install`, and `tech_match_only` when it was kept only because it names the requested technology), one per line, without `terms`, `note`, `categories` and `query`. Recommendation entries accept an
optional `categories` list (the categories Claude chose; unknown names are dropped).

Status changes: `pending` to `running` when `--yes` starts the run, then `done` or `failed`; `pending` or
`failed` to `dismissed` with `offer.py dismiss`. A `failed` offer can be run again. `done`, `running` and
`dismissed` offers cannot be run.

`offer.py create` prints `{"ok": true, "kind": "comparison-offer", "offer": {...}, "message": "Found X for this.
Want to see the difference? It costs about $Y", "run_command": "offer.py run <id> --yes", "dismiss_command": ...}`.
Its exit codes: `0` ok, `1` could not write (or `CT_JOURNAL=off`), `2` bad input or state, `4` no candidate left
after the safety scan and the trust check; `offer.py run` also returns the exit codes of `compare.py` (`3` without `--yes`).

`compare.py` exit codes: `0` done, `2` bad trial file, `3` needs `--yes`, `4` nothing to compare (every candidate
blocked), `5` estimate above the budget, `6` Claude binary not found, `7` (since 0.7.2) it ran but nothing could be
measured: the printed summary then has `"ok": false` and an `error`. The Claude command is read from
`CT_CLAUDE_BIN` (a command line; default `claude`). Claude and the verification command receive a short list of
environment variables; `CT_TRIAL_ENV=NAME,PREFIX_*` passes more.

Since 0.7.2 (only additions): an offer has `seed_left_out` (files of the seed that look like secrets and were not
copied). A `search_github.py` result may have `suspicious: true` (its description read as instructions to an AI or
hid text, and was replaced by a notice) and `stars_of: "marketplace"` (a plugin listed in a marketplace: the stars,
dates and license are the marketplace's); the payload has `untrusted_text`, a reminder that names, descriptions and
topics are data. `scan_skill.py` has new rule ids: `vendored-code`, `archive`, `nul-bytes`, `unusual-encoding`,
`media-not-scanned`, `long-line`, `git-hook`, `allowed-tools`, `auto-run-command`.
In the recommendation log, `task` is still stored (see "Privacy contract").

## `journal-export`

```json
{
  "schema_version": 1,
  "kind": "journal-export",
  "exported_at": "2026-12-14T23:20:00Z",
  "anonymized": false,
  "count": 2,
  "entries": [
    { "v": 1, "ts": "2026-12-14T23:15:59Z", "type": "prompt", "project": "demo-shop",
      "session": "3f2a9c1b7e", "categories": ["testing"], "chars": 38 },
    { "v": 1, "ts": "2026-12-14T23:16:00Z", "type": "skill", "project": "demo-shop",
      "session": "3f2a9c1b7e", "skill": "frontend-design" }
  ]
}
```

`session` is a short one-way hash of Claude Code's session id, used only to tell which prompts and
skills belong together. The `text` field of a prompt entry **may be absent**: since 0.6.0 it is stored only when
the user sets `CT_JOURNAL_TEXT=on` or `"journal_text": true` in `config.json`. `categories` (list of task types) and
`chars` (length of the request) were added in 0.6.0 and are additive; entries from older versions have `text` and no
`categories`. `schema_version` and `v` stay `1`. With `--anonymize`, task text is dropped and project names become
`project-<hash>`.

## Privacy contract for consumers

Treat the files as personal data. Do not upload them without the user's explicit consent, prefer
`export --anonymize` when sharing, and remember the scrubbing of secrets is best effort. Prompt notes hold no text
by default, but recommendations, comparisons and offers hold a one-line `task` (and an offer its instruction and
seed files) whatever `CT_JOURNAL_TEXT` says.
