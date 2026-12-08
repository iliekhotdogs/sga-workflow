# Handoff (`handoffs/HANDOFF-FB-03.md`)

- **Workstream / Task ID:** `FB-03`
- **From:** `Forge (claude)`
- **Commit:** `16f9ca0a7ee224fef567d829cc464e57d0e2ad37`
- **Applicable AC IDs:** `AC-03, AC-04, AC-05, AC-06, AC-07`
- **Status:** `COMPLETE`

## 1. Output Files Produced
- `repo:bin/atlas` — CLI wiring for review, approval, finish, delivery and resume
- `repo:tests/test_wf_cli.py` — 18 CLI regressions
- `artifacts/FB-03.md` — before/after summary

## 2. Result and revision
Branch feat/workflow-fixes, commit 16f9ca0a7ee224fef567d829cc464e57d0e2ad37 (REVIEW-1 round 2 fixes, also in `bin/atlas_wave.py` and tests). `plan-vendors` now plans from the board; delivery asks the owner even when the reviewer is skipped.

## 3. Verification Performed
- **Check:** `python3 -m pytest -q tests/test_wf_cli.py`
- **Result:** PASS, 18 passed; full suite 235 passed
- **Evidence:** `verification/evidence/FB-03.md`

## 4. Open risks or blockers
- A native retry of an attempt Atlas never saw settle, with a report already on disk, cannot be approved.
- "Untouched since worker_done" is judged by file time against the message time, to the second.
- A shared worker's commit with no trailer that touches none of its declared files looks like a coordinator commit.
- Two unobserved native retries in a row still raise a conflict.
- Owner gate was proven against the fake Orca only, not a live `gate-list`.
- `atlas resume` adds the project's `STATE.md` to `.git/info/exclude`; a delivered or canceled run writes nothing.
- Screenshot paths containing spaces are not listed on the owner gate.
