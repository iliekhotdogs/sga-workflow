# Work order PLAN — plan check for Atlas workflow fixes

Role: read `/Users/wesleypang/.agents/skills/atlas/bots/gauge.json` and follow its prompt.
Mode (Gauge only): plan

Skills: none

## Goal and scope
Check BRIEF.md and FISHBONE.json for this project against artifacts/PRD.md. Blocking findings only: a fix the board misses, an AC no check can prove, output ownership that will conflict, a dependency in the wrong order, or a change that weakens a safety check (candidate-bound approval, cross-vendor review, declared-output-only integration).

## Inputs
- projects/2026-12-07-workflow-fixes/BRIEF.md
- projects/2026-12-07-workflow-fixes/FISHBONE.json
- projects/2026-12-07-workflow-fixes/artifacts/PRD.md
- projects/2026-12-07-workflow-fixes/orders/FB-01.md, FB-02.md, FB-03.md

Write your report where the plan-review command tells you. Do not push, open PRs, or start other workers.
