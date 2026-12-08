# Atlas workflow fixes: before and after

Branch `feat/workflow-fixes` · 2026-12-07 · Full suite: 223 passed, 0 failed (was 153 tests on main; 11 failing after your role-settings commit).

**Impact in one line:** finished worker jobs now merge without manual fixes, reviews ask you only when no eligible reviewer is left or a taste call is needed, and each wake reads one summary instead of many files.

| Fix | Before | After | Evidence |
| --- | --- | --- | --- |
| C1 Format auto-fix | Doubled `projects/<id>/` paths, screenshots under Output Files, or `Observed:` on the next line failed the merge and cost a re-send round. | Atlas repairs these, logs each under `## Auto-fixes`, and the receipt matches the final files. Only missing or empty outputs or no `Result: PASS` still reject. | `verification/evidence/FB-05.md`, `FB-01.md` |
| C2 Multi-commit merge | The worker's last commit had to touch its evidence; Atlas squashed commits by hand. | Evidence may change in any of the worker's commits. Any committed file outside the plan is rejected, even if the handoff hides it. | `FB-01.md` |
| C3 Review retry | A retried review broke approval with `ambiguous dispatch lookup`, and an old attempt's report could approve. | Retries record their predecessor; only the newest attempt's report for the frozen version can approve. | `FB-01.md`, `FB-03.md` |
| C4 Other projects | Another project's run folders in the same repo blocked finish and review; Atlas edited `info/exclude` by hand. | They are ignored; a changed file that is part of the work still blocks. | `FB-03.md` |
| C5 Reviewer fallback | A missing reviewer vendor meant a question to you, even at night. | Atlas tries Codex, then Claude, then Gemini, skipping any vendor that wrote the work; you are asked once only when none is left. | `FB-08.md`, `FB-03.md` |
| C6 Resume summary | Each wake re-read the brief, board, handoffs and review files. | `atlas resume --json` returns one summary and writes `STATE.md`; the skill reads only that. | `FB-02.md`, `FB-03.md` |
| C7 Owner taste check | Checks were pass/fail only; nothing captured how a game or UI feels (Ultimate Clutch took about 6 rounds). | `- CHK-NN: Owner: <question>` goes to you, not Gauge, as one gate with the clips; approval needs Gauge APPROVED plus your yes for the same version and round. | `FB-06.md`, `FB-03.md`, `FB-04.md` |
| C8 Freeze rule | About half of all jobs since Nov 30 were changes to the firm itself. | R-15: change the firm only after the same failure on 2 real jobs, at most 1 change per week, and each fix names the 2 failures. | `FB-04.md` |

**Also fixed along the way:** 11 old tests that broke when your Gemini/OpenAI role settings were committed now use fixed test roles (FB-09, FB-10); your settings are unchanged. Workers in the shared checkout now tag commits `Atlas-Job: <FB-ID>`.

**Known limits:**
- The planner can now choose a reviewer from the board's actual authors, but the CLI still uses the stricter role-based choice; three older tests assume it.
- Two retries in a row that Atlas never observed still raise a conflict.
- The owner gate is tested against a fake Orca only; the live job will be its first real run.
- Codex launches never pass `--model`, so Codex model IDs in `models.json` are unused (pre-existing).
- New in this run: `atlas plan-review` cannot retry a launch that Orca says had no effect, and the CLI fails with `repo_not_found` when the repo is not registered in Orca. Both needed manual ledger edits.

**Not done yet (per your instructions):** branch push, moving the CLI to `~/Documents/GitHub/orca-consulting-firm`, installing over the live copy (waits for the Ultimate Clutch overhaul), and the first live job.
