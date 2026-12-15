---
description: Check whether a skill, plugin or repository already solves a task, vet and test the candidates against using nothing, and recommend
argument-hint: <task you want to build or solve>
---

Run the full critical-thinking flow for this task: $ARGUMENTS

Use the `critical-thinking` skill and follow it from start to finish in one go:

1. Summarize the task and its key capabilities (step 1, including the detected category and its English search
   terms), and check what is already installed (step 2).
2. If nothing installed covers it, search outside with that category (step 3) and vet every candidate with the
   scanner and its reputation (step 4). Never offer or recommend `unknown` or `stale` candidates unless I ask.
3. If at least one safe candidate is a skill or plugin, create an offer with
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/offer.py" create` (a small trial: baseline plus the candidates) and tell
   me in one line: "Found X (★ stars, updated, license) for this. Want to see the difference? It costs about $Y", with the command to run it
   (`offer.py run <id> --yes`). It runs `compare.py` under the hood, which without `--yes` only prints the
   estimate. Ask me for permission. Only if I say yes, run it with `--yes`, then give me the path of
   `report.html` ("What each option produced") and summarize it honestly, including the sample size (step 5).
4. Finish with one direct recommendation, save it with `journal.py log-recommendation` (including the
   `evidence` field when a trial ran), and say what you could not verify (step 6).

If no task was given, ask me for it in one line. Do not install anything on your own.
