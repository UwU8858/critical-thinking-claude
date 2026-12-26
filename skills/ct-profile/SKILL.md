---
name: ct-profile
description: Shows what the local task journal has learned about the user's work: frequent task types, most-used skills, gaps where a new skill would help, and suggestions for their profile. Use when the user asks about their usage profile, their habits, or which skills they should add or create.
---

# Profile from the local journal

The journal lives only on this machine, in `~/.critical-thinking/`. Hooks fill it with a short,
secret-scrubbed note of each task and each skill used. By default a task is stored without its text
(only task types, length and date); the user can keep redacted text with `CT_JOURNAL_TEXT=on`. Saved recommendations
and test offers do keep one generic line about the task. Nothing is uploaded.

## Steps

1. Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/journal.py" summary` (add `--days 30` for a recent view).
   Use `python` if `python3` is not available.
2. If `prompts` is 0, explain that the journal is empty or switched off (`CT_JOURNAL=off`) and stop.
   If `prompts` is below 10, say the picture is still thin.
3. Present, in this order and briefly:
   - **Frequent task types**: `task_types`, with the share of each.
   - **Most-used skills**: `top_skills`. Mention when none have been used.
   - **Gaps**: `gaps` lists task types that kept coming up in sessions where no skill ran.
     These are the best candidates for a new skill.
   - **Suggestions**: `suggestions`, rephrased for this user.
4. Offer next steps: run the `critical-thinking` skill for one gap to look for an existing skill,
   or draft a new skill for it.
5. For the full picture including recent recommendations and scan results, run
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/report.py"`.

## Rules

- `top_keywords` is empty when no prompt text is stored (the default); say so (see `keywords_note`) and
  offer `CT_JOURNAL_TEXT=on` only if the user wants keyword detail. Never turn it on yourself.
- Describe patterns; do not quote raw journal text back unless the user asks for it.
- To share data, suggest `journal.py export --anonymize` (drops task text and hashes project names).
- To erase everything, tell the user to delete the `~/.critical-thinking/` folder.
