# How good are the recommendations? (measured in 0.7.0)

Everything here can be reproduced offline from files in this repository. Numbers are for the **holdout** split, the
23 requests never used for tuning, unless said otherwise.

## Summary

| Holdout (23 requests) | precision@5 | At least one useful in the top 5 |
|---|---|---|
| 0.6.0 (script, GitHub and catalog) | 0.336 | 70 % |
| 0.7.0, script only (adds the index) | 0.602 | 96 % |
| 0.7.1, script only (mirrors removed, technology safety net) | 0.591 | 96 % |
| **0.7.0, Claude chooses from the first 20** | **0.701** | **100 %** |

The 0.6.0 row is the old `search_github.py` replayed on the same recorded answers and today's labels
(`--impl`); with the labels of 0.6.0 it scored 0.354 and 77 %. On the 34 `dev` requests, used for tuning, the same
rows are 0.309 / 56 %, 0.488 / 85 % and 0.577 / 81 %.

## What is measured

**57 requests** (`tests/data/search_eval/prompts.jsonl`) in Spanish, English and both: 15 from an outside review and
42 written for the evaluation, split once with a fixed seed into `dev` (34, for tuning) and `holdout` (23). Each has
the 2 or 3 English queries and the technologies Claude wrote for it under the skill's instructions, before seeing any
result.

**Labels** (`labels.json`): every candidate that reached the first 20 of any measured version is marked from its
name, description and topics only: 2 made for this task, 1 useful for it, 0 not useful. A candidate counts as useful
with 1 or 2.

- **precision@5**: useful results among the first five, divided by the number shown, or by the number of useful
  results known for that request if that is smaller than five and more were missed. So showing fewer does not help
  when more useful candidates exist, and showing nothing scores 1 only when nothing useful is known. Useful
  candidates the trust policy hides (fewer than 20 stars, no push for a year) are not counted as missed.
- **At least one useful in the top 5** (`useful@5` in the scripts): the share of requests with at least one useful
  result among the first five, among the requests where a useful candidate is known.

## Where the candidates come from

`data/index.jsonl.gz` (1.8 MB, 19,780 entries: 10,232 skills, 6,143 plugins, 1,343 MCP servers and 2,062 other
repositories) is built by `scripts/build_index.py` from public sources only:

- GitHub search by topic (`claude-skills`, `claude-skill`, `claude-code-skills`, `agent-skills`, `anthropic-skills`,
  `claude-code-plugin(s)`, `claude-plugin(s)`, `claude-code-subagents`, `claude-code-agents`,
  `claude-code-commands` and close variants) with at least 20 stars, the broad topics `claude-code` and
  `mcp-server` with at least 100, and three keyword searches; all with a push in the last 18 months and not archived.
- Repositories linked from six curated lists that have an open license (lists without one are skipped).
- The `.claude-plugin/marketplace.json` of indexed plugin repositories with 100 or more stars: 3,580 plugins, one
  entry each (`owner/repo:plugin`, with the command to install it). The official marketplace stays in
  `data/catalog.json`.

Each entry keeps metadata only: name, kind, description (160 characters), up to six topics, stars rounded down to
two significant digits, month of the last push and of creation, license, fork flag. Never the content of a skill.
When the 2 MB budget is reached, entries found only through the broad topics are dropped first, fewest stars first.
The search reads it offline: BM25 over name, description and topics with a light English stemmer; the 50 best
matches join the GitHub results before ranking. A monthly workflow (`refresh-index.yml`) rebuilds it and opens a pull
request with the holdout score in its description.

## The two halves of the search

1. **Script (deterministic, measured in CI).** `search_github.py` gathers candidates from the index, the official
   catalog and GitHub, and orders them by how well their name, description and topics cover the job words of
   Claude's queries, then by stars and activity. `python3 scripts/eval_search.py --split holdout --mode claude`
   replays recorded GitHub answers (`responses.json.gz`), with no network.
2. **Claude chooses (in the session).** The skill asks Claude to read the first 20 candidates (`--brief`) and keep at
   most five that would do the job, best first, or say that nothing fits. No separate paid call is made for it
   (Claude is already in the session), though reading the candidates uses some of the session's normal usage. It cannot run in CI, so it was measured **once**: Claude Sonnet subagents, each playing
   "Claude in the session", received the request and the 20 recorded candidates, with step 4 of the skill as their
   only instruction, no network and no labels. Their choices are stored in `tests/data/search_eval/rerank_picks.json`
   and scored with the same labels: `python3 scripts/eval_search.py --split holdout --picks
   tests/data/search_eval/rerank_picks.json`. CI checks that score, so a change to the labels cannot quietly move it.

### Results

| Holdout (23) | precision@5 | At least one useful in the top 5 |
|---|---|---|
| 0.6.0 script | 0.336 | 0.696 (16 of 23) |
| 0.7.0 script, rule-based queries (`--task` only) | 0.513 | 0.913 |
| 0.7.0 script, Claude's queries | 0.602 | 0.957 (22 of 23) |
| 0.7.1 script, Claude's queries | 0.591 | 0.957 (22 of 23) |
| 0.7.0, Claude chooses (picks recorded on the 0.7.0 candidates, unchanged in 0.7.1) | **0.701** | **1.000 (23 of 23)** |

0.7.1 removes copies of the same plugin listed by several marketplaces. The precision@5 of the script went down
(0.602 to 0.591 on the holdout) because copies that were useful were counted twice; the useful result
did not change, and on `dev` and on all 57 requests "at least one useful" went up (0.853 to 0.912 and 0.895 to
0.930). Two candidates that the technology safety net brought back are not labeled yet and count as not useful.

The index is what moved the script: six live GitHub searches return few of the candidates that would do the job,
and 296 of the 328 useful candidates now known for the holdout requests are in the index (many were only found
because the index brought them, so this share flatters it). Claude's choice then removes most of what only shares a word with the
request. Tuning used `dev` only; the holdout was scored once with the frozen code.

**Labels for the new candidates.** The index brought 940 candidates no one had labeled. They were labeled by Claude
Opus subagents from name, description and topics, with the written rubric and 226 already-labeled candidates mixed in
without telling them. On those 226 they matched the earlier label 82 % of the time exactly and 87 % on useful or
not; when they disagreed they were stricter (25 useful candidates called not useful, 4 the other way), so the new
labels tend to understate. The labelers never saw any version's ranking or Claude's choices.

## Task category: rules against Claude

The journal hook cannot ask the model, so it keeps the rule-based classifier (`classify.py`). In the skill, Claude
now names the category itself. Both were measured on the `external` split of `tests/data/prompts_eval.jsonl`: 120
requests written and labeled by someone who never saw the rules, never used for tuning.

| `external` (120 requests) | macro F1 | micro F1 | exact match |
|---|---|---|---|
| Rules (`classify.py`) | 0.685 | 0.619 | 0.417 |
| Claude (Sonnet, step 2 of the skill) | **0.941** | 0.927 | 0.825 |

Claude's answers are recorded in `tests/data/claude_categories_external.jsonl` and scored with
`python3 scripts/eval_categorize.py --split external --predictions tests/data/claude_categories_external.jsonl`.
So the skill passes Claude's categories with `--category`, and the rules no longer pick the search terms when Claude
is there.

## Limits

- **Small sample.** 23 holdout requests: one request more or less with a useful result moves "at least one useful"
  by 4 points. The 0.701 is just over the 0.70 target; read it as "about 0.7".
- **Claude's choice was measured once**, with Sonnet subagents and recorded candidates, not inside real sessions.
  A different model or a longer conversation can choose differently. The recorded choices only measure the ranking
  they were made on: if the script's first 20 change, `eval_search.py --picks --min` fails until they are recorded
  again.
- **Claude is sometimes too strict.** In `dev` it answered "nothing fits" for 6 of 32 requests; 5 of them had a
  useful candidate in the 20. That is why "at least one useful" is lower with Claude's choice than with the script in
  `dev` (81 % against 85 %). Saying "nothing fits" is the honest failure mode, but it is a miss.
- **Labels come from text, not from running the skills.** A candidate whose description promises the job counts as
  useful; nobody installed them. Most of the new labels were written by a model (see above).
- **The index ages.** It reflects GitHub on its build date (`generated_at` in its first line;
  `build_index.py --check` fails after 30 days). The monthly refresh needs the repository setting that lets GitHub
  Actions open pull requests; otherwise it only builds and reports.
- **Recorded answers.** Live GitHub search returns different results every day; the replay freezes one day so that
  versions can be compared.
