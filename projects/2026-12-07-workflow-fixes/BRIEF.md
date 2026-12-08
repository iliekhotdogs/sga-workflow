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
- [ ] `AC-01:` AC-01: C1 rules: bin/atlas_handoff_fix.normalize auto-fixes doubled projects/<id>/ paths, moves supporting media entries (not board-declared outputs, including declared images) to Supporting evidence, joins split Check:/Observed: lines, and returns each fix; it never changes declared outputs, the exact Check text, Result, or the worker pin. Missing or empty declared outputs and no Result: PASS still reject.
- [ ] `AC-02:` AC-02: C1+C2 integration: isolated and shared integration verify freshness and scope on the worker's original committed files, then persist only approved repairs with a ## Auto-fixes section and hash the final evidence, so the receipt matches; a worker with separate work and handoff commits integrates without manual squash; an extra committed path outside declared outputs, handoff and evidence is rejected even when the handoff omits it.
- [ ] `AC-03:` AC-03: C3: the predecessor dispatch is recorded at retry launch; with several settled attempts and a cleared current pointer, lookup picks the newest by start time for the exact run and task and records the choice; atlas approval collects the new attempt's verdict for the frozen candidate, while a different candidate or a retired attempt's report cannot approve.
- [ ] `AC-04:` AC-04: C5: review_fallback [codex, claude, gemini] in models.json; both plan_vendors and the live review launch (cmd_review after a not_started reviewer) skip vendors shared with any actual author and launch the next eligible vendor; only exhaustion opens the availability gate, once.
- [ ] `AC-05:` AC-05: C6: atlas resume --json has a summary (goal, wave, per-job state and evidence path, review round and verdict, open gates, next action) that matches <project>/STATE.md written on each resume; STATE.md does not block finish or review from freezing a clean candidate; skills/atlas/SKILL.md steps 5 and 7 read the summary.
- [ ] `AC-06:` AC-06: C4: finish and review ignore other projects' .atlas/, .atlas-fishbone/ and qa/attempts/ in the same repo, while edits to candidate files still block the freeze.
- [ ] `AC-07:` AC-07: C7: '- CHK-NN: Owner: <question>' lines are excluded from the Gauge packet; atlas review opens exactly one owner gate listing every Owner question with evidence paths, idempotent on repeat; approval of the frozen candidate needs Gauge APPROVED and that gate resolved yes for the same candidate and round; pending, denied, or an earlier candidate's or round's yes do not approve.
- [ ] `AC-08:` AC-08: C8: RULES.md has R-15 with all three clauses (change the firm only after the same failure on 2 real jobs; at most 1 change per week; each fix job names the 2 failures it answers) and documents the Owner-check syntax, evidence and dual approval in R-10.
- [ ] `AC-09:` AC-09: The full test suite passes on feat/workflow-fixes and a one-page before/after impact summary exists.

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
