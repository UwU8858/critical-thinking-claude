---
description: Check whether a skill, plugin or repository already solves a task, check the candidates for safety, optionally test one against using nothing, and recommend
argument-hint: <task you want to build or solve>
---

Run the full critical-thinking flow for this task: $ARGUMENTS

Use the `critical-thinking` skill and follow its steps from start to finish in one go:

1. Say what is being built and detect the category (steps 2 and 3: what is already installed).
2. If nothing installed covers it, search outside (step 4) and check every candidate with the scanner and its
   reputation (step 5). Never offer or recommend `unknown` or `stale` candidates unless I ask.
3. If at least one safe candidate is a skill or plugin, create an offer (nothing runs yet) and tell me in one line:
   "Found X (stars, updated, license) for this. Want to see the difference? It costs about $Y", with the command to
   run it. Only if I say yes, run it with `--yes`, then give me the path of `report.html` and summarize it
   honestly, including the sample size (step 6).
4. Finish with one direct recommendation, save it (step 7), and say what you could not verify.

If no task was given, ask me for it in one line. Do not install anything on your own.
