# Handoff (`handoffs/HANDOFF-<FB-ID>.md`)

Keep it under 40 lines. Give paths (`artifacts/...`, `FINAL_DELIVERABLE/...`, `qa/...`, or `repo:<path>`), not pasted content. `atlas fishbone close` parses the bold fields and numbered headings below.

- **Workstream / Task ID:** `<FB-ID>`
- **From:** `<role> (<agent>)`
- **Commit:** `<40-hex SHA or n/a>`
- **Applicable AC IDs:** `<AC-01>`
- **Status:** `COMPLETE` | `BLOCKED`
<!-- e.g. Workstream / Task ID: `FB-05` -->
<!-- e.g. From: `Forge (claude)` -->
<!-- e.g. Commit: `3f2a9c1d5b7e8a0c4d6f1e2b3a4c5d6e7f8a9b0c` -->
<!-- e.g. Applicable AC IDs: `AC-01` -->
<!-- e.g. Status: `COMPLETE` -->

## 1. Output Files Produced
- `<artifacts/file>` — <one line>
<!-- e.g. Output file: `repo:bin/export.py` — CSV export (no `projects/<id>/` prefix, no screenshots) -->

## 2. Result and revision
<What changed, in 1–3 lines. Code: branch, commit SHA, files touched. Must-preserve facts and numbers go here verbatim.>
<!-- e.g. Result and revision: Added CSV export on branch fb-05, files: bin/export.py. -->

## 3. Verification Performed
- **Check:** `<command>`
- **Result:** <PASS + the decisive line of output>
- **Evidence:** `verification/evidence/<FB-ID>.md`
<!-- e.g. Check: `python3 -m pytest -q tests/test_export.py` -->
<!-- e.g. Result: PASS, 4 passed in 0.3s -->
<!-- e.g. Evidence: `verification/evidence/FB-05.md` -->

## 4. Open risks or blockers
- <none, or the exact blocker and what unblocks it>
<!-- e.g. Open risks: none -->

## Supporting evidence
- <none, or screenshot/clip paths>
<!-- e.g. Supporting evidence: `verification/evidence/FB-05-export.png` — export button -->
