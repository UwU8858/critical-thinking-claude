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

*A real report ([open it](examples/report-example.html)): same task with nothing and with a skill. Both solved it, so
the honest verdict is "not enough evidence".*

## Install

```text
/plugin marketplace add UwU8858/critical-thinking-claude
/plugin install critical-thinking@critical-thinking-claude
```

Needs Python 3.10+ (no other dependency). Then just say what you want to build, or run
`/critical-thinking:ct <your task>`.

## A real example

Request: *"traduce los subtítulos de mi video al inglés"*. It is detected as `translation` + `media`, searched in
English, and the answer looks like this (stars as of 2026-12-15):

```text
1. notivn/AIEVv2          151 stars, MIT, pushed 6 days ago, organization   trust: established  relevance 0.94
   Automatic AI video editing: Claude directs HyperFrames and Remotion ...
2. jianshuo/claude-skills 150 stars, MIT, pushed 3 days ago, individual     trust: established  relevance 0.88
   13 Claude Code skills for video production (transcribe / translate / dub / subtitles ...)
3. equalang/equalang-skill 84 stars, Apache-2.0, pushed 6 weeks ago, org    trust: emerging     relevance 0.82
(16 hidden: trust below "emerging"; 14 hidden: not relevant to the request)
Next: scan each one, then offer a test against nothing (about $0.18 for 3 runs each).
Nothing runs and nothing is spent until you say yes.
```

The scanner is a heuristic, not a guarantee: the plugin also tells you to read the files.

## FAQ

**Does it spend money?** Only a measured test does, and only after you say yes (`--yes`). It shows the estimate first,
and stops before the next run could pass the budget.

**GitHub says "rate limit".** Unauthenticated search allows 10 requests a minute. Log in with `gh auth login` (the
plugin then uses `gh`, 30 a minute) or set `GITHUB_TOKEN`. Answers are cached for 24 hours.

**Windows says `python3` is not found.** The hooks and scripts call `python3`; install Python 3.10+ and make
`python3` available (or use `python` in the commands). Without it the plugin still works, only the journal stays
empty. The test suite and the scanner run on Windows in CI; nothing is skipped there.

**The journal is empty.** Hooks write it only after you use Claude Code with the plugin enabled, and not if
`CT_JOURNAL=off`. Run `python3 scripts/journal.py summary` to check.

**Why is an official plugin rated "high"?** The scanner reads text, not intent: a code-review prompt that says
"without informing the user" can look like an injection. It lowers findings inside README and docs, and tells you
when an official source is flagged. Read the finding before deciding, or
[report a false positive](https://github.com/UwU8858/critical-thinking-claude/issues/new?template=scanner_false_positive.yml).

**Does it send my prompts anywhere?** No. The journal stays in `~/.critical-thinking/` with secrets removed. Only
English search words and `owner/name` go to GitHub.

## Links

[Technical reference](docs/reference.md) | [Glossary](docs/glossary.md) | [Data formats](docs/integration.md) |
[Changelog](CHANGELOG.md) | [Security](SECURITY.md) | [Contributing](CONTRIBUTING.md) | [MIT license](LICENSE)
