# Technical reference

The short version is in the [README](../README.md). This page keeps the details: how it works, task detection, trust,
ranking, the measured test, privacy and limits. Words are explained in the [glossary](glossary.md).

[![tests](https://github.com/UwU8858/critical-thinking-claude/actions/workflows/tests.yml/badge.svg)](https://github.com/UwU8858/critical-thinking-claude/actions/workflows/tests.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](../LICENSE)
![python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)

> **Think before you build.** A Claude Code plugin that checks whether a skill, plugin or repository
> already solves your task, whether it is safe, and whether it fits how *you* work.

[Leer en español](reference.es.md)

## The problem

Coding agents are very good at building things from scratch, and that is exactly the trap. Before a
single line is written, the thing you need often already exists: as a skill you installed months ago,
in a plugin marketplace, or in a well-maintained repository. Building it again wastes time. Adopting
a random one is risky, because skills and plugins can carry hooks, scripts and instructions that run
with your permissions.

`critical-thinking` adds the missing pause:

1. **Look** at what is installed, then at the open skills registry, plugin marketplaces and GitHub.
2. **Vet** every candidate with a static scanner, without running any of it.
3. **Compare** (optional): test a candidate against using nothing, with a small measured trial and honest statistics.
4. **Recommend** up to three options with the strength of the signal and the risk, or propose a new
   skill when nothing fits.
5. **Learn**: a local journal records your task types and the skills you actually use, so the next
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
| `scripts/journal.py` | Writes and summarizes the journal. Subcommands: `log-prompt`, `log-skill`, `log-recommendation`, `summary`, `classify`, `export`. |
| `scripts/classify.py` | Detects the task category of a request (Spanish, English or both) and gives its English search terms. |
| `scripts/eval_categorize.py` | Measures the classifier against `tests/data/prompts_eval.jsonl` (precision, recall, F1). |
| `scripts/index.py` | The offline candidate index `data/index.jsonl.gz` (about 20,000 skills, plugins and repositories, metadata only) and its BM25 search. `scripts/build_index.py` rebuilds it from public sources; a monthly workflow opens a pull request with the refresh. |
| `scripts/search_github.py` | Searches the candidate index, the curated catalog and GitHub with Claude's English queries (or phrases derived from the request), ranks by relevance first, labels trust and caches answers for 24 h. |
| `scripts/reputation.py` | Stars, last push, license and owner of a repository, and a trust level: official, established, emerging, unknown, stale. |
| `scripts/scan_skill.py` | Static risk scanner for a skill or plugin folder. |
| `scripts/report.py` | One JSON document with the profile, latest recommendations, latest scans and latest comparisons. |
| `scripts/compare.py` | Runs a baseline-versus-candidate trial in isolated copies and records the results, including what each option produced (diff, files, tests, design pages). |
| `scripts/offer.py` | "Found X; want to see the difference?" offers: creates a ready-to-run trial, lists, dismisses and runs it (only with `--yes`). |
| `scripts/stats.py` | Wilson, bootstrap and Fisher statistics and the verdicts. |
| `scripts/report_html.py` | The self-contained HTML report. |
| `commands/ct.md` | `/critical-thinking:ct <task>`: the whole flow in one go, asking before it spends anything. |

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
1. example-org/pdf-tables (plugin)   signal: 1.2k stars, pushed 3 days ago, MIT, org publisher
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
python3 scripts/journal.py classify "arréglame la página y despliega el servicio"
python3 scripts/search_github.py --task "necesito extraer tablas de un PDF" --limit 5
python3 scripts/reputation.py anthropics/claude-code
python3 scripts/scan_skill.py path/to/some-skill
python3 scripts/report.py
```

### Task detection

`journal.categorize` (the engine is `scripts/classify.py`, no dependencies) lower-cases the request, strips accents,
and scores each category with weighted rules: word stems (`prueb*`, `despleg*`), two-word phrases (`base de datos`,
`pull request`) and exclusion lists for traps (`prueba esta idea` is not testing, `la página 3 del PDF` is not
front-end). One strong word, or two weak ones, are enough; nothing found means `other`. The categories are testing,
debugging, frontend, backend-api, data, devops, docs, refactor, security, git, research, documents, email,
marketing-copy, scraping, mobile (Expo, React Native, iOS, Android), ai-llm (bots, agents, RAG, prompts), media (video,
audio, images), translation (translation and localization) and user-research (usability tests, personas, simulated
users). The text the journal stored is already redacted, so markers such as `[EMAIL]` are ignored. Each one has English search terms, because repositories are in English even when you
write in Spanish: `search_github.py --task "<your request>"` uses them.

It is measured with `python3 scripts/eval_categorize.py` on 878 requests (Spanish, English, spanglish, typos, very
short and very long, with traps) in three splits: `dev` for tuning, `test` written by the author of the rules, and
`external` (120 requests) written and labeled by someone who never saw the rules and never used for tuning. Macro F1
in 0.6.0: dev 0.968, test **0.943**, external **0.685**. The gap is real: other people phrase things the rules do not
know, so expect about 0.7 on real prompts; add your own misses to the dataset.

Since 0.7.0 the skill asks **Claude** to name the category (step 2), and passes it to the search with `--category`;
on the same `external` split Claude's choice scores macro F1 **0.941** (recorded in
`tests/data/claude_categories_external.jsonl`, scored with `eval_categorize.py --predictions`). The rules remain for
the journal hook, which cannot ask the model, and for `search_github.py --task` without `--category`.

### Trust: stars and reputation

Nothing unknown, abandoned or unstable is offered to you by default. `reputation.py` reads the stars, forks, last
push, archived flag, license, owner type (organization or person), creation date and open issues of a repository (with
`gh api` when the GitHub CLI is logged in, otherwise the public API without a token; 5 second limit; 24 hour cache
in `~/.critical-thinking/cache/`; no internet gives `unknown`) and assigns a level:

| `trust` | Rule (the numbers are constants at the top of `scripts/reputation.py`) |
| --- | --- |
| `official` | the official Anthropic marketplace (`claude-plugins-official`) or a repository of `anthropics/*` |
| `established` | 100 stars or more, pushed in the last 12 months, not archived, with a license |
| `emerging` | 20 to 99 stars and active (also 100+ stars without a license) |
| `unknown` | under 20 stars, no data, or idle for 12 to 18 months |
| `stale` | archived, or no push for more than 18 months |

Offers (`offer.py create`) leave `unknown` and `stale` candidates out (`excluded`, with the reason) unless they are
already installed on your machine. Change the bar with `--min-trust emerging|established`, the `CT_MIN_TRUST`
variable or `{"min_trust": "established"}` in `~/.critical-thinking/config.json`. Every candidate in an offer, and
the message you read, shows the stars: "Found X (★ 1.2k, updated 2 weeks ago, MIT) for this." Stars are a popularity
signal, not a safety verdict: the scanner and reading the files still come first.

### How results are found and ranked

**Search phrases.** The skill asks Claude to write 2 or 3 short English queries (technology plus job, job alone, a
broader wording) and to list the technologies the request names: `search_github.py --query "playwright e2e testing"
--query "end-to-end testing" --tech playwright --task "<request>"`. Without `--query`, `scripts/intent.py` derives up to
three phrases from the request in any language (Spanish words are translated with a small glossary; a request with no
known category still gets phrases from its own words).

**Sources.** First the offline candidate index `data/index.jsonl.gz` (since 0.7.0): about 20,000 skills, plugins,
MCP servers and repositories with at least 20 stars and a push in the last 18 months, found through GitHub topics
(`claude-skills`, `agent-skills`, `claude-code-plugin` and similar), curated lists with an open license, and the
plugin marketplaces of indexed repositories (one entry per plugin, `owner/repo:plugin`, with an `install` command).
Only metadata is kept (name, description, topics, stars rounded down, month of last push, license), never the
content of a skill. The 50 best BM25 matches of the phrases enter the ranking (`source: "index"`). Then the offline
catalog `data/catalog.json`: the official Anthropic plugin marketplace and `anthropics/skills` (`source: "catalog"`,
`trust: "official"`, with the `install` command; rebuild it with `python3 scripts/build_catalog.py`). Then GitHub,
live, in best-match order: for each phrase, `<phrase> skill` and `<phrase> claude` in name, description and topics
(at most six searches), through `gh api` when the GitHub CLI is logged in (30 a minute) and the public API otherwise
(10 a minute). Without network, the index and the catalog still answer.

**Claude chooses.** With `--brief --limit 20` the search prints the 20 best candidates one per line (name, kind,
description, topics, stars, trust, link). The skill asks Claude to read them and keep at most five that would do the
job, best first, or say that nothing fits; the script's order is only a first guess. No separate paid call is made
for this (Claude is already in the session), but reading 20 descriptions does use some of your normal Claude usage.
What the search prints is text written by strangers: invisible characters are removed, a description that reads as
instructions to an AI is withheld and the result is marked `suspicious`, and the skill tells Claude to treat it all
as data. A plugin listed in a marketplace carries `stars_of: marketplace`: the stars are the marketplace's.

**Relevance first.** `relevance` (0 to 1) asks whether a result's name, description and topics cover the *job* of the
phrases: their words that are not technologies. Each word weighs by how rare it is among all the results (inverse
document frequency), so `claude`, `agent` or `llm` count for little, and generic words (`bot`, `tool`, `automation`)
count 0.3. Half comes from the best single phrase and half from all the phrases' job words together, so a result that
only shares "telegram bot" ranks below one that also covers "price alert". Then:

- a result that names none of the request's technologies keeps half of its relevance;
- one that names none of the agent words (skill, plugin, claude, agent, mcp...) keeps 0.85;
- one low in GitHub's own best-match order for the phrases keeps down to 0.7;
- a phrase that only comes from the task category counts at most 0.6, so a generic term alone never makes a result
  fully relevant.

Results below `--min-relevance` (default 0.3) are hidden (`hidden_by_relevance`).

```text
stars_score   = min(1, log10(1 + stars) / log10(1 + 10000))
recency_score = 0.5 ^ (days_since_last_push / 90)                  # half-life of 90 days
stars_per_day = stars / max(1, age_in_days)
newness_boost = 1 + 0.5 * max(0, 1 - age_in_days / 365)            # up to +50% for repositories under a year old
growth_score  = min(1, log10(1 + 30 * stars_per_day) / log10(1 + 300) * newness_boost)
popularity    = 100 * (0.40 * stars_score + 0.30 * recency_score + 0.30 * growth_score)
popularity   *= 0.6 if fork;  popularity *= 0.2 if archived

score = 100 * relevance * (0.7 + 0.3 * popularity / 100)            # catalog entries count popularity as 70
```

So popularity only orders results of similar relevance. Stars use a logarithmic scale so a huge repository does not
drown everything else; `stars_per_day` is the approximate growth (the search API has no star history). **None of this
says anything about safety.**

**Measured.** `python3 scripts/eval_search.py` replays recorded GitHub answers for 57 requests (15 from an outside review, 42 written for the evaluation); the candidates were labeled partly by hand and partly by Claude subagents (see [evals.md](evals.md)), and
reports precision@5 and useful@5 (requests with at least one useful result in the first five) for a tuning split and
a held-out split (`--details` lists results for the tuning split only); `--picks` scores the choices Claude made from
the first 20 candidates. Method, numbers and limits: [evals.md](evals.md).
`--impl path/to/search_github.py` measures another version; `--record` asks GitHub for answers that are missing.

## Compare before you install

A recommendation says a candidate *looks* right. Comparison mode checks whether it *helps*: it runs the same small
task with nothing installed (the **baseline**) and with each candidate, in isolated copies of a throw-away project,
and measures the difference.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/compare-report-dark.png">
  <img alt="Comparison report: success rate, duration and cost per arm, a verdict table and side-by-side diffs" src="images/compare-report-light.png">
</picture>

*A real report, [`examples/report-example.html`](../examples/report-example.html): haiku, 2 runs per arm, a skill
against nothing. Both solved the task, so the honest verdict is "not enough evidence" and the advice is "do not
install anything for this task".*

```text
/critical-thinking:ct  I need helpers that parse durations and format byte sizes
```

or from a terminal:

```bash
python3 scripts/compare.py examples/utils-fix/trial.json          # prints the estimate and stops
python3 scripts/compare.py examples/utils-fix/trial.json --yes    # runs it, writes results/ and report.html
```

**How it works.** A `trial.json` holds the test task (a small, representative prompt), a seed folder, a
verification command that defines success (`python3 -m unittest`, exit code 0), the arms (`baseline` plus
candidate skill folders or plugin folders), the repetitions (3 by default) and the model (`haiku` by default, the
cheapest that can solve a small task). Each run copies the seed to a temporary folder, installs the candidate (a
skill goes into `.claude/skills/`, a plugin is loaded with `--plugin-dir`), runs `claude -p --output-format json`
with only Read, Edit and Write inside the test folder, Skill, and Bash limited to the verification command, then runs
the verification. The tested copy of the candidate has its `allowed-tools` removed, so it cannot pre-approve more.
Recorded per run: success, duration, cost and tokens, files and lines changed, and the diff.

**Offers (since 0.3.0).** When the skill recommends a skill or plugin, it creates an *offer* instead of running
anything: `python3 scripts/offer.py create` (JSON on stdin) writes a ready-to-run trial (3 runs per option, `haiku`) in
`~/.critical-thinking/offers/<id>/`, drops high-risk candidates, and prints "Found X for this. Want to see the
difference? It costs about $Y". `offer.py run <id>` only prints the estimate; `offer.py run <id> --yes` runs it;
`offer.py dismiss <id>` declines it. Each run stores its diff, changed files, test counts and, for design tasks
(`"kind": "design"`), the web files it produced, and `progress.json` can be read while it runs. The report has a
"What each option produced" section. The formats are in [`docs/integration.md`](integration.md).

**How to read the report.**

- **Success rate** bars carry a 95 % Wilson interval. With 3 runs the interval is huge, on purpose.
- **Duration and cost** show the mean with a 95 % bootstrap interval (fixed seed, so the page is reproducible).
- **The verdict table** compares each candidate with the baseline using a bootstrap interval of the difference
  and Fisher's exact test on the success counts. A verdict is "clear improvement", "worse" or "not enough
  evidence", and it says how many runs per arm would be needed to detect the difference seen.
- **Diffs** show one representative run of the baseline and of each candidate side by side.
- The last line is a direct recommendation with its evidence level, for example "install X; in this test it went
  from 1/10 to 10/10 and cost 20 % less (evidence: clear, N=10)". When the evidence is not enough it says "no
  conclusion yet" instead of "install" or "do not install", and asks for more runs. A cheaper candidate is called
  cheaper only with 5 runs per arm or more.
- **Runs that ended in an error.** A run in which Claude itself failed (not logged in, API error) measured nothing:
  it is left out of the numbers and listed at the top of the report. If a side has no run left the result is "could
  not be measured", the script stops after two such runs and exits with code 7.

**Statistical limits.** Small samples prove very little: with 3 runs per arm the smallest possible Fisher p-value
is 0.10, so a "clear improvement" is impossible at N=3 and "not enough evidence" is the normal, honest answer.
The test task is small and invented, so a result does not transfer automatically to your project. Models are not
deterministic. The report does not check that Claude actually *invoked* the skill; a candidate that never gets
used looks like the baseline. Use it to rule candidates in or out, and repeat with more runs before trusting a
small difference.

**Safety limits.**

- Every candidate goes through `scan_skill.py` first; a **high** risk candidate is never run.
- Nothing runs without `--yes`. Without it the script prints the estimate (runs x approximate cost) and exits
  with code 3. A `budget_usd` in the trial is a hard limit: before each run the script adds what was already spent (an unknown cost
  counts as the per-run cap) to the cap of the next run and stops, with a warning in the result, if the total could
  pass the budget. Each run also has its own cap.
- Claude runs with `--permission-mode dontAsk`, no MCP servers, only the tools above, and your own settings,
  hooks and plugins are ignored (`--setting-sources project`). There is no web tool. Reading and writing outside
  the test folder is refused (path-scoped rules, the block-outside settings of Claude Code 2.1.314 or later, and deny
  rules for credential files), and a candidate's load-time shell commands are switched off.
- Claude and the verification command get a short list of environment variables, not yours, so tokens of other
  tools stay out (`CT_TRIAL_ENV=NAME,PREFIX_*` passes more). Files that look like secrets (`.env`, private keys,
  `.npmrc`) are not copied from the seed folder, and secret-looking values are cut out of the stored output.
- What this does **not** contain: the verification command runs whatever is in the test folder, including code
  Claude wrote there during the run, with your user's rights and with network access; a candidate's own hooks run
  too. A candidate can steer Claude into writing code that the verification then runs.
- **Running third-party code is risky even after a clean scan.** The candidate's files and the verification
  command execute on your machine, and the scan is a heuristic. Nothing here blocks the network at the operating
  system level. Run trials in a container or a disposable VM whenever you can, and never point a trial at a
  folder with real data.

**Cost.** Each run is billed to your Claude account. The estimate is a planning number (about $0.02 per run for
haiku on a small task, more for larger models); the real cost is measured and printed afterwards. The example
above, 4 runs, cost about $0.017 in total. Set `CT_CLAUDE_BIN` to use another command instead of `claude`; the
tests use it to run a simulated Claude with no network.

## Privacy

- The journal is written **only on your machine**, in `~/.critical-thinking/` (folder `0700`, files `0600`).
  It is never part of this repository (`.gitignore`) and nothing is sent anywhere.
- Per task it stores, **by default and since 0.6.0, no text of your request**: only the date, the **project folder
  name** (not the full path), a short hash of the session id, the task categories (`categories`) and the length of
  the request in characters (`chars`). To keep the text too, set `CT_JOURNAL_TEXT=on` (also `1`, `true`, `yes`) or
  `{"journal_text": true}` in `~/.critical-thinking/config.json` (the variable wins over the file). With it on, the
  first ~300 characters of your prompt are added as `text`, **after** removing anything that looks like a secret: API keys
  and tokens (GitHub, AWS, Slack, JWT, `sk-` style keys and similar), private key blocks, passwords and
  `key=value` secrets, URLs with credentials, long random strings and e-mail addresses. Redaction is best
  effort: do not paste secrets into prompts and do not treat the journal as safe to publish.
- Per skill use it stores the skill name. The skill also stores the recommendations it makes
  (`recommendations.jsonl`) and `scan_skill.py --record` stores compact scan results (`scans.jsonl`).
- **A recommendation and a test offer do keep one line about the task**, whatever `CT_JOURNAL_TEXT` says: Claude
  writes it, the skill asks for it without names or personal details, and the same redaction is applied (it also
  removes telephone numbers, CURP and RFC). An offer also keeps the instruction and the small seed project of its
  test, because the test needs them. Redaction cannot recognize a person's name or a health detail: do not put
  them in a task.
- **Turn it off** with the environment variable `CT_JOURNAL=off` (for example in the `env` section of your
  Claude Code settings). Hooks then do nothing. **Erase it** by deleting the `~/.critical-thinking/` folder.
- Hooks can never break a session: any error exits silently with code 0, and hooks print nothing, so
  nothing is added to the model's context.
- `journal.py export --anonymize` drops the task text and hashes project names, for sharing.
- The scripts' own network traffic is to GitHub, when a search or a reputation lookup runs: it sends the search
  words and `owner/name` of candidate repositories, never the journal. The search words are the English phrases
  Claude wrote; with `--task` alone they are category terms, technologies and words that several entries of the
  public index use, so a client's name or an invented word is not sent. Answers are cached for 24 hours in
  `~/.critical-thinking/cache/`. Two more things use the network, both started by you or by Claude in the session:
  downloading a candidate to look at it (`git clone`), and a measured test, which runs through your own Claude (so
  its test task goes to Anthropic) and whose verification command is not cut off from the network.

## Security and limits

- `scan_skill.py` is **static analysis**. It looks for invisible or direction-changing Unicode, download-and-run
  one-liners, long base64 blobs, `eval`/`exec`, uploads to external URLs, reads of SSH keys, `.env` files and
  credentials, network calls inside hooks, instruction-injection phrases ("ignore previous instructions" and
  similar), destructive commands, `allowed-tools` that pre-approve the shell and commands that run when a skill
  loads. It never executes the target. Nothing it could not read is silent: bundled dependency folders
  (`node_modules`, `venv`) are scanned and reported, and binaries, archives it cannot open, files cut at 2 MB and
  links to folders each produce a finding that says so.
- **Scanners are not a guarantee.** A clean result does not prove safety (code can be obfuscated in ways the
  patterns miss, or fetch its payload later) and a finding can be a false positive, such as a skill that
  *warns* about `.env` files. The skill always tells you to read the files too.
- Exit codes: `0` below the threshold, `1` risk at or above `--fail-on` (default `high`), `2` usage error.
- The GitHub score and the journal categories are heuristics. Task categories come from simple keyword
  matching in English and Spanish, not from a language model.
- Hooks call `python3`. On Windows without a `python3` command the hooks do nothing (the plugin keeps working,
  without a journal); see the FAQ in the README.
- GitHub's search API allows few unauthenticated requests per minute; the script uses `gh` when it can and reports
  rate-limit errors in its output instead of failing silently.
- The scanner lowers findings of the rules "instruction injection" and "dangerous command" to `low` inside
  documentation files (README, CHANGELOG, `docs/`, `examples/`, `tests/`), because a README that *mentions* a
  dangerous flag is not an attack. Files the model reads (`SKILL.md`, `commands/`, `agents/`, `hooks/`,
  `references/`, `scripts/`) keep the full severity.

## Integrations

Every script prints JSON with a `schema_version` so other tools can read it. The data files, the schema and an
example with invented data are documented in [`docs/integration.md`](integration.md).

## Development

```bash
python3 -m unittest            # all tests, standard library only (one optional live check skips without internet)
python3 scripts/eval_categorize.py   # classifier quality: dev and test splits
python3 scripts/scan_skill.py skills/   # the plugin scans its own skills
python3 scripts/scan_skill.py examples/
claude plugin validate .       # validate the manifests with Claude Code itself
```

The tests cover the journal (including secret removal and the never-fail guarantee of the hooks), the search
score with simulated API responses, the scanner against a clean and a deliberately malicious invented sample in
`tests/fixtures/`, the manifests, and the hook commands run through a shell. CI runs them on Ubuntu, macOS and Windows with Python 3.10 to 3.14, plus ruff.

```text
.claude-plugin/   plugin.json, marketplace.json
hooks/            hooks.json
skills/           critical-thinking, ct-profile
commands/         ct.md
scripts/          journal.py, classify.py, eval_categorize.py, search_github.py, index.py, build_index.py, eval_search.py,
                  reputation.py, scan_skill.py,
                  report.py, compare.py, compare_results.py, offer.py, stats.py, report_html.py
examples/         utils-fix trial, its results and report-example.html
tests/            unittest suite and fixtures (a simulated Claude), data/prompts_eval.jsonl
docs/             reference.md, glossary.md, glossary.es.md, integration.md, images/
```

## Roadmap

- Optional integration with Snyk agent-scan as a second opinion next to the
  built-in scanner.
- More registries and sources beyond GitHub and the open skills registry.
- A score learned from your profile: weight candidates by the task types and publishers you accept.
- Journal rotation and a `purge` command.
- Better local discovery of installed skills and plugins through a dedicated script.

## License

[MIT](../LICENSE) (c) 2026 Santiago Guardado Cabral.
