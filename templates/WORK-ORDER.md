# Work order <FB-ID> — <one-line outcome>

Role: read `<kit_root>/bots/<role>.json` and follow its prompt.
Mode (Gauge only): plan | diagnose | review

<!-- Atlas: Select the fewest skills the job needs. Use the role's skill list as
     suggestions and include skills required by repo guidance or explicit request.
     Confirm availability from the target runtime's advertised skills or skill
     directories verified as visible to that runtime. Omit unverified or missing
     optional skills. If a required skill is known to be missing, report
     `Missing required skill: <name>` as a dependency blocker. For an unverified
     requirement, include its name so the launched worker can check it. Use
     `Skills: none` when the job needs no specialist skill. -->
Skills: <none, or list selected skill names/paths as Required or Optional>

Before implementation, verify the listed skills and any additional skills required by repo guidance or explicit request. Use the current runtime's advertised skills or a verified runtime-visible skill directory. Load the confirmed skills. Skip missing optional skills. If a required skill is unavailable, stop and report `Missing required skill: <name>` to Atlas.

## Goal and scope
<2–4 lines: what changes and why. What must not change.>

## Acceptance criteria
- AC-NN: <observable outcome copied from BRIEF.md>

## Inputs (read these, nothing else unless needed)
- <absolute path or repo-relative path> — <why>

## Outputs
- Project dir, relative to the repo root: `projects/<YYYY-MM-DD-slug>`. Write the handoff, evidence, and outputs there inside your own checkout.
- Declared outputs (project-relative): `<artifacts/…>`
- Code jobs: write `artifacts/<FB-ID>.md` with the files changed. If you are in your own worktree, commit your declared outputs, handoff and evidence on your branch before reporting completion. Atlas merges that commit. If you work in the shared checkout, end each commit message with the trailer line `Atlas-Job: <FB-ID>` so Atlas can tell your commits from others'.

## Check
`<one command or one observable step, < 2 min>`

## When done
1. Write `projects/<slug>/handoffs/HANDOFF-<FB-ID>.md` from `<kit_root>/templates/HANDOFF.md`.
2. Write `projects/<slug>/verification/evidence/<FB-ID>.md` with `Check:` copied verbatim from the Fishbone job, `Observed:`, and `Result: PASS` (or `FAIL`).
3. Report with `worker_done`. If blocked on a decision, use `orca orchestration ask` instead of guessing.

Do not push, open PRs, or start other workers.
