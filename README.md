# critical-thinking-claude

[![tests](https://github.com/UwU8858/critical-thinking-claude/actions/workflows/tests.yml/badge.svg)](https://github.com/UwU8858/critical-thinking-claude/actions/workflows/tests.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)

> **Think before you build.** A Claude Code plugin that checks whether a skill, plugin or repository
> already solves your task, whether it is safe, and whether it fits how *you* work.

[Leer en español](README.es.md)

## The problem

Coding agents are very good at building things from scratch, and that is exactly the trap. Before a
single line is written, the thing you need often already exists: as a skill you installed months ago,
in a plugin marketplace, or in a well-maintained repository. Building it again wastes time. Adopting
a random one is risky, because skills and plugins can carry hooks, scripts and instructions that run
with your permissions.

`critical-thinking` adds the missing pause:

1. **Look** at what is installed, then at the open skills registry, plugin marketplaces and GitHub.
2. **Vet** every candidate with a static scanner, without running any of it.
3. **Recommend** up to three options with the strength of the signal and the risk, or propose a new
   skill when nothing fits.
4. **Learn**: a local journal records your task types and the skills you actually use, so the next
   recommendation fits you better.

## How it works

```mermaid
flowchart LR
    A[Task] --> B[Local journal<br/>hooks, on your machine]
    A --> C[Search<br/>installed, registry,<br/>marketplaces, GitHub]
    C --> D[Security review<br/>scan_skill.py + reading the files]
    D --> E{Anything<br/>suitable?}
    E -- yes --> F[Recommend up to 3<br/>with signal and risk]
    E -- no --> G[Propose a new skill<br/>and create it]
    F --> H[Profile<br/>ct-profile]
    G --> H
    B --> H
    H -. fit for the next task .-> C
```

| Piece | What it does |
| --- | --- |
| `skills/critical-thinking` | The main flow, used before building something non-trivial. |
| `skills/ct-profile` | Reads the journal and shows frequent task types, most-used skills, gaps and suggestions. |
| `hooks/hooks.json` | `UserPromptSubmit` records the task; `PostToolUse` (matcher `Skill`) records which skill was used. |
| `scripts/journal.py` | Writes and summarizes the journal. Subcommands: `log-prompt`, `log-skill`, `log-recommendation`, `summary`, `export`. |
| `scripts/search_github.py` | Searches GitHub repositories and ranks them with a transparent score. |
| `scripts/scan_skill.py` | Static risk scanner for a skill or plugin folder. |
| `scripts/report.py` | One JSON document with the profile, latest recommendations and latest scans. |

## Install

Requires Claude Code and Python 3.10 or newer (standard library only, nothing to `pip install`).

```text
/plugin marketplace add UwU8858/critical-thinking-claude
/plugin install critical-thinking@critical-thinking-claude
```

Restart the session or run `/reload-plugins`. Optional: export `GITHUB_TOKEN` for higher GitHub API
rate limits (the search works without it).

To try it from a local clone without installing:

```bash
claude --plugin-dir ./critical-thinking-claude
```

## Usage

Say what you are about to build, or invoke the skill directly:

```text
/critical-thinking:critical-thinking  I want to extract tables from scanned PDF reports into CSV
```

Example of the kind of answer it produces (invented data):

```text
Task: extract tables from PDF reports into CSV.
Key capabilities: read PDF, detect tables, write CSV.

Installed: nothing covers PDF tables.

Options
1. example-org/pdf-tables (plugin)   signal: 1.2k stars, +40 stars/week, pushed 3 days ago, org publisher
   risk: low (scan clean; reads files in the current folder only)   fit: matches your data tasks
2. someone/pdf-to-csv (repository)    signal: 90 stars, pushed 8 months ago, individual
   risk: medium (shell=True in one script)   fit: partial
3. Create a new skill                 skeleton below, about 30 minutes

Recommendation: install option 1. Scanners are heuristics, not a guarantee: I read its hook file and
scripts and found nothing unexpected.
```

See what the journal learned about you:

```text
/critical-thinking:ct-profile
```

or from a terminal:

```bash
python3 scripts/journal.py summary --days 30
python3 scripts/search_github.py "pdf table extraction" --limit 5
python3 scripts/scan_skill.py path/to/some-skill
python3 scripts/report.py
```

### How GitHub results are ranked

`search_github.py` runs several queries (`<query> topic:claude-skills`, `topic:claude-code-plugin`,
`topic:agent-skills`, `topic:claude-code`, plus one free-text query), de-duplicates the repositories and
sorts them by `score` (0 to 100):

```text
stars_score   = min(1, log10(1 + stars) / log10(1 + 10000))
recency_score = 0.5 ^ (days_since_last_push / 90)                  # half-life of 90 days
stars_per_day = stars / max(1, age_in_days)
newness_boost = 1 + 0.5 * max(0, 1 - age_in_days / 365)            # up to +50% for repositories under a year old
growth_score  = min(1, log10(1 + 30 * stars_per_day) / log10(1 + 300) * newness_boost)

score = 100 * (0.40 * stars_score + 0.30 * recency_score + 0.30 * growth_score)
score *= 0.6 if fork;  score *= 0.2 if archived
```

Stars use a logarithmic scale so a huge repository does not drown everything else. `stars_per_day` is
the approximate growth (the search API has no star history). New repositories with many stars score higher
on growth. The score is a popularity and activity heuristic. **It says nothing about safety.**

## Privacy

- The journal is written **only on your machine**, in `~/.critical-thinking/` (folder `0700`, files `0600`).
  It is never part of this repository (`.gitignore`) and nothing is sent anywhere.
- Per task it stores: date, **project folder name** (not the full path), a short hash of the session id and
  the first ~300 characters of your prompt, **after** removing anything that looks like a secret: API keys
  and tokens (GitHub, AWS, Slack, JWT, `sk-` style keys and similar), private key blocks, passwords and
  `key=value` secrets, URLs with credentials, long random strings and e-mail addresses. Redaction is best
  effort: do not paste secrets into prompts and do not treat the journal as safe to publish.
- Per skill use it stores the skill name. The skill also stores the recommendations it makes
  (`recommendations.jsonl`) and `scan_skill.py --record` stores compact scan results (`scans.jsonl`).
- **Turn it off** with the environment variable `CT_JOURNAL=off` (for example in the `env` section of your
  Claude Code settings). Hooks then do nothing. **Erase it** by deleting the `~/.critical-thinking/` folder.
- Hooks can never break a session: any error exits silently with code 0, and hooks print nothing, so
  nothing is added to the model's context.
- `journal.py export --anonymize` drops the task text and hashes project names, for sharing.

## Security and limits

- `scan_skill.py` is **static analysis**. It looks for invisible or direction-changing Unicode, download-and-run
  one-liners, long base64 blobs, `eval`/`exec`, uploads to external URLs, reads of SSH keys, `.env` files and
  credentials, network calls inside hooks, instruction-injection phrases ("ignore previous instructions" and
  similar) and a few destructive commands. It never executes the target.
- **Scanners are not a guarantee.** A clean result does not prove safety (code can be obfuscated in ways the
  patterns miss, or fetch its payload later) and a finding can be a false positive, such as a skill that
  *warns* about `.env` files. The skill always tells you to read the files too.
- Exit codes: `0` below the threshold, `1` risk at or above `--fail-on` (default `high`), `2` usage error.
- The GitHub score and the journal categories are heuristics. Task categories come from simple keyword
  matching in English and Spanish, not from a language model.
- Hooks call `python3`. On Windows without a `python3` command the hooks do nothing (the plugin keeps working,
  without a journal).
- GitHub's search API allows few unauthenticated requests per minute. The script reports rate-limit errors in
  its output instead of failing silently.

## Integrations

Every script prints JSON with a `schema_version` so other tools can read it. The data files, the schema and an
example with invented data are documented in [`docs/integration.md`](docs/integration.md).

## Development

```bash
python3 -m unittest            # all tests, standard library only, no network
python3 scripts/scan_skill.py skills/   # the plugin scans its own skills
claude plugin validate .       # validate the manifests with Claude Code itself
```

The tests cover the journal (including secret removal and the never-fail guarantee of the hooks), the search
score with simulated API responses, the scanner against a clean and a deliberately malicious invented sample in
`tests/fixtures/`, the manifests, and the hook commands run through a shell. CI runs them on Python 3.10, 3.11
and 3.12.

```text
.claude-plugin/   plugin.json, marketplace.json
hooks/            hooks.json
skills/           critical-thinking, ct-profile
scripts/          journal.py, search_github.py, scan_skill.py, report.py
tests/            unittest suite and fixtures
docs/             integration.md
```

## Roadmap

- Optional integration with [Snyk agent-scan](https://github.com/snyk/agent-scan) as a second opinion next to the
  built-in scanner.
- More registries and sources beyond GitHub and the open skills registry.
- A score learned from your profile: weight candidates by the task types and publishers you accept.
- Journal rotation and a `purge` command.
- Better local discovery of installed skills and plugins through a dedicated script.

## License

[MIT](LICENSE) (c) 2026 Santiago Guardado Cabral.
