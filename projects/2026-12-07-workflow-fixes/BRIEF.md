# Project Record (`BRIEF.md`)

*(Canonical durable source of project state. Read this first to resume any session; update at every meaningful transition.)*

- **Project ID:** `2026-12-07-workflow-fixes`
- **Project:** Atlas workflow fixes
- **Workspace Path:** `/Users/wesleypang/Documents/GitHub/orca-consulting-firm-workflow-fixes/projects/2026-12-07-workflow-fixes`
- **Owner / Entry Point:** Atlas
- **Active Coordinator:** `Atlas`
- **Active Route:** `Big`
- **Current Workflow Mode:** `Direct (Atlas)`
- **PRD:** `https://claude.ai/artifact/7Jt1zyDaan5JoprrkoAoFM`
- **Execution Plan:** `FISHBONE.json`
- **Orca Run ID:** `None`
- **Latest QA Approval:** `None`
- **External / Destructive Actions Permitted:** `None without explicit user approval`

---

## 1. Goal & Context
Implement C1-C8 of the Atlas Workflow Fixes PRD on branch feat/workflow-fixes so finished worker jobs merge first try and reviews only need the owner when work is wrong.

## 2. Constraints & Must-Preserve Facts / Numbers
- Work only on branch feat/workflow-fixes in this worktree. Do not touch ~/Documents/gemini/consulting-firm (live CLI used by a running job) or anything under ~/orca. No push, PR or remote merge by workers. Keep existing safety checks: candidate-bound approval, cross-vendor review, declared-output-only integration.

## 3. Definition of Done (Acceptance Criteria)
- [ ] `AC-01:` AC-01: Handoff/evidence format slips (doubled projects/<id>/ paths, images under Output Files, Check:/Observed: split across lines) are auto-fixed and logged at integrate; only missing or empty outputs or no Result: PASS reject (C1).
- [ ] `AC-02:` AC-02: Merge and finish are not blocked by commit layout or other projects: a worker with separate work and handoff commits integrates without manual squash, and finish/review ignore other projects' .atlas/, .atlas-fishbone/, qa/attempts/ (C2, C4).
- [ ] `AC-03:` AC-03: Review completes without the owner unless the work is wrong: a retried review's verdict is collected, bound to the frozen Candidate commit, with no ambiguous dispatch lookup; plan_vendors falls back through review_fallback (codex, claude, gemini) to a vendor differing from every author before opening an owner gate (C3, C5).
- [ ] `AC-04:` AC-04: atlas resume --json includes a summary block (goal, wave, per-job state and evidence path, review round and verdict, open gates, next action) and writes <project>/STATE.md; the skill's resume step reads only it (C6).
- [ ] `AC-05:` AC-05: A REVIEW order line '- CHK-NN: Owner: <question>' opens exactly one owner gate with the evidence clip path; RULES.md documents it and gains R-15: change the firm only after the same failure on 2 real jobs, max 1 change a week (C7, C8).
- [ ] `AC-06:` AC-06: The full test suite passes on the branch and a one-page before/after impact summary exists.

## 4. Execution Summary (Required for Big Requests)
*(Populate before dispatch on Big requests; omit or keep brief on Small requests.)*
- **Work to do:** Pending scoping (or bounded Small task)
- **Agents and ownership:** `Atlas` (owner)
- **PRD to follow:** `https://claude.ai/artifact/7Jt1zyDaan5JoprrkoAoFM` (`AC-01`)
- **Proof of completion:** Focused verification check recorded in Section 6
- **Decisions and assumptions:** See Decisions Log below

## 5. Decisions Log
| Date | Decision | Rationale / Owner |
| :--- | :--- | :--- |
| 2026-12-07 | Initialized project record `2026-12-07-workflow-fixes` (Route: `Big`) | Atlas |

## 6. Task State & Orca Tracking
| Task ID | Orca Task / Dispatch ID | Owner | Prerequisites | Inputs | Expected Output | AC IDs | Shared Files / Integrator | Check | Status | Evidence / Blocker |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `T-1` | `direct` | `Atlas` | None | `BRIEF.md` | First useful artifact | `AC-01` | None / `Atlas` | Focused check | `IN_PROGRESS` | Pending first step |

## 7. Artifact Locations & Verification Evidence
- `BRIEF.md` — Canonical project record

## 8. Current Status & Next Action
- **Current Status:** Project initialized; ready for first useful step.
- **Blockers:** None
- **Next Useful Action:** Atlas to finish discovery and validate FISHBONE.json before starting work.
