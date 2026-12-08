# PRD: Cheaper reviews, same verification guarantee

Date: 2026-12-08 · Branch: feat/workflow-fixes (PR #19)

## Problem

On the workflow-fixes run, 10 of the 18 worker runs were review work. The build took about 1h20m. The review loop took about 1h45m, plus an overnight wait. Reviews 3 and 4 found only made-up edge cases (a merge commit's trailer, a filename with a newline in it) that no real single-owner job would hit. The owner feels the workflow over-tests and costs too much time and usage.

## What must not change

- Each job still needs evidence that names the exact check and what was seen (`Check:` / `Observed:` / `Result: PASS`).
- Each job's receipt still binds to the hashes of its output files.
- The full test suite and CI must still pass before delivery.
- High-risk work still gets an independent review from a different vendor before delivery.

## Changes

### 1. Reviewers block only on realistic problems

- A finding may block (`CHANGES_REQUIRED`) only when it names a realistic trigger in normal single-owner use: a real input, a real command sequence or a real platform.
- Any other finding goes under `## Known limits` in the review report and does not block.
- Update: RULES.md R-10, the Gauge review prompt (roles/gauge or models config, wherever the review prompt text lives) and templates/QA-REVIEW.md.
- Test: rules text test asserts the blocking bar and the `## Known limits` section; if the review parser reads sections, a report with only Known-limits findings plus APPROVED must parse as APPROVED.

### 2. Reviewers reuse test results

- The generated review order gets a `## Test evidence` section listing the job evidence paths and, when known, the CI run for the candidate SHA.
- Gauge does not rerun the full suite when that evidence covers the same candidate. Gauge runs only targeted repros for the findings it suspects.
- Update: the code that writes `orders/REVIEW-1.md` (atlas review), R-10 and the Gauge prompt.
- Test: the generated order contains `## Test evidence` with the evidence paths.

### 3. One plan check

- R-04: apply the plan reviewer's findings, then build. No second plan review unless the board changes shape: jobs added or removed, outputs reassigned to another job, or new `open_contracts`.
- Update: RULES.md R-04 and SKILL.md wording. If `atlas plan-review` already refuses or allows a second run, make it allow a second run only when the board shape changed since the first (compare job IDs, output ownership and open_contracts).
- Test: second plan-review on an unchanged-shape board is refused or reported as not needed; on a changed board it is allowed.

### 4. Review depth matches risk

- BRIEF.md gets `- **Risk:** high|normal|low`. Missing means `normal`.
- **high**: money, security, auth, data loss, releases, or the workflow's own gates (bin/, RULES.md). Gauge final review required (today's R-10 flow).
- **normal** (features, games, app UI): full suite and evidence required; user-facing work needs an Owner check; no Gauge final review.
- **low** (docs, copy, config with tests): full suite and evidence only.
- `atlas fishbone lint` prints the risk and the review it implies. `atlas review` and `atlas approval`/deliver skip the Gauge requirement for normal and low, but still require evidence and closed jobs, and still require the owner gate when Owner checks exist.
- Update: templates/BRIEF.md, RULES.md (R-04 and R-10 point to the risk level), SKILL.md, and the lint/review/approval code.
- Tests: lint parses each level and defaults to normal; approval for a low-risk project passes without a Gauge report; approval for a high-risk project still fails without Gauge APPROVED; normal with an Owner check still needs the owner gate.

## Out of scope

- Changing vendors, models or the 2-round review cap.
- Reinstalling the live CLI (that waits for PR #19 to merge and the Ultimate Clutch run to finish).

## Done means

All 4 changes are built with unittest-style tests (no pytest imports), the full suite passes locally, the changes are pushed to feat/workflow-fixes, and CI on PR #19 is green on all 6 jobs.
