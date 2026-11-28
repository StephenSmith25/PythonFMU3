---
description: Prepare a release PR (version bump and changelog); publishing stays manual
argument-hint: "<version, e.g. 1.4.0>"
---

Prepare release $ARGUMENTS:

1. Check that master's latest CI run passed (`gh run list --branch master --limit 1`).
2. On a new branch `release/$ARGUMENTS` from master:
   - Set `__version__` in `pythonfmu3/_version.py` to `$ARGUMENTS`.
   - In `docs/changelog.md`, turn the top section into `## $ARGUMENTS (<today, YYYY-MM-DD>)`.
     List every user-facing change merged since the last release
     (`git log <last tag>..master --oneline`); add any the PRs forgot.
3. Run the full test suite.
4. Open a PR titled "Release $ARGUMENTS" with the changelog section as its description.
5. Stop there. Publishing to PyPI happens when a maintainer creates the GitHub release after
   merging (`.github/workflows/publish.yml`); never create the release or upload yourself.
