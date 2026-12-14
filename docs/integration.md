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

Set `CT_JOURNAL_DIR` to use another folder. Set `CT_JOURNAL=off` to stop all writing. Files are created
with owner-only permissions (`0700` folder, `0600` files).

## Commands

All commands are read-only unless noted, use only the Python standard library and always print JSON.

```bash
python3 scripts/journal.py summary [--days N] [--top N]   # profile summary
python3 scripts/journal.py export [--anonymize] [--format json|jsonl] [--output FILE]
python3 scripts/report.py [--limit N] [--days N] [--top N] # profile + recommendations + scans
python3 scripts/scan_skill.py PATH [--record]              # --record appends to scans.jsonl
python3 scripts/search_github.py "query" [--limit N]       # calls the GitHub search API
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

Lines in the `.jsonl` files carry `"v": 1` and a `"type"` (`prompt`, `skill`, `recommendation`, `scan`).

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
| `options[]` | array of up to 5 | `name`, `kind` (`skill`, `plugin`, `repository`), `source`, `url`, `signal`, `risk` (`none`, `low`, `medium`, `high`), `why` |

### Scan entries (`scans.latest`)

A compact record, not the full scan: `target` (folder name), `risk` (`none`, `low`, `medium`, `high`),
`score` (0 to 100), `counts` per severity, `files_scanned` and up to five `top_findings`
(`rule`, `severity`, `file`, `line`). Code snippets are not stored. The full document printed by
`scan_skill.py` has the `skill-scan` kind and includes every finding with its snippet.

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
