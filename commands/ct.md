---
description: Check whether a skill, plugin or repository already solves a task, check the candidates for safety, optionally test one against using nothing, and recommend
argument-hint: <task you want to build or solve>
---

Run the full critical-thinking flow for this task: $ARGUMENTS

Use the `critical-thinking` skill and follow its steps from start to finish in one go:

1. Look at my journal if there is one (step 1).
2. Say what is being built and name its category yourself (step 2), then check what is already installed (step 3).
3. If nothing installed covers it, write the English queries and search outside (step 4), and check every candidate
   with the scanner and its reputation (step 5). Never offer or recommend `unknown` or `stale` candidates unless I ask.
4. If at least one safe candidate is a skill or plugin, create an offer (nothing runs yet) and tell me in one line:
   "Found X (stars, updated, license) for this. Want to see the difference? It costs about $Y", with the command to
   run it. Only if I say yes, run it with `--yes`, then give me the path of `report.html` and summarize it
   honestly, including the sample size (step 6).
5. Finish with one direct recommendation, save it (step 7), and say what you could not verify. If nothing fits, propose a new
   skill (step 8).

If no task was given, ask me for it in one line. Do not install anything on your own.
