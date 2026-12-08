# Worked Example — SGA Workflow v4 (End-to-End Lifecycle)

This example traces one project (`projects/2026-12-02-idea-scorer/`) through all core v4 capabilities: Small vs Big routing, document-aware grilling + Execution Summary, verifiable slices with handoff gating, replayable verification + Gauge Spec/Quality review, enforceable approval + CI gate, idempotent resume, and durable intake.

1. **Big Request + Document-Aware Grilling + Execution Summary (`V4-02`):**
   - User asks Atlas to add weighted tie-breaking and a CSV/Markdown export pipeline to the Idea Scorer.
   - Atlas reads `BRIEF.md` and existing `artifacts/scorer.py`, then asks **one consequential question** with a recommended answer & trade-off (e.g., *"When two ideas tie on total score, should we break ties by highest Impact score (Recommended — rewards upside) or lowest Effort score (favors quick wins)?"*).
   - User picks highest Impact. Atlas posts and saves the 5-part **Execution Summary** in `BRIEF.md` (`AC-01`, `AC-02`, `AC-03`) and brings in **Helm**.
2. **Parallel Slices + Handoff Verification Gate (`V4-03`):**
   - Helm dispatches `T-1A` (tie-breaker in `artifacts/scorer.py`) and `T-1B` (export module in `artifacts/exporter.py`) concurrently with exclusive file ownership.
   - Even if `T-1B`'s worker exits `0` with an incomplete handoff (missing output file or `TBD` verification), `atlas verify-handoff` exits `2` (`INCOMPLETE`) and blocks `T-2` integration until `T-1B` produces verified outputs.
3. **Replayable Verification + Independent Gauge Review (`V4-04`):**
   - Forge writes `verification/RECIPE-tiebreaker.md` (`Setup`, `Action`, `Pass condition`, `Evidence`), records baseline failure before the fix and pass after.
   - Gauge inspects `FINAL_DELIVERABLE/`, checks **Spec Compliance** (`AC-01`..`AC-03`) and **Quality** separately, logs a structured finding `F-01` if a defect exists, and binds `APPROVED` to the complete package SHA-256 manifest (`Package: FINAL_DELIVERABLE`).
4. **Enforceable Approval & CI Gate (`V4-05`, `V4-08`):**
   - `atlas verify-approval <proj-dir> --package FINAL_DELIVERABLE --ci-status-file ci.json --candidate-sha <sha>` enforces that zero unreviewed files were added, no files were deleted/modified, no newer blocking verdict superseded approval (in numeric round order), and required CI passed on the exact current candidate (`ready_to_merge: true`, while `merge_authorized: false` until user approves).
5. **Interrupted Work & Idempotent Resume (`V4-06`):**
   - In a fresh session after one worker stops, `atlas reconcile <proj-dir>` reuses verified sibling outputs (`REUSE_VERIFIED_OUTPUT`), retries only the settled interrupted task, and returns zero actions on a second reconciliation (`ALREADY_SCHEDULED_NO_DUPLICATE`).
6. **Small Fix on a Large Project (`V4-01`) & Durable Intake (`V4-07`):**
   - User submits a typo report twice via `atlas intake submit --source-id SRC-1` → deduplicated into one canonical `RPT-0001` with both submissions preserved.
   - Atlas routes it as **Small**, fixes the typo directly without grilling/PRD/Helm, verifies with a focused check, updates `BRIEF.md`, and closes `RPT-0001` with `atlas intake close` pointing to verified evidence.
