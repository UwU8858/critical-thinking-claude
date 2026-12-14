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

Set `CT_JOURNAL_DIR` to use another folder. Set `CT_JOURNAL=off` to stop all writing. Files are created
with owner-only permissions (`0700` folder, `0600` files).

## Commands

All commands are read-only unless noted (`compare.py` spends API credit and runs files on the machine: see below), use only the Python standard library and always print JSON.

```bash
python3 scripts/journal.py summary [--days N] [--top N]   # profile summary
python3 scripts/journal.py export [--anonymize] [--format json|jsonl] [--output FILE]
python3 scripts/report.py [--limit N] [--days N] [--top N] # profile + recommendations + scans
python3 scripts/scan_skill.py PATH [--record]              # --record appends to scans.jsonl
python3 scripts/search_github.py "query" [--limit N]       # calls the GitHub search API
python3 scripts/compare.py TRIAL.json [--yes] [--out DIR]  # without --yes: prints the estimate, exit 3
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

Lines in the `.jsonl` files carry `"v": 1` and a `"type"` (`prompt`, `skill`, `recommendation`, `scan`,
`comparison`).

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
  "report": "report.html"
}
```

`verdicts` values: `clear_improvement`, `worse`, `insufficient`, `blocked` (high-risk candidate, not run) or
`no_runs`. `mean_*` are `null` when Claude did not report them. `simulated` is `true` for trials that used a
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
    "recommendation": { "action": "install", "candidate": "test-first-fixer", "strength": "weak",
                        "text": "Recommendation: install test-first-fixer; in this test it went from 0/1 to 1/1 ..." }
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
| `runs[].error` | string or null | timeout, crash or an error reported by Claude; such runs count as failures |
| `analysis.comparisons[].verdict` | string | see the `verdicts` values above |
| `analysis.comparisons[].p_value` | number or null | Fisher exact test, two-sided |
| `analysis.comparisons[].need_n` | integer or null | runs per arm needed to detect the observed difference (80 % power) |
| `analysis.recommendation.action` | `install` / `optional` / `none` | `optional`: same success rate but surely cheaper |

Intervals are 95 %: Wilson for rates, percentile bootstrap (4000 resamples, fixed seed) for means and differences.
The statistics are recomputed from `arms[].runs` by `stats.py`, so a consumer may ignore `analysis`.

`compare.py` exit codes: `0` done, `2` bad trial file, `3` needs `--yes`, `4` nothing to compare (every candidate
blocked), `5` estimate above the budget, `6` Claude binary not found. The Claude command is read from
`CT_CLAUDE_BIN` (a command line; default `claude`).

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
      "session": "3f2a9c1b7e", "text": "write unit tests for the invoice parser" },
    { "v": 1, "ts": "2026-12-14T23:16:00Z", "type": "skill", "project": "demo-shop",
      "session": "3f2a9c1b7e", "skill": "frontend-design" }
  ]
}
```

`session` is a short one-way hash of Claude Code's session id, used only to tell which prompts and
skills belong together. With `--anonymize`, task text is dropped and project names become
`project-<hash>`.

## Privacy contract for consumers

Treat the files as personal data. Do not upload them without the user's explicit consent, prefer
`export --anonymize` when sharing, and remember the scrubbing of secrets is best effort.
