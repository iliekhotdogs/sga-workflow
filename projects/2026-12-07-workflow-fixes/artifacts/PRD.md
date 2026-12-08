# Atlas Workflow Fixes PRD (working copy)

Source: https://claude.ai/artifact/7Jt1zyDaan5JoprrkoAoFM (owner-approved 2026-12-07). Branch: feat/workflow-fixes.

Goal: a worker that does the job and passes its check merges on the first try; a review needs the owner only when the work is wrong.

## Pain points and code anchors
- P1 Format slips fail merge: `Observed:` not on the Check line, `projects/<id>/...` paths resolved twice, screenshots under Output Files. `bin/atlas` ~396 (output check), `bin/atlas` `review_evidence_problem` ~1281.
- P2 Integrate requires the worker's HEAD commit to touch its evidence; a separate handoff commit fails. `bin/atlas_wave.py` `integrate_job` ~921.
- P3 Retrying a review worker (`orca orchestration worker-start --retry-of`) breaks `atlas approval` with `ambiguous dispatch lookup for task ...`. `bin/atlas_wave.py` ~587: the old dispatch is not in `previous_dispatches`.
- P4 `atlas fishbone finish` / `atlas review` blocked by untracked `.atlas/`, `.atlas-fishbone/`, `qa/attempts/` of OTHER projects in the same repo. `bin/atlas` `review_candidate` ~1184 excludes only this project's.
- P5 Missing reviewer vendor opens an owner gate. `bin/atlas_wave.py` `plan_vendors` ~159.
- P6 Each wake re-reads many files. `bin/atlas` `cmd_resume` ~2370 gives a judgment, not state.
- P7 Checks are PASS/FAIL only; nothing captures owner taste on user-facing feel.

## Changes
C1 Auto-fix handoff/evidence before checking: rewrite `projects/<id>/...` output paths to project-relative; move image files (png, jpg, jpeg, gif, webp, mp4, mov) from Output Files to Supporting evidence; join a `Check:`/`Observed:` label whose value is on the next line. Run it in the integrate path before the output check; log every fix made into the job's evidence file under `## Auto-fixes`. Still reject: missing output, empty output, no `Result: PASS`. Update `templates/HANDOFF.md` with one filled example line per field.
C2 In `integrate_job`, require that the evidence file changed somewhere in the worker's commits since the pinned base, not only in HEAD. Keep the declared-outputs-only rule.
C3 When a review is retried, record the old dispatch in that job's `previous_dispatches` at launch; in the lookup, when several dispatches still match, choose the newest by start time and record the choice instead of raising. `atlas approval` accepts a verdict only when its `Candidate:` equals the frozen candidate (keep this as the safety check).
C4 In `review_candidate`, exclude `projects/*/.atlas/`, `projects/*/.atlas-fishbone/`, `projects/*/qa/attempts/` for every project, not only this one.
C5 Add `review_fallback: ["codex", "claude", "gemini"]` to `models.json`. In `plan_vendors`, when the reserved reviewer is missing or failed to launch, take the next listed vendor that differs from every author vendor; open the owner gate only when none qualifies.
C6 `atlas resume --json` gains `summary`: goal, current wave, each job's state and evidence path, review round and verdict, open gates, next action. Write the same as `<project>/STATE.md` on every resume. `skills/atlas/SKILL.md` step 5: on wake read only that output.
C7 A REVIEW order `## Required checks` line `- CHK-NN: Owner: <question>` is not sent to Gauge; `atlas review` opens exactly one owner gate (`orca orchestration gate-create`) listing every Owner question with the clip/screenshot paths from job evidence. Approval requires Gauge APPROVED and the owner gate resolved yes.
C8 RULES.md R-15: change the firm only after the same failure on 2 real jobs; at most 1 change per week; each fix job names the 2 failures it answers.

Every change gets a regression test that reproduces the failure first. Existing tests in `tests/` must keep passing.
