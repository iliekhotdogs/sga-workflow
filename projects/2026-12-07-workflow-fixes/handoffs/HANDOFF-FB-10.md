# Handoff (`handoffs/HANDOFF-FB-10.md`)

- **Workstream / Task ID:** `FB-10`
- **From:** `Forge (claude)`
- **Commit:** `n/a`
- **Applicable AC IDs:** `AC-09`
- **Status:** `COMPLETE`

## 1. Output Files Produced
- `repo:tests/test_atlas_coordinator.py` — runs against the fixture kit
- `repo:tests/test_v51_parallel_roster.py` — tier test uses the fixture kit
- `repo:tests/test_v5_acceptance.py` — adds `pinned_kit()`; dispatch test uses it
- `artifacts/FB-10.md` — per-test stale expectation and change

## 2. Result and revision
Three stale expectations fixed with fixture roles. No change to `bin/`, `bots/` or `models.json`. One commit on `iliekhotdogs/fb-10-15c0ee2c`.

## 3. Verification Performed
- **Check:** `python3 -m pytest -q tests/test_atlas_coordinator.py tests/test_v51_parallel_roster.py tests/test_v5_acceptance.py`
- **Result:** PASS, 31 passed. Full suite: 176 passed, 8 failed, all in FB-09's files.
- **Evidence:** `verification/evidence/FB-10.md`

## 4. Open risks or blockers
- The 8 remaining failures belong to FB-09, including `ValueError: '--model' is not in list` in `test_v6_wave.py`. FB-10 did not investigate them.
