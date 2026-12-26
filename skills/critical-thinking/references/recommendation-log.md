# Saving a recommendation

Keep the text free of secrets, and write `task` as a generic one-liner about the job ("extract tables from PDF
reports"): no names of people or companies, no phone numbers, no health or other personal details. It is stored on
this machine even when prompt text is not. `outcome` is `reuse` (an option fits), `create` (you propose a new skill) or `none`
(the user decided something else).

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/journal.py" log-recommendation <<'JSON'
{"task": "<one-line task>", "categories": ["<category from step 2>"], "outcome": "reuse", "options": [
  {"name": "<name>", "kind": "plugin", "source": "<where from>", "url": "<link>",
   "signal": "<stars, growth, last update>", "stars": 1200, "pushed_at": "<ISO date>", "license": "MIT",
   "owner_type": "Organization", "trust": "established", "risk": "low", "why": "<one line>",
   "evidence": "<result of the test, or leave out>"}
]}
JSON
```

## New skill skeleton (step 7)

```
skills/<kebab-case-name>/SKILL.md
---
name: <kebab-case-name>
description: <when to use it, with the trigger words a user would say>
---
# <Title>
1. <first step>
2. <second step>
```
