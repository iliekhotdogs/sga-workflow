# Handoff (`handoffs/HANDOFF-FB-01.md`)

- **Workstream / Task ID:** `FB-01`
- **From:** `Forge (claude)`
- **Commit:** `216cbe0a05c7bb32d1a1d61cd26bbc1b0887495c`
- **Applicable AC IDs:** `AC-02, AC-03`
- **Status:** `COMPLETE`

## 1. Output Files Produced
- `repo:bin/atlas_wave.py` — integration hook, retry lineage, planned reviewer fallback
- `repo:tests/test_wf_wave.py` — 20 regressions
- `repo:tests/test_pr2_checkout.py` — conflict test uses a declared output
- `artifacts/FB-01.md` — before/after summary and notes for FB-03

## 2. Result and revision
Branch feat/workflow-fixes, commit 216cbe0a05c7bb32d1a1d61cd26bbc1b0887495c. AC-03 covers lookup and lineage only; FB-03 proves approval collection.

## 3. Verification Performed
- **Check:** `python3 -m pytest -q tests/test_wf_wave.py`
- **Result:** PASS, 20 passed; full suite 211 passed
- **Evidence:** `verification/evidence/FB-01.md`

## 4. Open risks or blockers
- FB-03 must pass `jobs=board["jobs"]` to `plan_vendors` and enforce the `report_sha256` rule.
- Two native retries in a row before Atlas observes either still raise the identity conflict (A3 requires the direct predecessor).
- Shared-checkout commits without the `Atlas-Job` trailer are not scope-checked (A2); templates do not yet tell workers to add it.
