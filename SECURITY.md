# Security policy

## Reporting a vulnerability

Please use GitHub's private reporting: **Security > Report a vulnerability** on this repository
(https://github.com/UwU8858/critical-thinking-claude/security/advisories/new). Do not open a public issue for a
vulnerability. Expect a first answer within a week.

## What the plugin does and does not do

- What it keeps, it keeps under its journal folder (`~/.critical-thinking`, or `CT_JOURNAL_DIR`). `CT_JOURNAL=off`
  turns the journal off. By default the notes of your requests hold no text. A saved recommendation and a test
  offer do hold one line about the task, and an offer holds the instruction and seed project of its test. Secrets,
  e-mail addresses, telephone numbers, CURP and RFC are redacted before text is stored; redaction is a filter of
  known shapes and cannot recognize a name or a health detail.
- It also reads the folders it is pointed at: installed skills, a candidate you ask it to scan, the seed folder of a
  test. A measured test works in a temporary folder that is deleted afterwards, and a candidate is downloaded
  (`git clone`) to a temporary folder to be read.
- `scripts/scan_skill.py` never executes the files it scans. It is a heuristic filter: **a clean scan is not a
  guarantee**, and a finding is not proof of bad intent.
- `scripts/compare.py` runs third-party skills with Claude on your machine, only after `--yes`, and never runs a
  candidate the scan rates `high`. Claude may read and write only inside the test folder, the candidate cannot
  pre-approve tools for itself, and neither Claude nor the verification command gets your other tokens. The
  verification command and a candidate's own hooks still execute locally, with network access, and the
  verification runs whatever Claude wrote in the test folder: use a container or a throw-away VM for code you do
  not trust.
- Cost is bounded: the run stops before the next run could push the total over the budget of the offer.
- Network use of the scripts: GitHub's public API (through `gh` if you are logged in). Downloading a candidate uses
  `git`, and a measured test runs through your own Claude, so its test task goes to Anthropic like any Claude run.
  No telemetry.

## Supported versions

Only the latest release receives fixes.
