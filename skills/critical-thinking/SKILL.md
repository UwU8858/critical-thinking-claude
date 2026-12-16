---
name: critical-thinking
description: Use before building anything non-trivial (a feature, tool, integration, automation, bot, app or new skill), and whenever the user asks "is there already a skill or plugin for this?". Checks what is installed, searches GitHub and marketplaces, scans candidates for safety, can test one against using nothing, and recommends up to three options. Skip it for small edits and quick questions.
---

# Critical thinking: look before you build

Goal: do not rebuild what exists, and do not adopt something unsafe or a poor fit. The user wants a short
decision, not an essay. Scripts are in `${CLAUDE_PLUGIN_ROOT}/scripts/` (Python 3.10+, JSON output; use `python`
if that is how Python is installed).

## Steps

1. **Know the user (optional).** Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/journal.py" summary --days 90`.
   If the journal is empty or off, say so in one line and go on.

2. **Say what is being built.** Two or three lines, plus 3 to 6 capabilities it needs ("read PDFs", "extract
   tables"). Then detect the category from the user's own words (Spanish, English or mixed):
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/journal.py" classify "<request as written>"`.
   It returns `categories` and English `search_terms`. If the category looks wrong, name the right one yourself.
   If it returns `other`, that only means no known kind of task matched: go on, the search uses the request's own
   words and the queries you write in step 4.

3. **Check what is already installed.** Skill folders (`.claude/skills/`, `~/.claude/skills/`), `claude plugin list`,
   and the skills in the current session. If one covers the capabilities, stop and recommend it.

4. **Search outside.** First write the search yourself. Give 2 or 3 short English queries (2 to 4 words each)
   made of the words a repository that does this job would use in its name or description: the main technology
   plus the job first (`playwright e2e testing`), then the job alone (`end-to-end testing`), then a broader or
   alternative wording. Do not include words like skill, plugin, claude, tool, app or best. Also list the
   technologies, services and file formats the request names (`playwright`, `mercado libre`, `pdf`). Then:
   - GitHub and the curated catalog: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/search_github.py" --query "<query 1>"
     --query "<query 2>" --tech "<tech1>,<tech2>" --task "<request as written>" --limit 8`.
     It searches an offline catalog of the official Anthropic marketplaces first (`source: "catalog"`, trust
     `official`), then GitHub. Results are ordered by relevance to your queries and the request first, then by
     stars and activity; results below relevance 0.3 or below trust `emerging` are hidden (`hidden_by_relevance`,
     `hidden_by_trust`). Cached for 24 hours. If it prints a `message` (for example no network), tell the user.
   - `npx skills find <query>` (skip quietly if missing);
   - `claude plugin marketplace list`, then read each marketplace's plugin list.
   Drop archived, abandoned or unrelated results. If nothing fits, try once more with other wording.

5. **Check every candidate before recommending it.** Scan it, read it, look up its stars and last update. Never run
   it to find out. A `high` scan or an `unknown`/`stale` trust level means: do not recommend it unless the user
   asks. Details, the trust table and what to do with an official source flagged `high`:
   `references/trust-and-vetting.md`.

6. **Test it against nothing (optional).** Only for a skill or plugin that passed step 5 with `none` or `low`
   risk. First create an offer (nothing runs, nothing is spent), tell the user in one line what it would cost,
   and wait. Run it only after an explicit yes. Never pass `--yes` yourself. If the report says "not enough
   evidence", say exactly that. Full commands: `references/test-offer.md`.

7. **Recommend, at most three options.** For each: what it is and where it comes from, why it fits and what it
   misses, stars, last update, license, publisher and trust level, the scan result, the test result if you ran
   one, and how it fits this user. Never recommend `unknown` or `stale` unless asked. End with one clear choice:
   reuse option N, combine, or create something new. Save it with `references/recommendation-log.md`.

8. **If nothing fits, propose a new skill.** Offer a skeleton (see `references/recommendation-log.md`), list the
   files it needs and what you would test, and ask before creating it.

## Rules

- Be honest about what you could not check (offline, rate limits, no `npx`).
- Never install anything on your own: recommend, then let the user decide.
- Never run a test without the user's explicit yes. An offer is only an offer.
- Prefer a small, well-kept existing thing over building, and building over adopting what you could not check.
