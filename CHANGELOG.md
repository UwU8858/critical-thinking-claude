# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed
- The security scanner no longer hangs on a line that starts like a permission list (`deny:`, `ask:`,
  `disallowed-tools:`) but does not end like one. A 30-letter line used to never finish; items in such a list must
  now be separated by a comma or a space. Covered by a timing test and a quick random-input test.

## [0.7.2] - 2026-12-26

Fixes from a second independent review (function, security, code and content). No new features. JSON files only gain
fields and values (`schema_version` stays 1); every fix has a test that reproduces the problem.

### Security scanner (`scan_skill.py`)
- **Nothing it did not read is silent.** Bundled dependency folders (`node_modules`, `venv`, `.venv`) and nested
  `.git` folders are scanned and reported; binaries, archives, files cut at 2 MB, links to folders and git hooks each
  produce a finding. Zip and tar archives are read in memory. Before, a skill could hide its payload in
  `node_modules` and come out with risk `none`.
- A NUL byte or a UTF-16 file no longer makes a script disappear from the scan.
- Everyday spellings are found: `rm -rf` with the path first or split across lines, `curl ... | /bin/sh`,
  `sh -c "$(curl ...)"`, `bash <(curl ...)`, download to a file and run it.
- `allowed-tools` that pre-approve the shell, and commands a skill runs when it loads (`` !`...` ``), are reported.
- Documentation that `SKILL.md` tells the model to read is scanned like the skill itself, not lowered.
- Every rule runs in time proportional to the line: an 800 KB minified line takes under a second (it took minutes).
- On Windows with redirected output, a result that quoted a character outside the console's code page (a minus
  sign, Chinese text) ended in a traceback instead of a result. Every script now prints UTF-8.
- Fewer false alarms: in 146 real skills the count of `high` went from 14 (all false) to 0. Interface rules ("don't
  show the user a spinner"), deny lists, quoted attack examples in defensive text, localhost and well-known
  installers are no longer `high`.

### Measured test (`compare.py`)
- Claude can read and write **only inside the test folder** (path-scoped rules, the block-outside settings and deny
  rules for credential files). Before, a candidate could have Claude read `~/.ssh` and leave it in the stored output.
  Checked once with Claude Code 2.1.358: a read outside the folder is refused.
- The tested copy of a candidate loses its `allowed-tools`, and its load-time shell commands are switched off.
- Claude and the verification command get a short list of environment variables instead of yours
  (`CT_TRIAL_ENV` adds more); secret-looking values are cut out of what is stored.
- Files that look like secrets (`.env`, private keys, `.npmrc`) are not copied from a seed folder (`seed_left_out`),
  and an offer stores its instruction with secrets cut out.
- A run in which Claude itself failed (not logged in, API error) measured nothing: it is left out of the numbers,
  the result is "could not be measured", the test stops after two such runs and exits with code 7 and `ok: false`.
  Before, the report said "do not install anything" as if it had measured something.
- A cheaper candidate is called cheaper only with 5 runs per arm or more (with 1 or 2, two identical sides came out
  "surely cheaper" by chance), and weak evidence now reads "no conclusion yet" instead of "do not install".
- The report shows errors at the top, and on a phone its tables become cards instead of being cut off.
- `--cost-per-run` and `--budget-per-run` must be above 0.
- The docstring and the docs now say what the test does **not** contain: the verification command runs whatever is
  in the test folder, with network access.

### Journal
- Redaction also hides a Bearer token after `Authorization:`, JSON keys, Spanish words (`contraseña`, `clave`), "the
  password is X", command-line flags (`--password X`, `mysql -pX`, `curl -u`), URLs with a password and no user,
  `AccountKey=`, chat bot tokens, CURP, RFC and telephone numbers. It runs in milliseconds on a 20 000-character line.
- A journal line of the wrong shape, `options` that are not a list or an absurd `--days` no longer print a traceback.

### Search
- Descriptions and topics are text written by strangers: invisible characters are removed, a result whose text
  reads as instructions to an AI is marked `suspicious` with its description withheld, and the skill tells Claude
  that search output is data, never instructions.
- With `--task` alone, only public words go to GitHub (technologies, everyday software words and words several index
  entries use); a client's name stays on the machine. With Claude's queries nothing changes: precision@5 on the
  holdout stays 0.591 and at least one useful 0.957. With `--task` alone the recorded score moves from 0.524 to
  0.515, partly because 10 of the new queries have no recorded answer.
- A marketplace name alone no longer makes a candidate `official`: the bundled catalog must list it.
- A plugin listed in a marketplace is marked `stars_of: marketplace` and its trust says whose numbers they are; the
  index builder records when a plugin's code lives in another repository (used from the next index refresh).
- The cache tells `--no-index` and `--no-catalog` apart.
- The skill no longer suggests `npx skills find`, which downloads and runs a third-party package.

### Documentation
- README, SECURITY and the reference say what is stored (a recommendation and an offer keep one line about the
  task), what uses the network, that choosing uses normal Claude usage, how "useful" was judged, and that the
  project is not affiliated with Anthropic. Spanish glossary added; small wording and number fixes.

## [0.7.1] - 2026-12-16

Fixes from an independent final evaluation. No new features; JSON files only gain values (`schema_version` stays 1).

### Fixed
- A test that depended on the real clock failed from 16 December (`reputation.py` CLI summary): the clock is fixed now.
- `search_github.py --brief` crashed with `KeyError: 'results'` when a search reported errors (no network, GitHub
  rate limit). It prints valid JSON and keeps the exit code.
- `compare` / `report`: with "not enough evidence" the last line no longer says "install X"; the recommendation is
  `inconclusive` ("no conclusion yet about X ... run more times").

### Security scanner (`scan_skill.py`)
An outside check showed it passed 3 of 4 hostile skills of a public test set. Now it:
- no longer skips `__pycache__` and marks `.pyc` / `.pyo` bytecode as high risk;
- has a rule for environment dumps (`os.environ.items()`, `dict(os.environ)`, `process.env` as a whole, `printenv`,
  `env |`, `/proc/self/environ`); with a network send in the same file it becomes an `exfiltration-chain`;
- reports hidden files and folders (names starting with a dot, apart from usual ones such as `.gitignore`);
- opens Office files (`.docx`, `.xlsx`, `.pptx` and macro variants) in memory and scans the text inside; macros and
  embedded binaries are high risk.
Tests use small invented samples. It is still a heuristic filter, not a guarantee.

### Search
- Copies of the same plugin in mirror marketplaces (same description, or same plugin name with a similar description)
  are reduced to the copy with most stars; the official catalog is never reduced. Same name with a different text is
  kept: it may be another plugin.
- With `--tech X`, at least three candidates that name the technology are kept even if they cover little of the
  phrase (marked `tech_match_only`; they still need the minimum trust). The WhatsApp case that hid a 8.1k-star
  repository is a test.
- Official catalog entries already faced the same relevance threshold; a test now says so.
- Measured on the recorded answers (holdout, Claude's queries): precision@5 0.602 to 0.591, at least one useful 0.957
  (same); on all 57 requests precision@5 0.534 to 0.532 and at least one useful 0.895 to 0.930. Claude's recorded choices: 0.701 (unchanged). Both are above the CI minimums.

### Honesty and repository
- `docs/reference.md` no longer says "57 hand-labeled": 57 requests, candidates labeled partly by hand and partly by
  Claude subagents. The 0.3.0 entry says 14 evaluation cases today (10 at the time, 4 added later).
- `CONTRIBUTING.md` lists the real checks (`ruff format --check`, `mypy`, `eval_search.py --min`) and the 0.90 threshold.
- CI also runs every Monday (`schedule`), so a calendar or dependency change shows up without a push.

## [0.7.0] - 2026-12-16

Recommends what helps: an offline index of about 20,000 candidates, and Claude chooses from them. Only **adds**
fields: `schema_version` stays 1, the `task` field of offers stays, the journal still keeps no prompt text by default.

### Search: measured on the holdout (23 requests never used for tuning)

| | precision@5 | at least one useful in the top 5 |
|---|---|---|
| 0.6.0 | 0.336 | 70 % |
| 0.7.0, script only | 0.602 | 96 % |
| 0.7.0, Claude chooses from the first 20 | **0.701** | **100 %** |

0.6.0 replayed on the same recorded answers with today's labels (with the old labels it scored 0.354 and 77 %).
Method, labels and limits: [docs/evals.md](docs/evals.md).

### Added
- **Candidate index** `data/index.jsonl.gz` (1.8 MB, 19,780 entries: skills, plugins, MCP servers): GitHub topics
  such as `claude-skills` and `claude-code-plugin`, curated lists with an open license and the plugin marketplaces of
  indexed repositories (one entry per plugin, `owner/repo:plugin`, with its `install` command). Metadata only, never
  the content of a skill. `scripts/index.py` searches it offline (BM25 with a light stemmer); its 50 best matches
  join the GitHub results (`source: "index"`). Without network the index still answers.
- `scripts/build_index.py` rebuilds it with `gh api` (or `GITHUB_TOKEN`), pausing between searches; `--check` fails
  after 30 days. The `refresh-index.yml` workflow rebuilds it monthly and opens a pull request with the holdout score
  (the repository must allow GitHub Actions to create pull requests).
- `search_github.py --brief`: the first candidates one per line, short, for Claude to read; results carry `kind`.
- `eval_search.py --picks` scores what Claude chose from the first 20 candidates (recorded in
  `tests/data/search_eval/rerank_picks.json`) and fails `--min` when a pick is no longer in the current pool;
  `--export-pools`, `--no-index`, `--index`. `eval_categorize.py --predictions` scores recorded categories.
- Recommendation entries accept an optional `categories` list.

### Changed
- **Claude chooses.** Step 4 of the skill runs the search with `--limit 20 --brief` and asks Claude to keep at most
  five candidates that do the job, best first, or say that nothing fits; the script's order is only a first guess.
- **Claude names the category** (step 2) and passes it with `--category`; then the rules no longer pick the search
  terms. On the `external` split Claude scores macro F1 0.941 against 0.685 for the rules, which stay for the
  journal hook.
- `tests/data/search_eval/responses.json` is now `responses.json.gz`, pruned to what the measurements use (1.5 MB,
  was 9 MB); the summary is identical. 940 new candidates were labeled (see `docs/evals.md`).

## [0.6.0] - 2026-12-16

Better search results, measured; a journal that keeps no prompt text by default; type checks and format checks in CI.
Everything only **adds** fields: `schema_version` stays 1 and no JSON field was renamed or removed. Readers of the
journal must not expect `text` on prompt entries any more (it is optional, see below).

### Search: measured, and better (still short of the goal)
- **How it is measured.** `scripts/eval_search.py` replays GitHub answers recorded once
  (`tests/data/search_eval/responses.json`) for 57 requests in Spanish, English and both (15 from an outside review,
  42 new), with every candidate labeled by hand from its name, description and topics only (`labels.json`, by
  reviewers who did not see any ranking). It reports precision@5: useful results among the first five, divided by the
  number shown, or by the number of useful results known if that is smaller than five and more were missed (useful
  results the default trust policy hides, such as a 3-star repository, are not counted as missed). It also reports
  useful@5: the share of requests with at least one useful result among the first five. The
  requests are split once with a fixed seed: `dev` (34) for tuning, `holdout` (23) never used for tuning. No network.
- **Numbers** (precision@5; "task" = only the request, "claude" = with the English queries Claude writes under the
  skill's instructions):

  | split (requests) | mode | 0.5.0 p@5 | 0.6.0 p@5 | 0.5.0 useful@5 | 0.6.0 useful@5 |
  |---|---|---|---|---|---|
  | dev (34) | task | 0.124 | 0.235 | 0.364 | 0.545 |
  | dev (34) | claude | 0.165 | 0.431 | 0.364 | 0.788 |
  | holdout (23) | task | 0.226 | 0.322 | 0.545 | 0.727 |
  | holdout (23) | claude | 0.210 | **0.354** | 0.545 | **0.773** |

  The goal was 0.70 precision@5 on the holdout; it is not reached. Even a perfect reordering of what GitHub and the
  catalog return would score about 0.71 there, so the next step is finding better candidates, not ranking them.

  CI fails if the holdout precision with Claude's queries drops below 0.33.
- **Claude writes the search.** The skill now asks Claude for 2 or 3 short English queries and the technologies the
  request names, and passes them as `--query` (repeatable) and `--tech`. Without them, `scripts/intent.py` derives
  phrases from the request itself (technology plus job, job alone, category term), translating Spanish words.
- **A request with no category no longer fails.** "quiero sacar los precios de Mercado Libre..." was `other` and
  ended in a usage error; it now searches its own words (and is classified as scraping).
- **Curated catalog first.** `data/catalog.json` (335 entries from `anthropics/claude-plugins-official` and
  `anthropics/skills`, rebuilt with `scripts/build_catalog.py`) is searched offline and ranked with the GitHub
  results; its entries say `source: "catalog"`, `trust: "official"` and carry the `install` command.
- **Relevance before stars.** GitHub's best-match order instead of sorting by stars. Relevance (0..1) asks whether a
  result covers the *job* of the search phrases (their words that are not technologies), each word weighted by how
  rare it is among the results and generic words (`bot`, `tool`, `automation`) at 0.3: half from the best single
  phrase, half from all the phrases together, so a result that only shares "telegram bot" ranks below one that also
  covers "price alert". A result that names none of the request's technologies keeps half; one that does not look
  like an agent skill or plugin, 0.85; one low in GitHub's own order, down to 0.7. Category terms alone count at most
  0.6. Score = 100 x relevance x (0.7 + 0.3 x popularity / 100); catalog entries count popularity 70.
  `--min-relevance` stays 0.3.
- `authenticated` is now true when the search went through the `gh` session (`via: "gh"`), and a search without
  network says so in a readable `message` ("No network: could not reach GitHub ...") instead of a raw exception,
  and stops after two failed queries.
- Removed: the per-category topic queries and the fixed category term lists that searched "react native expo" for a
  SwiftUI app and "video editing" for audio noise.

### Journal: no prompt text by default (owner's decision)
- The prompt hook now stores only the task type, date, project, session and length (`chars`). The redacted text is
  kept only with `CT_JOURNAL_TEXT=on` or `"journal_text": true` in `~/.critical-thinking/config.json`. `CT_JOURNAL=off`
  still turns the journal off. Every reader (`summary`, `export`, `report.py`, the profile) works without `text`;
  old entries with text still read fine. Stated in the README's Install section.

### Task classifier
- Rules for terse engineer messages, error names, Spanish scraping verbs and more; removed rules that only existed to
  pass single test sentences ("clima", "pelicula", "helm chart"). A general non-software penalty (chess, feelings,
  my cat...) replaces them.
- A new `external` split (120 requests) was written and labeled by someone who never saw the rules, in other voices,
  and is never used for tuning; another outside set of 160 requests went into `dev`. Macro F1: dev 0.904 -> 0.968, test 0.944 -> 0.943, external 0.666 -> 0.685 (low: other writers
  phrase things the rules do not know; CI minimum 0.65).
  `eval_categorize.py --min-f1` fails CI below a minimum; `--errors` is refused for `test` and `external`.

### Code
- mypy runs in CI (57 errors fixed; `[tool.mypy]` in `pyproject.toml`), and `ruff format --check` too (the code was
  reformatted once, no behaviour change).
- `compare.py`: `load_trial` split into small checks; measuring a run moved to `scripts/measure.py` (re-exported).
- `reputation.lookup` without network returns a readable `message`.
- `eval_categorize.py --journal` with a path that is not a `.py` file gives a clear error.
- Fixed: English words ending in -er, -os or -ar (parser, server, photos) were dropped as Spanish when deriving search
  words.

### Docs, skills and project
- README: the Windows FAQ said nothing is skipped there; the POSIX permission and shell-hook tests are. Added the
  minimum Claude Code version (2.0.20, first with skills in plugins), a journal line and how to turn the journal off.
- Glossary: side (`arm`), result (`verdict`) and evidence, all under the one word "test".
- SKILL.md step 2 says what to do when the category is `other`; step 4 is the new search. `/ct` steps follow the
  skill's numbering.
- `evals/`: four implicit cases where the skill should fire without being asked to look for plugins (not run here).
- CI: `actions/checkout` 7.0.1 and `actions/setup-python` 7.1.0 (Node 24), pinned by SHA; search and classifier
  minimums; the search data is checked against `.gitignore`.
- GitHub releases for v0.2.0, v0.3.0, v0.3.1 and v0.4.0 (marked incomplete). 0.1.0 was never tagged.

## [0.5.0] - 2026-12-15

Fixes the findings of an independent review, adds five task categories and makes the documentation shorter. Everything
only **adds** fields: `schema_version` stays 1 and no JSON field was renamed or removed.

### Fixed
- **The budget was not a hard limit.** `budget_usd` was compared only with the up-front estimate, so real spending could
  pass it (an offer of $0.50 spent $0.60 with the simulated Claude). Now, before each run, `compare.py` adds what was
  already spent (an unknown cost counts as the per-run cap) to the cap of the next run and stops with a warning in
  `results.json` if the total could pass the budget. The per-run cap never exceeds the whole budget. Two tests.
- The journal stores redacted text, and the marker `[EMAIL]` (or `[REDACTED_KEY]`...) was classified as the `email`
  category. Markers are now dropped before classifying.
- Candidates dropped by the trust check before the scan were stored with `risk: "none"` and `kind: ""`, which read as
  "scanned and clean". They now have `risk`, `score` and `kind` as `null` and a new `scanned: false`.
- GitHub search ranked by popularity only (a PDF request put SEO repositories in the top five). The score now
  multiplies in a `relevance` (name, description and topics against your English query, the category terms and the
  words and word pairs of the request itself), and results below `--min-relevance` (0.3) are hidden
  (`hidden_by_relevance`).
- `scan_skill.py` false positives: findings of the rules "instruction injection" and "dangerous command" inside README,
  CHANGELOG, `docs/`, `examples/` and `tests/` are lowered to `low`; a code-review sentence such as "retry logic that
  gives up without informing the user" is `medium`, not `high`. An official candidate flagged `high` now says it is
  probably a false positive.
- Unclosed `HTTPError` objects in the tests raised `ResourceWarning`.

### Added
- Five task categories (20 in total): `mobile`, `ai-llm`, `media`, `translation` and `user-research` (usability tests,
  personas, simulated users: "simular usuarios con agentes para probar mi herramienta" used to be classified as
  debugging and testing). 73 invented requests added to `tests/data/prompts_eval.jsonl` (598 in total). Test split
  macro F1: 0.944.
- `search_github.py` uses `gh api` when the GitHub CLI is logged in (30 searches a minute) and runs at most four
  queries instead of seven, so the unauthenticated limit of 10 a minute is not hit by the second search.
- `evals/`: ten activation cases for `claude plugin eval` (six where the skill should fire, four where it should not); four more were added later, so there are 14 today.
- `.claude-plugin/icon.png`, `SECURITY.md`, `CONTRIBUTING.md`, issue and pull request templates, Dependabot, ruff
  (`pyproject.toml`), `docs/glossary.md`.
- CI: Ubuntu, macOS and Windows with Python 3.10 to 3.14, actions pinned by commit SHA, ruff, the classifier check, and
  a check that `.gitignore` cannot hide a file under `tests/` (what broke 0.4.0).
- GitHub releases for v0.4.1 and v0.5.0.

### Changed
- `skills/critical-thinking/SKILL.md` went from 202 to about 60 lines of plain steps; the heavy parts moved to
  `skills/critical-thinking/references/`. Step numbers changed (the measured test is step 6, recommend is step 7).
- The README is 77 lines (it was 340): what it does, the report, install, a real example, FAQ, links. The long text is
  in `docs/reference.md` and `docs/reference.es.md`.
- `compare.py` (845 lines) is split: everything about storing results moved to `scripts/compare_results.py`
  (re-exported from `compare.py`).
- Wording for users says "test" where it said "trial" (the JSON names are unchanged).

## [0.4.1] - 2026-12-15

### Fixed
- The evaluation dataset `tests/data/prompts_eval.jsonl` was missing from the 0.4.0 commit and tag (the `*.jsonl`
  ignore rule hid it), so CI failed on the classifier tests. It is tracked now, with an exception in `.gitignore`.
  No code changed; use 0.4.1 rather than the 0.4.0 tag.

## [0.4.0] note

The 0.4.0 release came out **incomplete**: its commit lacked the evaluation dataset, so CI was red and the classifier
tests failed. Its Git tag points at that commit and cannot be moved (published tags are never rewritten); use 0.4.1 or
later. The notes of 0.4.0 below describe what it was meant to contain.

## [0.4.0] - 2026-12-15

Better task detection and a trust check on everything that gets offered. Everything here only **adds** fields, files
and commands: `schema_version` stays 1 and records written by older versions still read and display fine.

### Added
- `scripts/classify.py`: the task classifier, rewritten. It lower-cases and strips accents (`diseño` = `diseno`), matches
  word stems (`prueb*`), two-word phrases (`base de datos`, `pull request`), gives each rule a weight (one strong word,
  or two weak ones, to fire) and has exclusion lists for traps (`prueba esta idea` is not testing, `la página 3 del PDF`
  is not front-end). Spanish, English, spanglish, typos and very short requests (`ya jala?`) are covered.
  `journal.categorize` now calls it, so old journal entries are re-read with the better rules.
- Four new categories: `documents` (PDF, Word, Excel, slides), `email`, `marketing-copy` and `scraping`.
- Each category has English search terms (`classify.SEARCH_TERMS`), because repositories are in English. `journal.py
  classify "<request>"` prints the categories and the terms; `gaps` in the profile summary carry `search_terms`.
- `tests/data/prompts_eval.jsonl`: 525 invented requests with their correct categories, split 60 % dev / 40 % test with
  a fixed seed (20261215), and `scripts/eval_categorize.py` (precision, recall and F1 per category, macro average,
  `--json`, `--split`, `--errors` for dev only, `--journal` to measure an older `journal.py`).
  Test split, macro F1: 0.430 (0.3.1) to 0.934.
- `scripts/reputation.py`: stars, forks, last push, archived, license, owner type, creation date and open issues of a
  GitHub repository, from `gh api` when the GitHub CLI is logged in and from the public API (no token) otherwise;
  5 second limit, 24 hour cache in `~/.critical-thinking/cache/`, `unknown` instead of an error when offline, rate
  limited (403/429) or the answer is broken. A `trust` level: `official` (official Anthropic marketplace or
  `anthropics/*`), `established` (100+ stars, pushed in the last 12 months, not archived, licensed), `emerging` (20 to
  99 stars and active), `unknown` (under 20 stars or no data) and `stale` (archived or no push for 18 months).
  The thresholds are constants at the top of the file.
- `search_github.py`: `--task "<request>"` and `--category` search with the category's English terms (the query becomes
  optional), every result has `trust` and `trust_reason`, `--min-trust` hides weaker results (default `emerging`,
  `hidden_by_trust` says how many), and answers are cached for 24 hours (`--refresh`, `--no-cache`).
- Offers: every candidate carries `stars`, `pushed_at`, `license`, `owner_type` and `trust` (plus `repo`, `installed` and
  `trust_reason`). `unknown` and `stale` candidates are not offered: they go to `excluded` with the reason, unless they
  are already installed (`"installed": true`) or official. `offer.py create --min-trust`, `CT_MIN_TRUST` and
  `"min_trust"` in `~/.critical-thinking/config.json` change the bar. The offer message shows the stars: "Found X
  (★ 1.2k, updated 2 weeks ago, MIT) for this." `report.py --json` carries the same fields and a `trust_policy` block.
- Recommendations (`journal.py log-recommendation`) accept the optional `stars`, `pushed_at`, `license`, `owner_type`
  and `trust`.
- The skill tells Claude to search with the detected category and its terms, to state stars, last update and trust for
  every option and not to recommend `unknown` or `stale` ones unless the user asks.
- Tests: 289 in total, including the classifier, the evaluation thresholds, the reputation logic with simulated network
  failures, and an optional live check against three public repositories (skipped without internet).

### Changed
- `search_github.py` hides results below `emerging` by default (use `--min-trust stale` for the old behaviour).
- The `no candidate left` error of `offer.py create` (exit 4) now also covers the trust check.

## [0.3.1] - 2026-12-15

### Fixed
- `~/.critical-thinking` is now created with mode 700 whatever the umask (before, a first run left it at 755 while
  its subfolders were 700). A folder that already exists with looser permissions is left unchanged and a single
  warning goes to stderr.
- `offer.py run ID --yes` accepts `--budget-per-run`, like `compare.py`, and passes it to `--max-budget-usd`.

## [0.3.0] - 2026-12-15

Offers and visible results. Everything here only **adds** fields, files and commands: `schema_version` stays 1.

### Added
- `scripts/offer.py`: comparison offers. `create` (JSON on stdin) builds a ready-to-run `trial.json` (3 runs, `haiku`
  by default) in `~/.critical-thinking/offers/<id>/` from the current task, the baseline and up to 3 scanned
  candidates (high-risk ones never enter), appends a `"type":"offer"` record to `offers.jsonl` and prints "Found X
  for this. Want to see the difference? It costs about $Y". `list`, `show`, `dismiss` and `run <id> [--yes]`
  (without `--yes` it only prints the estimate). Statuses: `pending`, `running`, `done`, `dismissed`, `failed`.
- `compare.py` stores what each option produced, per run, under the results folder: the diff against the start
  (`runs/<option>/<run>/diff.patch`, 200 KB cap, marked truncated), the list of changed files and the tests that
  passed and failed. Design trials (`"kind": "design"` with an `entry` such as `index.html`) also keep a copy of the
  html, css, svg and image files the run produced in `artifacts/<option>/<run>/` (size caps; nothing executable).
  All paths in `results.json` are relative and validated against `..` and symbolic links (`scripts/safepath.py`).
- `compare.py` writes `progress.json` while it runs (option, run, state, elapsed time and accumulated cost) and
  updates the status of the offer it came from.
- `report.py` adds `offers` and, in each comparison, `results_path` and `progress_path`.
- `report_html.py` adds the section "What each option produced": diff, files and tests per option and, for design
  tasks, the page in an `<iframe sandbox>` without scripts, with a restrictive CSP.
- The `critical-thinking` skill and `/ct` create an offer when they recommend something and never run it without a yes.

### Fixed
- Temporary run folders are named after a safe version of the option name.

## [0.2.0] - 2026-12-14

Comparison mode: measure what a candidate changes against using nothing.

### Added
- `scripts/compare.py`: runs a small trial (`trial.json`) of baseline versus candidate skills or plugins in
  isolated temporary copies of a seed project, with `claude -p` limited to Read, Edit, Write, Skill and Bash
  restricted to the verification command. Records success, duration, cost and tokens, files and lines changed
  and the diff. Every candidate is scanned first and high-risk ones are never run. Nothing runs without
  `--yes`; without it the script prints the estimate and exits with code 3. The Claude command can be replaced
  with `CT_CLAUDE_BIN` for tests.
- `scripts/stats.py`: Wilson intervals for success rates, bootstrap intervals (fixed seed) for duration and
  cost and for differences against the baseline, Fisher exact test, an estimate of the runs needed to detect the
  observed difference, and honest verdicts ("clear improvement", "worse", "not enough evidence").
- `scripts/report_html.py`: one self-contained HTML report (no JavaScript, no external resources, light and dark
  themes) with hand-made SVG charts, a verdict table, side-by-side diffs and a closing recommendation line.
  English and Spanish.
- Optional step 5 in the `critical-thinking` skill ("Compare against doing nothing") and the `/ct <task>` command
  that runs the whole flow in one go, asking permission before spending anything.
- `report.py --json` now includes the latest `comparisons`; recommendation options accept an optional
  `evidence` field. New document kinds `comparison-result` and `comparison-estimate`, documented in
  `docs/integration.md` (all `schema_version` 1; existing fields are unchanged).
- `examples/utils-fix`: a real trial (haiku, 2 runs per arm, about $0.02 in total) with its report and
  screenshots.

### Changed
- Skill steps after the safety check are renumbered (compare is 5, recommend is 6, create is 7).
- CI also scans `examples/` with `scan_skill.py`.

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

[Unreleased]: https://github.com/UwU8858/critical-thinking-claude/compare/v0.7.0...HEAD
[0.7.0]: https://github.com/UwU8858/critical-thinking-claude/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/UwU8858/critical-thinking-claude/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/UwU8858/critical-thinking-claude/compare/v0.4.1...v0.5.0
[0.4.1]: https://github.com/UwU8858/critical-thinking-claude/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/UwU8858/critical-thinking-claude/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/UwU8858/critical-thinking-claude/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/UwU8858/critical-thinking-claude/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/UwU8858/critical-thinking-claude/releases/tag/v0.2.0
