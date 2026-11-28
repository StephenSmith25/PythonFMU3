---
description: Measure Python and C++ coverage locally, the same way the CI coverage job does
---

Run what the `coverage` job in `.github/workflows/main.yml` runs:

1. `pip install "pytest-cov>=6" "coverage>=7.10" gcovr fmpy` if any are missing.
2. Build the wrapper with gcov instrumentation:
   `cmake -S pythonfmu3/pythonfmu-export -B build-cov -DCMAKE_BUILD_TYPE=Debug -DCMAKE_CXX_FLAGS="--coverage -O0" -DCMAKE_SHARED_LINKER_FLAGS="--coverage" && cmake --build build-cov`
3. `PYTHONFMU3_REQUIRE_FMPY=1 pytest pythonfmu3 --cov --cov-report=term`
4. `gcovr --root . build-cov --filter 'pythonfmu3/pythonfmu-export/src/(cppfmu|pythonfmu|shim)/' --exclude '.*/cppfmu_cs\.cpp' --txt`
5. Report the Python and C++ totals next to the floors in the workflow, and the files with
   the most uncovered lines. Say which of those gaps matter most to users (crashes or wrong
   results in an importer) rather than which are easiest to cover.
6. Afterwards, rebuild the Release wrapper (`/test` step 1): the instrumented build
   overwrote the binaries in `pythonfmu3/resources/binaries/`.
