# Handoff (`handoffs/HANDOFF-FB-03.md`)

- **Workstream / Task ID:** `FB-03`
- **From:** `Forge (claude)`
- **Commit:** `aaccfd4f97158872f5168bf724f2970adfc8a37c`
- **Applicable AC IDs:** `AC-03, AC-04, AC-05, AC-06, AC-07`
- **Status:** `COMPLETE`

## 1. Output Files Produced
- `repo:bin/atlas` — CLI wiring for review, approval, finish, delivery and resume
- `repo:tests/test_wf_cli.py` — 21 CLI regressions
- `artifacts/FB-03.md` — before/after summary

## 2. Result and revision
Branch feat/workflow-fixes, commit aaccfd4f97158872f5168bf724f2970adfc8a37c (extra fix round after REVIEW-2). A report is bound only when `atlas resume` or watch handles its worker_done; Owner checks need a real Gauge APPROVED even after a reviewer skip.

## 3. Verification Performed
- **Check:** `python3 -m pytest -q tests/test_wf_cli.py`
- **Result:** PASS, 21 passed; full suite 242 passed
- **Evidence:** `verification/evidence/FB-03.md`

## 4. Open risks or blockers
- A native retry of an attempt Atlas never saw settle, with a report already on disk, cannot be approved.
- A report edited after worker_done but before the first `atlas resume` sweep, within the same second, is recorded as edited.
- `atlas approval` run before that sweep refuses for good; `atlas review` then starts a new reviewer.
- Handoff and evidence are judged from the worker's commit; declared outputs are still checked on disk.
- A shared worker's commit with no trailer that touches none of its declared files looks like a coordinator commit.
- Two unobserved native retries in a row still raise a conflict.
- Owner gate was proven against the fake Orca only, not a live `gate-list`.
- `atlas resume` adds the project's `STATE.md` to `.git/info/exclude`; a delivered or canceled run writes nothing.
- Screenshot paths containing spaces are not listed on the owner gate.
