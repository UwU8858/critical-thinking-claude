# critical-thinking-claude

[![tests](https://github.com/UwU8858/critical-thinking-claude/actions/workflows/tests.yml/badge.svg)](https://github.com/UwU8858/critical-thinking-claude/actions/workflows/tests.yml)
[![release](https://img.shields.io/github/v/release/UwU8858/critical-thinking-claude)](https://github.com/UwU8858/critical-thinking-claude/releases)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)

**Think before you build.** A Claude Code plugin that, before you build something, checks whether a skill, plugin or
repository already solves it.
It scans every candidate for risky patterns and shows its stars and trust level, so nothing unknown is offered.
It can also test a candidate against using nothing, with honest statistics, before you install it.

[Leer en español](README.es.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/compare-report-dark.png">
  <img alt="Test report: success rate, duration and cost with and without the candidate, a verdict table and diffs" src="docs/images/compare-report-light.png">
</picture>

*A real report (download [`examples/report-example.html`](examples/report-example.html) and open it in a browser;
GitHub shows it as code): same task with nothing and with a skill. Both solved it, so the honest verdict is "not
enough evidence".*

## Install

```text
/plugin marketplace add UwU8858/critical-thinking-claude
/plugin install critical-thinking@critical-thinking-claude
```

Needs Python 3.10+ (no other dependency) and Claude Code 2.0.20 or later, the first version with skills in plugins
(tested with 2.1). Then just say what you want to build, or run `/critical-thinking:ct <your task>`.

By default the journal records only the task type, date and length of each request, never its text; to also keep a
redacted copy of the text set `CT_JOURNAL_TEXT=on` (or `"journal_text": true` in `~/.critical-thinking/config.json`),
and set `CT_JOURNAL=off` to turn the journal off entirely. A recommendation you save and a test you are offered
do keep one line about the task, written by Claude with secrets, e-mails and phone numbers cut out (the test needs
it to run). A journal line looks like this:

```json
{"v":1,"ts":"2026-12-15T10:02:11Z","type":"prompt","project":"my-app","session":"e8bc163c82","categories":["testing"],"chars":45}
```

## A real example

Request: *"traduce los subtítulos de mi video al inglés"*. Claude writes short English queries for it
(`subtitle translation`, `translate srt subtitles`, technology `srt`), the plugin looks first in a catalog of the official Anthropic
marketplaces and then on GitHub, orders the results by relevance before stars, and the answer looks like this (stars
as of 2026-12-15; the order mixes relevance with popularity, so a very relevant but idle repository can
land below a popular one):

```text
1. caca2331/finesub                         142 stars, GPL-3.0, pushed 9 days ago     trust: established  relevance 0.90
   Long-form audio/video to accurate subtitles on your own machine: vocal separation, VAD + faster-whisper ...
2. VjayC/SRT-Subtitle-Translator-Validator  113 stars, MIT, pushed 7 months ago       trust: established  relevance 0.95
   A cross-platform desktop and web app to translate and validate SRT subtitles using your existing LLM ...
3. skychenqianhang-hub/Subtitle-translator  128 stars, MIT, pushed 19 days ago        trust: established  relevance 0.44
4. saidsurucu/subtitle-translator-skill      37 stars, no license, pushed 4 months ago trust: emerging     relevance 0.48
   Claude Code Skill for Subtitle Translation Using Codex CLI
(59 hidden: trust below "emerging"; 12 hidden: not relevant to the request)
Next: scan each one, then offer a test against nothing (about $0.18 for 3 runs each).
Nothing runs and nothing is spent until you say yes.
```

The scanner is a heuristic, not a guarantee: the plugin also tells you to read the files.

## FAQ

**Does it spend money?** Only a measured test does, and only after you say yes (`--yes`). It shows the estimate first,
and stops before the next run could pass the budget. Searching and choosing use your normal Claude usage, like any
other request: Claude reads up to 20 short descriptions and the files of the candidates it keeps.

**Whose stars are they?** A repository shows its own. A plugin listed inside a marketplace shows the stars of the
marketplace that lists it, and the answer says so (`stars_of: marketplace`).

**GitHub says "rate limit".** Unauthenticated search allows 10 requests a minute. Log in with `gh auth login` (the
plugin then uses `gh`, 30 a minute) or set `GITHUB_TOKEN`. Answers are cached for 24 hours.

**Windows says `python3` is not found.** The hooks and scripts call `python3`; install Python 3.10+ and make
`python3` available (or use `python` in the commands). Without it the plugin still works, only the journal stays
empty. The test suite and the scanner run on Windows in CI; the tests of the shell hooks and of POSIX file
permissions are skipped there (the hooks themselves are Python and run the same).

**The journal is empty.** Hooks write it only after you use Claude Code with the plugin enabled, and not if
`CT_JOURNAL=off`. Run `python3 scripts/journal.py summary` to check.

**Why is an official plugin rated "high"?** The scanner reads text, not intent: a code-review prompt that says
"without informing the user" can look like an injection. It lowers findings inside README and docs, and tells you
when an official source is flagged. Read the finding before deciding, or
[report a false positive](https://github.com/UwU8858/critical-thinking-claude/issues/new?template=scanner_false_positive.yml).

**Does it send my prompts anywhere?** No. The journal stays in `~/.critical-thinking/` and by default does not even
keep the text (see Install). Only the short English search words and `owner/name` go to GitHub. A measured test
runs through your own Claude, so its small test task goes to Anthropic like any other Claude run.

**How good is the search?** Measured on 23 held-out requests, never used for tuning: **at least one useful result in
the top 5: 100 %** (23 of 23) when Claude chooses from the first 20 candidates, 96 % with the script's order alone;
precision@5 0.70. It is a small sample, measured once for Claude's choice. "Useful" was judged from each
candidate's description, without installing it, and partly by Claude subagents; Claude's choices were recorded on
the candidates of version 0.7.0. Method and limits in [docs/evals.md](docs/evals.md). CI fails if the recorded
score drops.

## Links

[Technical reference](docs/reference.md) | [Glossary](docs/glossary.md) | [Data formats](docs/integration.md) |
[Changelog](CHANGELOG.md) | [Security](SECURITY.md) | [Contributing](CONTRIBUTING.md) | [MIT license](LICENSE)

An independent project: not affiliated with or endorsed by Anthropic. "Claude" is a trademark of Anthropic. The
trust level `official` only means "published by Anthropic or listed in one of its marketplaces".
