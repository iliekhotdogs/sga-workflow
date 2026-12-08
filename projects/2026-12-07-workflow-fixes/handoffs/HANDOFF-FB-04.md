# Handoff FB-04

- **Workstream / Task ID:** `FB-04`
- **From:** `Atlas (claude)`
- **Commit:** `475a82c5e9f6ccc1481bbe67c91194144199548b`
- **Applicable AC IDs:** `AC-08`
- **Status:** `COMPLETE`

## 1. Output Files Produced
- `repo:RULES.md` — R-10 Owner checks paragraph; new R-15 freeze rule
- `repo:tests/test_wf_rules.py` — checks all three R-15 clauses and the R-10 Owner syntax, evidence and dual approval

## 2. Result and revision
R-15: change the firm only after the same failure on 2 real jobs; at most 1 change per week; each fix job names the 2 failures it answers.

## 3. Verification Performed
- **Check:** `python3 -m pytest -q tests/test_wf_rules.py`
- **Result:** PASS — 2 passed
- **Evidence:** `verification/evidence/FB-04.md`

## 4. Open risks or blockers
- none
