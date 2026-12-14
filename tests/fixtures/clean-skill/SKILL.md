---
name: csv-summarizer
description: Summarize a CSV file into a short table of column statistics. Use when the user asks about the shape or quality of a CSV.
---

# CSV summarizer

1. Ask which file to summarize if it is not obvious.
2. Run `python3 scripts/summarize.py <file>` and show the table.
3. Mention empty columns and obvious outliers.

Never modify the input file. See `.env.example` for the optional settings this skill reads.
