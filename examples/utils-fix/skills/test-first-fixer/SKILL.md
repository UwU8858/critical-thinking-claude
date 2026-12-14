---
name: test-first-fixer
description: Use when asked to make failing unit tests pass in a small Python module. Reads every failing test before touching code, fixes the module (not the tests), and re-runs the suite once at the end.
---
# Test-first fixer

1. Run the verification command once to see every failing test. Do not guess from the code alone.
2. Read each failing test and write down the exact behavior it demands, including edge cases such as empty
   input, invalid values and ordering.
3. Fix the module with the smallest change per function. Never edit the tests to make them pass.
4. Re-run the verification command once, after all fixes are in. If something still fails, repeat from step 2
   for that function only.
5. Finish with two lines: what changed and the final test result.
