# Security policy

## Reporting a vulnerability

Please use GitHub's private reporting: **Security > Report a vulnerability** on this repository
(https://github.com/UwU8858/critical-thinking-claude/security/advisories/new). Do not open a public issue for a
vulnerability. Expect a first answer within a week.

## What the plugin does and does not do

- It reads and writes only under its journal folder (`~/.critical-thinking`, or `CT_JOURNAL_DIR`). Secrets and
  e-mail addresses are redacted before anything is stored. `CT_JOURNAL=off` turns the journal off.
- `scripts/scan_skill.py` never executes the files it scans. It is a heuristic filter: **a clean scan is not a
  guarantee**, and a finding is not proof of bad intent.
- `scripts/compare.py` runs third-party skills with Claude on your machine, only after `--yes`, and never runs a
  candidate the scan rates `high`. The verification command and a candidate's own hooks still execute locally:
  use a container or a throw-away VM for code you do not trust.
- Cost is bounded: the run stops before the next run could push the total over the budget of the offer.
- Network use: GitHub's public API (through `gh` if you are logged in), nothing else. No telemetry.

## Supported versions

Only the latest release receives fixes.
