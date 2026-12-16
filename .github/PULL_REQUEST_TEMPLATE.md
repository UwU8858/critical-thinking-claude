## What and why

## Checklist
- [ ] `python -m unittest` passes and `ruff check .` is clean
- [ ] A bug fix comes with a test that fails without the fix
- [ ] Classifier change: `python scripts/eval_categorize.py` still shows macro F1 >= 0.93 on `test`
- [ ] JSON field names are unchanged (new fields are fine); `schema_version` stays 1
- [ ] CHANGELOG.md updated
