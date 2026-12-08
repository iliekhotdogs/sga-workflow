# Worked Example: SGA Workflow v3 Lifecycle Walkthrough

This walkthrough traces **one single project** (`projects/2026-12-02-campus-energy-audit/`) from initial solo framing through resume, focused engineering, multi-workstream coordination, version-bound QA with a post-approval targeted recheck, and a later quick fix—exercising **all five v3 acceptance criteria (AC-1 through AC-5)**.

- **Validation Method:** Document walkthrough traced against `PRD.md`, `ARCHITECTURE.md`, `agents/*.md`, and `templates/*.md` (not a live Orca run).

---

## Project Overview
- **Project Folder:** `projects/2026-12-02-campus-energy-audit/`
- **Goal:** Build a campus HVAC energy-savings calculator and executive pitch package for university facilities leadership.
- **Must-Preserve Constraints:** 4 initial pilot buildings (later updated to 5 in Phase 6), local-only execution (zero paid APIs), maximum pilot capex `$180,000`.

---

## Phase 1 — Solo Start (`AC-1`)

**User Request (Session 1):**
> "I want to pitch a smart HVAC scheduling pilot for 4 campus buildings with a `$180,000` capex cap, plus a local calculator tool so facilities can test scenarios. Help me frame the project and outline the pitch structure."

**What Happens (Per `01-atlas-partner.md` & `ARCHITECTURE.md`):**
1. **Owner:** `Atlas` (Mode: `Direct (Atlas)`).
2. Atlas checks `firm-memory/correction-log.md`, classifies the request as needing continuity, and creates `projects/2026-12-02-campus-energy-audit/BRIEF.md` (no `WORKSTREAMS.md`, no `STATUS.md`, no Helm, no approval pause since this is routine and reversible).
3. Atlas immediately produces a useful first artifact directly: `artifacts/problem-frame.md` (problem statement, 3 candidate HVAC scheduling levers, and a 6-slide pitch skeleton).
4. Atlas performs a self-check against `BRIEF.md` (verifying `4 buildings`, `$180,000` capex, and `local-only`), updates `BRIEF.md` Section 5:
   - **Current Status:** Initial problem frame and pitch skeleton drafted in `artifacts/problem-frame.md`.
   - **Next Useful Action:** `Atlas` to confirm with user whether to prototype the local calculator next (`Forge`) or research peer campus benchmarks (`Scout`).

**Result:** AC-1 satisfied—Atlas started the project alone, created the durable record `BRIEF.md`, and produced a useful first artifact with zero unnecessary ceremony.

---

## Phase 2 — Cold Resume Across Sessions (`AC-2`)

**User Request (Session 2 — two days later, fresh conversation):**
> "Let's pick up the campus energy audit project."

**What Happens (Per `01-atlas-partner.md` — Resume):**
1. **Owner:** `Atlas` (Mode: `Resume`).
2. Atlas reads `projects/2026-12-02-campus-energy-audit/BRIEF.md`—recovering the goal, `$180,000` capex cap, `4 buildings`, `local-only` constraint, `artifacts/problem-frame.md`, and the recorded **Next Useful Action**.
3. Without repeating intake or asking the user to restate the goal, Atlas replies concisely with the current state and proposes the exact next action: *"We have `artifacts/problem-frame.md` ready (`4 buildings`, `$180,000` capex cap, local-only). Next step is building the local calculator prototype with Forge—want me to kick that off?"*

**Result:** AC-2 satisfied—Atlas resumed from `BRIEF.md` alone and identified the exact next action without repeating intake.

---

## Phase 3 — Focused Engineering Task With Forge (`AC-3`, Part 1)

**User Request (Session 2, continued):**
> "Yes, build the local Python/HTML savings calculator prototype first."

**What Happens (Per `01-atlas-partner.md` — Execute & `05-specialists.md` — Forge):**
1. **Owner:** `Atlas` (Active Coordinator) dispatches `Forge` (Mode: `Focused Specialist`). No Helm needed yet because this is a single self-contained engineering workstream with no cross-agent dependencies; no approval pause because it is routine and reversible.
2. Atlas updates `BRIEF.md` Section 6 (adds `Forge` → `artifacts/calculator/`) and hands `BRIEF.md` + `artifacts/problem-frame.md` to `Forge`.
3. `Forge` builds `artifacts/calculator/calc.py` + `artifacts/calculator/index.html` + unit tests, runs `pytest` (all 8 tests pass), and writes `handoffs/HANDOFF-01-forge.md` recording the exact formula assumptions and test output so later workstreams can reuse them.
4. Atlas verifies the test output, updates `BRIEF.md`:
   - **Decisions Log:** Recorded local Python + static HTML architecture (`Forge`).
   - **Current Status:** Working calculator prototype verified in `artifacts/calculator/` (`8/8` tests passing).
   - **Next Useful Action:** `Atlas` to deliver calculator prototype to user and check whether to expand into the full pitch package.

---

## Phase 4 — Scaling to Multi-Workstream Coordination With Helm (`AC-3`, Part 2)

**User Request (Session 3):**
> "The calculator works great. Now turn this into a full facilities pitch package: add peer university energy benchmarks, a 5-year financial model tied to the calculator's formulas, an executive memo, and a slide deck. Keep everything consistent with the `$180,000` capex cap."

**What Happens (Per `01-atlas-partner.md` — Coordinate & `02-helm-engagement-manager.md`):**
1. **Owner Transition:** `Atlas` → `Helm` (Mode: `Coordinated (Helm)`). Because 4 workstreams now share quantitative outputs and have integration dependencies, Atlas updates `BRIEF.md` with the expanded Definition of Done (`AC-1` through `AC-4`), adds `Helm`, `Scout`, `Ledger`, `Quill`, `Prism`, `Gauge`, and `Vex` to Section 6, and hands `BRIEF.md` to `Helm`. *(Note: Agent count alone does not trigger an approval pause because the user already directed this reversible scope expansion.)*
2. `Helm` creates `WORKSTREAMS.md` and `STATUS.md`, and launches Wave 1 in parallel:
   - `WS-1` (`Scout`): Peer campus HVAC benchmarks → `artifacts/benchmarks.md` + `handoffs/HANDOFF-02-scout.md`.
   - `WS-2` (`Ledger`): 5-year financial model tied to `HANDOFF-01-forge.md` → `artifacts/financial-model.md` + `handoffs/HANDOFF-03-ledger.md` (recording exact capex `$180,000`, annual savings `$62,400`, simple payback `2.88 years`).
3. **Mid-Project Sanity Check (`Helm`):** Verifies Wave 1 handoffs preserve `$180,000` and `4 buildings`, syncs milestone to `BRIEF.md` and `STATUS.md`.
4. `Helm` launches Wave 2 in parallel:
   - `WS-3` (`Quill`): Executive memo → `FINAL_DELIVERABLE/exec-summary.md` (consuming `HANDOFF-02` & `HANDOFF-03`).
   - `WS-4` (`Prism`): 6-slide pitch deck → `FINAL_DELIVERABLE/pitch-deck.html` (consuming `HANDOFF-03` & `exec-summary.md`).
   - `WS-5` (`Forge`): Copies verified calculator into `FINAL_DELIVERABLE/calculator/`.

**Result:** AC-3 satisfied—the same project scaled cleanly from `Atlas` alone → `Atlas + Forge` → `Helm` coordinating 5 workstreams via `WORKSTREAMS.md` and `HANDOFF-*.md`.

---

## Phase 5 — Version-Bound Gauge Approval, Vex Edit & Targeted Recheck (`AC-5`)

**What Happens (Per `03-gauge-qa-reviewer.md`, `04-vex-red-team.md`, & `02-helm-engagement-manager.md`):**
1. **Initial Independent QA (`v1.0`):**
   - **Owner:** `Helm` submits `FINAL_DELIVERABLE/` tagged **`v1.0`** (`2026-12-02T17:10Z`) to `Gauge`.
   - `Gauge` audits `FINAL_DELIVERABLE/` against `BRIEF.md` and `HANDOFF-01` through `HANDOFF-03`, writes `qa/REVIEW-round-1.md`:
     - **Review Scope:** `Full Review`
     - **Deliverable Version:** `v1.0`
     - **Verdict:** `STATUS: APPROVED` (strictly for `v1.0`).
2. **Red-Team Pass (`Vex`):**
   - `Helm` invokes `Vex` on `v1.0`. `Vex` writes `qa/REDTEAM-vex.md` with verdict `CRITICAL_FLAW`: *"The 5-year model omits utility peak-demand tariff penalties during winter morning warm-up, overstating annual savings by ~$9,400 and making the 2.88-year payback vulnerable to facilities CFO pushback."*
   - `Vex` explicitly flags affected files (`artifacts/financial-model.md`, `FINAL_DELIVERABLE/exec-summary.md`, `FINAL_DELIVERABLE/pitch-deck.html`) and affected acceptance criteria (`AC-2` financial model accuracy, `AC-4` cross-file numeric consistency).
3. **Substantive Edit (`v1.0` → `v1.1`):**
   - `Helm` routes the substantive edit to `Ledger` (updates annual net savings to `$53,000` and payback to `3.40 years` in `artifacts/financial-model.md` + `HANDOFF-04-ledger.md`), then `Quill` and `Prism` update `FINAL_DELIVERABLE/exec-summary.md` and `FINAL_DELIVERABLE/pitch-deck.html`, producing **`v1.1`**.
4. **Mandatory Targeted Recheck (`Gauge`):**
   - Because a substantive edit occurred after `v1.0` approval, `Helm` does **not** deliver `v1.1` under `v1.0`'s approval. Instead, `Helm` submits `v1.1` to `Gauge` for a **Targeted Recheck** (Round 2 of 4).
   - `Gauge` writes `qa/REVIEW-round-2.md`:
     - **Review Scope:** `Targeted Recheck (post-approval substantive edit)`
     - **Deliverable Version:** `v1.1` (Prior Approved: `v1.0`)
     - **Audit:** Marks unaffected criteria (`AC-1`, `AC-3` calculator tests) as `CARRIED_FROM_v1.0`, re-verifies `AC-2` and `AC-4`, confirms `$53,000` and `3.40 years` appear verbatim across model, memo, and slides.
     - **Verdict:** `STATUS: APPROVED` for **`v1.1`**.
5. **Handback & Partner Delivery:**
   - `Helm` syncs `BRIEF.md` (`Latest QA Approval: APPROVED v1.1 (qa/REVIEW-round-2.md)`, `Active Coordinator: Atlas`, `Current Workflow Mode: Complete`, `Next Useful Action: Await user feedback or follow-up edits`) and hands back to `Atlas`.
   - `Atlas` delivers `FINAL_DELIVERABLE/` to the user citing `qa/REVIEW-round-2.md` (`v1.1`).

**Result:** AC-5 satisfied—the post-approval substantive edit triggered a targeted `Gauge` recheck on the affected criteria before delivery.

---

## Phase 6 — Later Quick Fix Without Restarting Coordination (`AC-4`)

**User Request (Session 4 — one week later):**
> "Quick tweak on the campus energy pitch: facilities added a 5th building to the pilot label—update '4 buildings' to '5 buildings' in the executive summary intro and fix the typo 'schdeuling' on Slide 1."

**What Happens (Per `01-atlas-partner.md` — Resume & Execute):**
1. **Owner:** `Atlas` (Mode: `Direct (Atlas)`).
2. Atlas reads `BRIEF.md` (already up to date from Phase 5), confirms this is a bounded, routine, reversible text fix (no model recalculation requested; no multi-workstream integration needed).
3. Atlas edits `FINAL_DELIVERABLE/exec-summary.md` and `FINAL_DELIVERABLE/pitch-deck.html` directly, runs a self-check confirming both edits are accurate and no financial figures were accidentally altered, and updates `BRIEF.md`:
   - **Constraints & Must-Preserve Facts:** Updated pilot label note (`5 buildings` per user request; financial model remains scoped to original 4-building baseline unless user asks Ledger to re-model).
   - **Decisions Log:** Logged user-requested text update (`2026-12-09`).
   - **Current Status:** Quick copy fix applied by Atlas (`self-checked`); `Helm` not re-activated.
   - **Next Useful Action:** Ready for user presentation (or dispatch `Ledger` + `Gauge` if user wants the financial model recalculated for 5 buildings).
4. Atlas delivers the updated files concisely and flags the proactive note that the financial model still reflects the 4-building baseline.

**Result:** AC-4 satisfied—Atlas executed the later quick fix directly on the same project without restarting Helm, `WORKSTREAMS.md`, or a full coordination run.

---

## Transition Traceability Matrix (Verification Against v3 Instructions)

| # | Transition | Trigger | Owner | Active Mode | Durable State Updated | Next Action Clear? | Verifies |
| :- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | New Goal → Solo Framing | User sends initial goal | `Atlas` | `Direct (Atlas)` | Created `BRIEF.md` + `artifacts/problem-frame.md` | Yes (`Atlas` to confirm calculator vs. research) | **AC-1** |
| 2 | Cold Session → Resume | User asks to continue | `Atlas` | `Resume` | Read `BRIEF.md` (zero repeated intake) | Yes (`Atlas` proposes `Forge` calculator build) | **AC-2** |
| 3 | Solo → Focused Engineering | User approves calculator next step | `Atlas` (dispatching `Forge`) | `Focused Specialist` | Updated `BRIEF.md` + `HANDOFF-01-forge.md` | Yes (`Atlas` delivers prototype & checks scope) | **AC-3 (Part 1)** |
| 4 | Focused → Multi-Workstream | User requests full integrated pitch | `Helm` (handed off by `Atlas`) | `Coordinated (Helm)` | Updated `BRIEF.md`; added `WORKSTREAMS.md`, `STATUS.md`, `HANDOFF-02/03` | Yes (`Helm` runs Wave 1 → Mid-Check → Wave 2 → `Gauge`) | **AC-3 (Part 2)** |
| 5 | `v1.0` Approved → Vex Edit → `v1.1` Targeted Recheck | `Vex` flags `CRITICAL_FLAW`; `Ledger`/`Quill`/`Prism` edit `v1.1` | `Helm` → `Gauge` → `Atlas` | `Review (Targeted Recheck)` | `qa/REVIEW-round-2.md` (`APPROVED v1.1`); synced `BRIEF.md` | Yes (`Atlas` delivers verified `v1.1` to user) | **AC-5** |
| 6 | Delivered → Later Quick Fix | User requests bounded copy/typo fix | `Atlas` | `Direct (Atlas)` | Updated `BRIEF.md` (Decisions + Status + Next Action); no Helm restart | Yes (`Atlas` delivers fix + flags optional 5-building re-model) | **AC-4** |
