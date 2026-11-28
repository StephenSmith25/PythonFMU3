---
description: Rebuild the native wrapper and run the full test suite
argument-hint: "[pytest args, e.g. -k wrapper]"
---

1. Rebuild the wrapper for this platform:
   `cmake -S pythonfmu3/pythonfmu-export -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build --config Release`
2. Run `PYTHONFMU3_REQUIRE_FMPY=1 pytest pythonfmu3 $ARGUMENTS`. If fmpy is missing, say so
   and stop rather than run without it.
3. Report the pass/fail/skip counts. For each failure, give the test name, the assertion
   and your diagnosis. Don't change tests to make them pass.
