# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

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
