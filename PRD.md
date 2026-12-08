# Product Requirements Document — SGA Workflow v5

Normative operational rules live in **[`RULES.md`](RULES.md)**. This document summarizes v5 goals, architecture shifts, and acceptance criteria.

## 1. Goal
Finish tasks faster at equal or better quality across any task size on an Orca workspace with many bots:
1. **Bots as capability profiles (`bots/*.yaml`)** — each bot loads only the tools, MCP servers, skills, and context its job needs, enforced via scoped agent CLIs inside Orca terminals.
2. **Proportional ceremony** — Small requests execute in the current session with 0 new Orca sessions and 0 extra files. Focused and Big use `FISHBONE.json` as the single task plan.
3. **Measured claims** — every route logs wall time, dispatches, files created, and Orca-reported token counts (or `null`) to `<workspace>/.atlas/metrics.jsonl`, judged against a plain-CLI baseline in `bench/`.

## 2. Non-Goals
- Do not shrink the bench; keep what each bot loads small.
- Do not build a cryptographic approval system (approval is a workflow gate; see `RULES.md` threat model).
- Do not support non-Orca hosts.

## 3. Acceptance Scenarios (`V5-01`–`V5-08`)
- **V5-01 (Small task):** 0 new Orca sessions, 0 files created, median `wall_s` within 1.2x of plain CLI on `bench/`.
- **V5-02 (Tool scoping):** Scoped launch for `scout`/`quill`/`gauge` exposes only profile tools/MCP; `scout` Edit attempt refused by CLI; context budget logged.
- **V5-03 (Atlas context):** Atlas starting prompt `<= 3K` tokens with full bench installed (`bots/INDEX.md`, not full profiles).
- **V5-04 (Big task, Fishbone):** `>= 2` parallel jobs, verified handoffs, outcome check, total files within `atlas.toml` budget.
- **V5-05 (Real defect):** Cross-vendor Gauge review catches historical defects (`>= 3/5`).
- **V5-06 (Gate bugs):** Deterministic regression tests for `F-1`..`F-9` pass (including `NOT APPROVED`, `.git/` file, `.` package, `T-1`/`T-10`, concurrent `intake submit`, path confinement, dispatch-keyed retry clearing, CI `--paginate` + branch protection, missing binary exit 3).
- **V5-07 (Resume):** Mid-job kill -> `atlas reconcile` reuses verified jobs and retries once; 2nd reconcile dispatches nothing; failed retry clears marker and becomes retry-eligible again.
- **V5-08 (Lint & docs):** `atlas bots lint` passes; zero duplicate rule IDs across repo docs.

## 4. Unattended Progression — First Draft Scope

This increment narrows the reliability work to durable, restartable progression through work whose evidence is already available. It preserves the v5 goals above; it does not claim that the full unattended Orca workflow is live-validated.

### In scope
- An opt-in `atlas coordinate {tick,watch,status,cancel,attest} PROJECT_DIR` interface that can be run as a local supervised process or through repeated scheduler-invoked ticks, independent of the chat session.
- A project-local `COORDINATOR.json` contract that binds one run to a full Git candidate SHA, a single registered repository workspace, and an exact native Orca task ID for every Fishbone job. State lives under the project's `.atlas/` directory. The workspace checkout stays on the bound candidate and job output stays under the project.
- Initially serial progression over scoped native jobs. The coordinator adopts a worker only when its native identity matches the recorded dispatch/terminal; ambiguous failures block to avoid duplicate work. No workspace-chat fallback.
- Optional per-job gates for local checks, independent approval, live acceptance, and owner authorization. Explicit attestations name the candidate and a project-relative evidence file, whose content is hashed.
- Persist progression decisions so a fresh CLI process can resume without relying on in-memory state.
- Reuse only evidence tied to the exact task/project and exact candidate under review. Missing, stale, malformed, or mismatched evidence blocks progression and remains visible as a blocker.
- Distinguish locally verifiable/offline evidence (for example, repository artifacts and deterministic checks) from live Orca evidence (worker settlement, runtime status, and live Scout/Gauge behavior). Offline evidence must not be presented as proof that a live worker completed or a live reviewer approved.
- Keep candidate-bound approval and CI gates: approval and passing required checks must refer to the exact candidate being advanced. A candidate change invalidates prior candidate-bound evidence.
- Surface unresolved prerequisites instead of marking work complete. A live dependency that cannot be confirmed stays pending for an operator or a later live-validation pass.

### Acceptance for this increment
- A restart can continue from persisted state using exact identifiers and verified evidence, without dispatching already-verified work again.
- A mismatched task, project, or candidate cannot satisfy an evidence gate.
- Offline checks can establish only the local facts they actually observe; unavailable live Scout/Gauge execution or settlement is reported as unverified/pending.
- `ready_to_merge` remains distinct from authorization to merge, push, or deploy.
- Every Fishbone job is mapped to its exact preregistered native task ID; missing or duplicate identity mappings block that job.
- Gate attestations bind to the full candidate SHA and hash the referenced project-relative evidence. Changing candidate invalidates the attestation for the new candidate.
- Ambiguous native task/worker ownership blocks progression rather than creating a possible duplicate worker.
- Cancellation stops scheduling immediately and stays pending while exit of an owned worker remains unconfirmed.

### Explicitly pending
- Live validation of unattended Scout and Gauge dispatch, completion, and restart behavior.
- Scoped Gauge execution and end-to-end worker settlement validation where not demonstrated by live evidence.
- Project outcome assembly, coordinator-owned review persistence and settlement, and a final delivery summary with independently verified results and CI.
- Full telemetry coverage and validation of every unattended transition. Existing metrics requirements remain in force, but this increment does not claim complete live telemetry.

See **[`docs/unattended-progression.md`](docs/unattended-progression.md)** for the evidence boundary and review checklist. The status of these items must be updated from recorded evidence, not inferred from offline tests.

## 5. Unattended Execution Efficiency

An approved brief should reach a verified local candidate without prompts between ready stages. Preserve the Small single-session route and the evidence and authorization needed for higher-risk work. See [workflow prior art](docs/workflow-prior-art.md) for the research behind the agent rules.

The following scenarios define acceptance for runtime enforcement and measurement. Agent instructions cover operator behavior today. Live acceptance remains pending.

- Repeated ticks and restart with an unchanged blocked, active, or already verified job start zero new worker or reviewer sessions for it. When a specific gate is satisfied, the next eligible job starts once while independent release gates remain pending.
- An incomplete handoff or failing required local check starts zero Gauge reviews. An unchanged approved candidate reuses its verdict. Approving a changed candidate requires a new verdict and identifies checks that were rerun and criteria carried with matching inputs.
- A retryable dispatch failure stays within its retry budget across restarts. A trust, authorization, or ambiguous settlement blocker starts zero further attempts until resolved. Record each retry reason.
- A disposable smoke for a required live path exercises the riskiest prerequisite before full integration when authorized and launchable. Independent work can continue if that path is blocked.
- A representative Focused or Big run reports ready-to-dispatch delay, dispatch and review attempts, checks rerun or reused, and owner nudges. Compare against a repeatable baseline and record token counts only when Orca supplies them.
