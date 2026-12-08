# Atlas workflow fixes: before and after

Branch `feat/workflow-fixes` · 2026-12-07 · Full suite: 248 passed, 0 failed (was 153 tests on main; 11 failing after your role-settings commit).

**Impact in one line:** finished worker jobs now merge without manual fixes, reviews ask you only when no eligible reviewer is left or a taste call is needed, and each wake reads one summary instead of many files.

| Fix | Before | After | Evidence |
| --- | --- | --- | --- |
| C1 Format auto-fix | Doubled `projects/<id>/` paths, screenshots under Output Files, or `Observed:` on the next line failed the merge and cost a re-send round. | Atlas repairs these, logs each under `## Auto-fixes`, and the receipt matches the final files. Only missing or empty outputs or no `Result: PASS` still reject. | `verification/evidence/FB-05.md`, `FB-01.md` |
| C2 Multi-commit merge | The worker's last commit had to touch its evidence; Atlas squashed commits by hand. | Evidence may change in any of the worker's commits. Every merge path, including hand-merged jobs, checks every worker commit that touches a planned file, tagged or not and including merge commits against each parent, with filenames compared exactly, judging the handoff and evidence as committed (a local edit can't turn FAIL into PASS); a shared-checkout handoff without the `Atlas-Job` tag is rejected. | `FB-01.md` |
| C3 Review retry | A retried review broke approval with `ambiguous dispatch lookup`, and an old attempt's report could approve. | Retries record their predecessor. A report's hash is recorded when Atlas handles the reviewer's finish message; approval needs that exact hash, retired or unrecorded reports cannot approve, and the replacement reviewer's own vendor is checked. | `FB-01.md`, `FB-03.md` |
| C4 Other projects | Another project's run folders in the same repo blocked finish and review; Atlas edited `info/exclude` by hand. | They are ignored, tracked or not; a changed file that is part of the work, including this project's own committed review reports, still blocks. | `FB-03.md` |
| C5 Reviewer fallback | A missing reviewer vendor meant a question to you, even at night. | Reviewer choice is planned from the board's real authors (no more Codex reviewing Codex-written work). If the reviewer can't start, Atlas tries the same reviewer list the planner uses (Codex, Claude, Gemini, Antigravity), skipping author vendors; you are asked once only when none is left. | `FB-08.md`, `FB-03.md` |
| C6 Resume summary | Each wake re-read the brief, board, handoffs and review files. | `atlas resume --json` returns one summary and writes `STATE.md`; the skill reads only that. | `FB-02.md`, `FB-03.md` |
| C7 Owner taste check | Checks were pass/fail only; nothing captured how a game or UI feels (Ultimate Clutch took about 6 rounds). | `- CHK-NN: Owner: <question>` goes to you, not Gauge, as one gate with the clips; approval needs Gauge APPROVED plus your yes for the same version and round, with no exception: a skipped reviewer can't deliver Owner-checked work. | `FB-06.md`, `FB-03.md`, `FB-04.md` |
| C8 Freeze rule | About half of all jobs since Nov 30 were changes to the firm itself. | R-15: change the firm only after the same failure on 2 real jobs, at most 1 change per week, and each fix names the 2 failures. | `FB-04.md` |

**Also fixed along the way:** 11 old tests that broke when your Gemini/OpenAI role settings were committed now use fixed test roles (FB-09, FB-10); your settings are unchanged. Workers in the shared checkout now tag commits `Atlas-Job: <FB-ID>`.

**Known limits:**
- A report edited after the reviewer finished, but before Atlas handled that message and in the same second, is still recorded. Running `atlas approval` before `atlas resume` forces a fresh review.
- Declared output files are still checked on disk, not read from the worker's commit (handoff and evidence are read from the commit).
- A commit with no `Atlas-Job` tag that touches no planned file is treated as the coordinator's.
- The owner gate is tested against a fake Orca only; the live job will be its first real run.
- Codex launches never pass `--model`, so Codex model IDs in `models.json` are unused (pre-existing).
- Found during this run: `atlas plan-review` can't retry a launch Orca says had no effect, the CLI fails with `repo_not_found` for repos not registered in Orca, and the user-facing check fires on words like "page". Each needed a manual step.
- Review took 4 rounds. Rounds 1-3 found 4 gaps each, narrower every time (merge scope, report provenance, owner-gate skip, reviewer planning; then committed evidence, synthetic approval, tracked attempt files; then mixed commit tags, Antigravity missing from live fallback, own-project reports). The CLI caps reviews at 2 rounds, so rounds 3 and 4 were owner-approved manual Codex reviews; round 4 covered only the round-3 fixes and found two rare scope edges (merge commits, filenames ending in a newline), which were fixed with tests and, by your choice, not re-reviewed.

**Not done yet (per your instructions):** branch push, moving the CLI to `~/Documents/GitHub/orca-consulting-firm`, installing over the live copy (waits for the Ultimate Clutch overhaul), and the first live job.
