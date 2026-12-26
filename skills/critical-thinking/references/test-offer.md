# Step 5 in detail: offering a measured test

Only when at least one candidate is a skill or plugin that passed step 5 with `none` or `low` risk, and the
user would otherwise have to guess. Do not run anything yet: **create an offer** (an offer is just a saved, not-yet-run test) and let the user decide.

1. **Create the offer.** Write a tiny, invented seed project (a few files, no real data, no secrets) and a
   verification command that **fails on the seed** and exits 0 when the task is solved (for example
   `python3 -m unittest`). For a design task add `"kind": "design"` and `"entry": "index.html"`. Then, using the
   candidates you already downloaded and scanned in step 5 (at most 3):

   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/offer.py" create <<'JSON'
   {"task": "<the user's task in one sentence>", "verify": "python3 -m unittest",
    "seed_files": {"app.py": "<tiny starting code>", "test_app.py": "<tests that fail on the seed>"},
    "candidates": [{"name": "<name>", "kind": "skill", "path": "<local folder>", "source": "<where from>", "url": "<link>"}]}
   JSON
   ```

   Add `"installed": true` to a candidate that is already installed on the machine, and `"marketplace":
   "<name>"` when it comes from a plugin marketplace. It builds a ready-to-run `trial.json` (3 runs per option,
   `haiku`) in `~/.critical-thinking/offers/<id>/`, looks up each candidate's reputation, drops any high-risk
   candidate and any `unknown` or `stale` one (they go to `excluded` with the reason; `--min-trust
   emerging|established` changes the bar), and prints a `message` and the estimate. Each candidate in the offer
   carries `stars`, `pushed_at`, `license`, `owner_type` and `trust`. Nothing runs and no credit is spent.
   Files that look like secrets (environment files, private keys) are never copied into the seed;
   `seed_left_out` lists them.
2. **Tell the user, in one line**, using the printed message, which already includes the stars: "Found X (★ 1.2k,
   updated 2 weeks ago, MIT) for this. Want to see the difference? It costs about $Y". Add the command that runs it:
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/offer.py" run <id> --yes`, and the one that declines it:
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/offer.py" dismiss <id>`. If they say no, run `dismiss` and move on.
   Running `offer.py run <id>` without `--yes` only prints the estimate again.
3. **Run only after an explicit yes.** Then run `offer.py run <id> --yes`. This spends the user's API credit and
   runs the candidate's files on their machine: say that a clean scan is not a guarantee and suggest a container
   for anything they do not fully trust. Claude can only read and write inside the test folder and gets none of
   the user's other tokens, but the verification command runs whatever is in that folder, with network access. The command keeps `progress.json` up to date in the offer's `results/`
   folder while it runs and updates the offer's status (`running`, `done` or `failed`).
4. **Show what each option produced.** Open or link `~/.critical-thinking/offers/<id>/results/report.html` (one
   file, no internet needed; the section "What each option produced" shows the diff, files and tests of baseline
   and each candidate, and a preview of the page for design tasks). Summarize it honestly: per candidate the
   success counts, the cost and time change, and the verdict. With 3 runs only a huge difference can be shown;
   if the verdict says "not enough evidence", say exactly that and do not oversell it. If the command exits
   with code 7 the test **could not be measured** (for example Claude is not logged in): report the error it
   prints, not a result.
5. **Keep the evidence** for the recommendation: pass it in the option's `evidence` field in step 7
   (for example `"trial 1/3 -> 3/3, 20 % cheaper, weak evidence, N=3"`). The trial itself is already saved in the
   local journal.

Never pass `--yes` on your own. For a hand-made trial (your own `trial.json`) the format is in
`examples/utils-fix/trial.json`, and `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/compare.py" <trial.json>` without
`--yes` prints the estimate and exits with code 3 without running anything.

If Claude is not installed on `PATH`, or the user says no, skip this step and recommend from the other steps.

