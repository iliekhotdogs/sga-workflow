# Work order REVIEW-1 — final review of Atlas workflow fixes

Role: read `/Users/wesleypang/.agents/skills/atlas/bots/gauge.json` and follow its prompt.
Mode (Gauge only): review

Skills: none

## Goal and scope
Review branch feat/workflow-fixes (changes since 64b8e92, excluding the owner's settings commit 0a9c5e6) against BRIEF.md AC-01..AC-09 and artifacts/PRD.md (contracts and amendments A1-A9). Focus on whether any safety check got weaker: candidate-bound approval, cross-vendor review, declared-output-only integration.

## Inputs
- projects/2026-12-07-workflow-fixes/BRIEF.md, artifacts/PRD.md, FINAL_DELIVERABLE/before-after.md
- projects/2026-12-07-workflow-fixes/verification/evidence/FB-*.md and handoffs/HANDOFF-FB-*.md
- git diff 0a9c5e6..HEAD -- bin templates skills RULES.md models.json tests

## Required checks
- CHK-01: The full suite passes with python3 -m pytest -q tests. [paths: bin, tests]
- CHK-02: Integration still merges only declared outputs, handoff, evidence, job report and verification/evidence media; an extra committed path is rejected; the receipt hashes the final evidence after auto-fixes. [paths: bin/atlas_wave.py, bin/atlas_handoff_fix.py]
- CHK-03: Approval stays bound to the frozen candidate; a retired attempt's report cannot approve; Owner checks need Gauge APPROVED plus an owner yes for the same candidate and round. [paths: bin/atlas, bin/atlas_owner_check.py, bin/atlas_wave.py]
- CHK-04: Reviewer fallback never picks a vendor that authored the work and opens the availability gate once only on exhaustion. [paths: bin/atlas_vendors.py, bin/atlas_wave.py, bin/atlas]
- CHK-05: Finish and review ignore only other projects' run folders and the generated STATE.md; any other changed candidate file still blocks. [paths: bin/atlas]
- CHK-06: FINAL_DELIVERABLE/before-after.md matches the code and evidence and lists the known limits honestly. [paths: projects/2026-12-07-workflow-fixes/FINAL_DELIVERABLE/before-after.md]
- CHK-07: Browser: no browser UI is in scope (the brief matched the user-facing keyword list on wording only); confirm the diff changes no web page or UI asset.

Do not push, open PRs, or start other workers.
