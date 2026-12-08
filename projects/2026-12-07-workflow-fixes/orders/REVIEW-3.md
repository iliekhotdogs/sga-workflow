# Work order REVIEW-3 — owner-approved third review of Atlas workflow fixes

Role: read `/Users/wesleypang/.agents/skills/atlas/bots/gauge.json` and follow its prompt.
Mode (Gauge only): review

Skills: none

## Goal and scope
The atlas CLI caps reviews at 2 rounds; the owner approved one more fix round and this manual review. Review candidate `076cd0dd4bf5ecf3c7bbea1cce5e5a2dad6ebf8b` on branch feat/workflow-fixes in /Users/wesleypang/Documents/GitHub/orca-consulting-firm-workflow-fixes. Do not modify the checkout. Confirm the round-2 findings are fixed and look for any weakened safety check (candidate-bound approval, cross-vendor review, declared-output-only integration, owner dual approval).

## Inputs
- projects/2026-12-07-workflow-fixes/BRIEF.md, artifacts/PRD.md, FINAL_DELIVERABLE/before-after.md
- projects/2026-12-07-workflow-fixes/qa/attempts/4ba6cd3b0bc2445b8b4a2bba67364bcc/REVIEW-round-2.md (and round 1 in qa/attempts/915ee376cedf488aa1e2fa1480d0ca50/)
- projects/2026-12-07-workflow-fixes/handoffs/HANDOFF-FB-03.md
- git diff 0a9c5e6..076cd0dd4bf5ecf3c7bbea1cce5e5a2dad6ebf8b -- bin templates skills RULES.md models.json tests

## Required checks
- CHK-01: The full suite passes with python3 -m pytest -q tests. [paths: bin, tests]
- CHK-02: Integration still merges only declared outputs, handoff, evidence, job report and verification/evidence media; an extra committed path is rejected; the receipt hashes the final evidence after auto-fixes. [paths: bin/atlas_wave.py, bin/atlas_handoff_fix.py]
- CHK-03: Approval stays bound to the frozen candidate; a retired attempt's report cannot approve; Owner checks need Gauge APPROVED plus an owner yes for the same candidate and round. [paths: bin/atlas, bin/atlas_owner_check.py, bin/atlas_wave.py]
- CHK-04: Reviewer fallback never picks a vendor that authored the work and opens the availability gate once only on exhaustion. [paths: bin/atlas_vendors.py, bin/atlas_wave.py, bin/atlas]
- CHK-05: Finish and review ignore only other projects' run folders and the generated STATE.md; any other changed candidate file still blocks. [paths: bin/atlas]
- CHK-06: FINAL_DELIVERABLE/before-after.md matches the code and evidence and lists the known limits honestly. [paths: projects/2026-12-07-workflow-fixes/FINAL_DELIVERABLE/before-after.md]
- CHK-07: Browser: no browser UI is in scope (the brief matched the user-facing keyword list on wording only); confirm the diff changes no web page or UI asset.

## Report
Write projects/2026-12-07-workflow-fixes/qa/REVIEW-3.md (do not commit it) with exactly one `- **Candidate:** `076cd0dd4bf5ecf3c7bbea1cce5e5a2dad6ebf8b``, one `- **Verdict:**` of `APPROVED` or `CHANGES_REQUIRED`, and a `## Checks` section with one `- CHK-NN: PASS|FAIL — <evidence>` line per check. Then report with worker_done.

Do not push, open PRs, or start other workers.
