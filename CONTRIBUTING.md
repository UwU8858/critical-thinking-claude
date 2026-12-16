# Contributing

The plugin has no dependencies: Python 3.10+ and the standard library only. Please keep it that way.

## Run the checks

```bash
python -m unittest discover        # all tests, no network, no real Claude
pip install ruff && ruff check .   # lint
python scripts/eval_categorize.py  # classifier quality (dev and test splits)
claude plugin validate .           # manifest check
```

## Rules

- A bug fix needs a test that fails before the fix.
- JSON files other programs read (`offers.jsonl`, `trial.json`, `results.json`, `progress.json`, `report.py --json`)
  keep their field names. Adding a field is fine; renaming or removing one is not. `schema_version` stays 1.
- Tests never spend money or call a real Claude: use `tests/fixtures/fake_claude.py`.
- Never put real personal data, secrets or real names in tests, examples or screenshots.

## Add a case to the classifier dataset

`tests/data/prompts_eval.jsonl` has one JSON object per line:
`{"id": 598, "text": "an invented request", "categories": ["testing"], "split": "dev"}`.

1. Invent the request (Spanish or English, any style). Never paste a real one.
2. Use the next free `id`. Keep the split near 60 % `dev` / 40 % `test`.
3. Tune rules in `scripts/classify.py` against `dev` only (`python scripts/eval_categorize.py --split dev --errors`).
   `test` is the final number: do not read its mistakes.
4. Macro F1 on `test` must stay at or above 0.93.

## Adding a category

Add it to `SUGGESTIONS`, `SEARCH_TERMS` (English, at least three terms), `STRONG` and `WEAK` in `classify.py`,
and add 10 to 15 invented requests to the dataset in both splits.
