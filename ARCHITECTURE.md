# Architecture — SGA Workflow v6

Normative rules live in **[`RULES.md`](RULES.md)**.

## Module Map
- `bin/atlas` — CLI entry point (`doctor`, `init`, `projects`, `status`, `reconcile`, `fishbone`, `bots`, `dispatch`, `metrics`, `bench`, `verify-handoff`, `verify-approval`, `check-ci`, `run`, optional `intake`).
- `bin/atlas_wave.py` — `atlas wave <project>`: starts every READY Fishbone job (max 4) as a fresh native `orca orchestration worker-start --spec-file orders/<FB-ID>.md`, picks the agent from the role profile, gives parallel Forge jobs child worktrees, and records dispatches in `.atlas/wave.json` so a re-run never double-starts. This is the default execution path.
- `bin/atlas_bots.py` — Zero-dependency YAML/TOML parser, `bots/*.yaml` linter, `bots/INDEX.md` generator, and scoped Orca terminal launch builder.
- `bin/atlas_fishbone.py` — Fishbone DAG loader, `fishbone lint` (size limits, tool compatibility, critical path/width), verification receipts, and outcome proof.
- `bin/atlas_io.py` — `flock` + temp-file + `os.replace` atomic JSON and JSONL I/O.
- `bin/atlas_metrics.py` — `<workspace>/.atlas/metrics.jsonl` logger and median/p90 aggregator.
- `bin/atlas_bench.py` — `atlas bench --mode firm|plain` runner against `bench/`.
- `bin/atlas_intake.py` — Optional intake queue and read-only GitHub connector (loaded only when `[intake] enabled = true` in `atlas.toml`).

## Legacy: Scoped Launch Topology (Orca 1.4.284)
The default path is `atlas wave`. Scout, Quill, Gauge, and Vex run as native Antigravity workers through `atlas wave` or direct `atlas dispatch`. Direct dispatch for these roles reports `unenforced: ["tools", "mcp"]` in JSON and `UNENFORCED: tools,mcp` in terminal output.

The optional hardened path for RULES R-11 requires enforced tool and MCP scope. `atlas coordinate` validates every job's role before it contacts Orca or records an attempt and rejects the board if any job lacks enforced scope. For supported scoped profiles, `atlas dispatch` applies scope to the agent CLI inside an Orca terminal and attaches it as a supervised worker owned by Atlas.

1. `atlas dispatch` atomically emits instance-keyed `.atlas/gen/<bot>-<job_id>.{mcp.json,settings.json,prompt.md}` (safe for parallel same-bot instances such as `forge` × N), injects `--brief BRIEF.md` for workers (stripped automatically for `fresh_context: true` reviewers), supports `--tier` overrides, warns on shared `forge` worktrees, and logs the context budget.
2. `orca terminal create --worktree <ws> --title "<bot> <job>" --json --command "<scoped CLI>"`
3. `orca terminal wait --terminal <handle> --for tui-idle --json` (fails fast on `agent-trust-workspace`).
4. `orca orchestration worker-start --environment local --task <task> --run <run> --terminal <handle> --json`
5. After `atlas fishbone close` verifies outputs, `atlas dispatch --release-terminal <handle>` closes the terminal and marks the receipt released.
