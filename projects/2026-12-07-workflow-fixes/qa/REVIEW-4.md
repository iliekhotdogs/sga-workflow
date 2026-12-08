# QA review 4

- **Candidate:** `ce7a007a702e9fcbbb6d2cf8c6c1baff588e5121`
- **Verdict:** `CHANGES_REQUIRED`

## Checks

- CHK-01: PASS — `python3 -m pytest -q tests` passed with 246 tests in 333.25 seconds. Pytest caching and bytecode writes were disabled for the review run.
- CHK-02: FAIL — The ordinary mixed-tag regression at `tests/test_wf_wave.py:203` rejects the undeclared path. Two additional shared-checkout fixtures closed after a later tagged handoff despite undeclared paths. At `bin/atlas_wave.py:1269`, the combined diff omitted a declared output brought in from one parent, so the scope check skipped the merge commit that introduced an undeclared file. At line 1270, stripping a trailing newline from a NUL-delimited filename conflated a distinct undeclared path with the declared output. Scope checking must account for merge changes and preserve filenames exactly.
- CHK-04: PASS — Planning and live fallback share the order at `bin/atlas_wave.py:162` and apply vendor eligibility before fallback. A planner check selected Antigravity with a Claude author and those two agents installed. The live regressions at `tests/test_wf_cli.py:126–137` skipped Claude, tried Antigravity after Codex failed, and opened one gate across two review calls when both eligible launches failed.
- CHK-05: PASS — The tracked-path checks at `tests/test_wf_cli.py:298–320` verified that an edit under this project's `qa/attempts/` blocked both finish and review, while the same edit in another project allowed both. An additional fixture with an untracked active report in this project's `qa/attempts/` returned exit 0 for both commands.
- CHK-06: FAIL — `FINAL_DELIVERABLE/before-after.md:10` says every commit touching a planned file is scope-checked, which the CHK-02 fixtures contradict. The test count, tracked-report behavior, and reviewer fallback match the verified results. Line 21 discloses the owner-accepted same-second report edit before Atlas first handles completion.
