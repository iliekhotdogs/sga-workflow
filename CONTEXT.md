# Context — SGA Workflow

The one-stop orientation for anyone (human or agent) who needs to understand this workflow. It explains **what SGA Workflow is, why it works the way it does, and where every piece lives**.

> `RULES.md` is the only normative source. If this file and `RULES.md` disagree, `RULES.md` wins. This file summarizes and links; it does not add rules.

Current version: **6.1.0** (`VERSION`). Requires Orca `1.4.284+` and Python 3.10+.

---

## 1. What it is, in one paragraph

SGA Workflow is a multi-agent workflow kit that runs on [Orca](https://github.com/orca-cli). The owner gives a goal. **Atlas**, the coordinator, asks open questions once, writes a brief and a plan, starts fresh worker agents in parallel to do small jobs, checks each job mechanically, gets one independent review, merges everything locally, and stops. The owner comes back to a verified local result. Nothing is pushed, PR'd, or deployed without the owner's explicit OK.

## 2. Goal and design principles

**Goal:** an approved brief reaches a verified local deliverable with as few owner interventions and as little model context as possible, and survives a coordinator restart.

| Principle | What it means in practice |
| --- | --- |
| Ask once | Atlas grills open decisions in one round, records them in `BRIEF.md`, then proceeds without routine check-ins. Later decisions become Orca gates. |
| Small jobs, wide plan | Each Fishbone job: one outcome, one owner, ≤ 3 outputs, ≤ 30 min of work, one check < 2 min. Independent jobs run in parallel. |
| Fresh workers | Every job is a new native Orca worker started from a work-order file. No leftover context, no long-lived bot chats doing workflow jobs. |
| Verify once, at the right level | Worker runs its check; Atlas closes it mechanically (no model turn) and never reruns a passed check. |
| Fresh eyes only where they pay | Gauge (independent reviewer) appears at exactly three points: plan check (Big only), diagnosis of a job that failed twice, final review. |
| Cross-vendor review | Gauge's model vendor must differ from every author it reviews. No independent vendor available → owner gate, not a same-vendor review. |
| Proportional proof | Heavy evidence (SHA manifests, archives, CI gates) only for money, security, auth, data loss, or release work. |
| Restart-safe | All progress is on disk. `atlas resume` picks up from receipts with zero duplicate starts and zero reruns. |
| Owner stays in control | Atlas never pushes, merges remotely, opens a PR, or deploys unasked. |
| Thin coordinator context | Atlas passes paths, not file contents, and reads handoffs, not transcripts. |

**Why v6 looks like this:** v5 over-verified. One Gauge session ran 143 turns and ~21M cache tokens. v6 cut extra review passes, SHA manifests and archives by default, and moved from persistent bot chats to fresh native workers.

## 3. Roster

Profiles live in `bots/*.yaml`; `bots/INDEX.md` is generated from them. Model tiers resolve through `models.yaml`.

| Role | Agent / tier | Job | Can write | Notable denies |
| --- | --- | --- | --- | --- |
| **Atlas** | codex / deep | Coordinator: route, grill, plan, start workers, integrate, deliver. Does Small work itself. | `projects/**` | web, `git push` |
| **Forge** | codex / balanced | Code, tests, Python analysis, frontend + browser evidence for one job. | job outputs | web, `git push` |
| **Scout** | antigravity / fast | Primary-source research with quotes and links. | `artifacts/**` | `Edit` |
| **Quill** | antigravity / balanced | Markdown deliverables only. Invents nothing. | `*.md` | web |
| **Gauge** | antigravity / review-xvendor, fresh context | Reviewer in `plan`, `diagnose`, or `review` mode. Never edits deliverables. | `qa/**` | `Edit`, web, `git push` |
| **Vex** *(optional)* | antigravity / deep, fresh context | Red-team audit, opt-in only. | `qa/REDTEAM-*.md` | `Edit`, `Bash`, web |

Model tiers (`models.yaml`):

| Tier | antigravity | codex | gemini |
| --- | --- | --- | --- |
| fast | `gemini-4-hydrogen-medium` | `gpt-5.1-codex-mini` | `gemini-2.5-flash` |
| balanced | `gemini-4-carbon-medium` | `gpt-5.3-codex` | `gemini-2.5-pro` |
| deep | `gemini-4-neon-high` | `gpt-5.3-codex` | `gemini-2.5-pro` |
| review-xvendor | `gemini-4-neon-high` | `gpt-5.3-codex` | `gemini-2.5-pro` |

Check `agy models` for the Gemini IDs actually configured before launching Antigravity workers. MCP servers are empty and default-deny.

Note: on native Antigravity, tool/MCP scope in the profiles is guidance, not enforcement. Direct `atlas dispatch` reports `UNENFORCED: tools,mcp` for those roles.

## 4. Routes (R-01)

| Route | When | What happens |
| --- | --- | --- |
| **Small** | Bounded, reversible, no open decision, one meaningful check | Atlas handles it in-session with zero workers and project files. |
| **Focused** | One consequential deliverable, one needing independent judgment, or one otherwise unsuitable for Small | Typically one implementer. Final review when consequential, user-facing, or judgment-dependent. |
| **Big** | Dependent deliverables need coordination or an open decision changes what other workers can build | Full loop below. |

Escalating a route keeps all finished work.

## 5. The loop (Focused / Big)

```mermaid
flowchart TD
    U[Goal from owner] --> R{Route}
    R -->|Small| S[Atlas does it + one check] --> D[Deliver]
    R -->|Focused / Big| G[One grill round -> BRIEF.md]
    G --> P[FISHBONE.json + lint]
    P -->|Big| PC[Fresh Gauge: plan check]
    P -->|Focused| W
    PC --> W[atlas wave: up to 4 fresh workers]
    W --> E[Atlas ends turn; Orca wakes it on worker_done]
    E --> C{atlas resume}
    C -->|pass| W
    C -->|failed twice| DG[Fresh Gauge: diagnose] --> P
    C -->|all closed| I[Integrate + outcome check]
    I -->|Review required| RV[atlas review, max 2 rounds]
    I -->|Review optional| D
    RV -->|CHANGES_REQUIRED| W
    RV -->|APPROVED| D
    RV -->|ESCALATE| O[Owner decides]
```

Step by step (from `skills/atlas/SKILL.md`):

1. **Route** the request.
2. **Grill** once: numbered questions with recommended answers. `atlas init <slug> --goal "…" --route Big --ac "…" --workspace <repo>` writes `BRIEF.md`.
3. **Plan:** write `FISHBONE.json` from `templates/`, run `atlas fishbone lint`. Big → one Gauge `plan` worker; apply blocking findings.
4. **Wave:** write `orders/<FB-ID>.md` for each READY job from `templates/WORK-ORDER.md`, commit the project folder (so worker worktrees see it), run `atlas wave <project>`. **End the turn.** Never poll, sleep, or watch.
5. **On every wake or restart:** check `.atlas/forge-merge/` for saved reconciliation state, then `atlas resume <project>`. It integrates completed jobs and starts newly READY ones (cap 4 active total). Close gap → send once via `orca orchestration send --to dispatch:<id>`. Failed twice → Gauge `diagnose`, re-cut the job. Never a third blind retry.
6. **Integrate:** `atlas integrate` pins worker SHAs, merges locally, closes jobs. Run the outcome check once.
7. **Review when required:** Before building, check reviewer availability with `atlas review <project> --preflight`. Commit the review order, candidate and outcome evidence, then run `atlas fishbone finish <project>` and `atlas review <project>`. Collect with `atlas approval <project>`. Max 2 rounds.
8. **Deliver:** `atlas cleanup <project>` removes merged worktrees once exit is positively verified. Report per job: outcome, evidence path, risks. Stop.

## 6. Key artifacts

### Project folder (`<repo>/projects/<YYYY-MM-DD-slug>/`)

| Path | Written by | Purpose |
| --- | --- | --- |
| `BRIEF.md` | Atlas | Goal, decisions, `AC-NN` acceptance criteria, status, next action. |
| `FISHBONE.json` | Atlas | The only plan: outcome, outcome check, jobs (`id`, `title`, `owner`, `needs`, `ac`, `outputs`, `check`). |
| `orders/<FB-ID>.md` | Atlas | Work order each worker starts from. Also `PLAN.md`, `REVIEW-N.md` for Gauge. |
| `artifacts/` | Workers | Job outputs. Code jobs write `artifacts/<FB-ID>.md` listing changed files; code lives in the repo. |
| `handoffs/HANDOFF-<FB-ID>.md` | Workers | ≤ 40 lines: outputs, result, check, risks. Parsed by `fishbone close`. |
| `verification/evidence/<FB-ID>.md` | Workers | `Check:`, `Observed:`, `Result: PASS`/`FAIL`. |
| `qa/attempts/<attempt>/REVIEW-round-N.md` | Gauge | `Candidate:` 40-hex SHA + one verdict token. |
| `FINAL_DELIVERABLE/` | Atlas | Assembled result. |
| `.atlas-fishbone/` | CLI | Atomic close receipts and outcome receipt. |
| `.atlas/` | CLI | `wave.json` launch intents + dispatch IDs, integration ledger, `forge-merge/` state, metrics. |

### Templates (`templates/`)

`BRIEF.md`, `FISHBONE.json`, `WORK-ORDER.md`, `HANDOFF.md`, `QA-REVIEW.md`, `FORGE-MERGE.md` (Atlas runbook for parallel Forge merge conflicts), `RECONCILIATION.md` (neutral Forge's work order for a conflict).

### Fishbone job states

`READY`, `BLOCKED`, `VERIFIED`, `STALE`. `atlas fishbone show` prints them plus critical path and parallel width.

### Verdict tokens

`APPROVED`, `CHANGES_REQUIRED`, `ESCALATE_CIRCUIT_BREAKER`. An approval is bound to one candidate commit; `atlas approval` rejects a verdict for an older HEAD.

## 7. CLI reference (`bin/atlas`)

**Daily path**

| Command | Does |
| --- | --- |
| `atlas doctor` | Check Orca CLI, runtime readiness, install parity. |
| `atlas bots lint` | Validate `bots/*.yaml`, regenerate checks for `INDEX.md`. |
| `atlas init` | Create a project and its `BRIEF.md`. |
| `atlas projects` / `atlas status` | List projects / show one (read-only). |
| `atlas fishbone lint\|show\|ready\|close\|finish` | Plan validation, status, dispatch gating, mechanical close, outcome receipt. |
| `atlas wave <project> [--dry-run]` | Start READY jobs as fresh native workers (max 4 active); records intents so reruns never double-start. |
| `atlas resume <project>` | Wake/restart sweep: `integrate` completed jobs, then `wave` new READY ones. Idempotent. |
| `atlas integrate` | Pin worker SHA, merge locally (`--no-ff <sha>`), close the job. Idempotent. |
| `atlas review <project>` | Start or recover one independent Gauge review of the verified candidate. |
| `atlas approval <project>` | Collect the verdict from the completed review attempt and validate it against HEAD. |
| `atlas cleanup <project>` | Remove merged worker worktrees after verified exit. |
| `atlas forge-merge plan\|regenerate\|bind\|gate\|decision\|verify` | Parallel Forge conflict reconciliation (see `templates/FORGE-MERGE.md`). |

**Hardened / legacy (R-11 only)**: `coordinate`, `dispatch`, `reconcile`, `verify-handoff`, `verify-approval`, `check-ci`.

**Other**: `metrics` (median/p90 per route from `.atlas/metrics.jsonl`), `bench` (`--mode firm|plain` against `bench/`), `intake` (off by default in `atlas.toml`), `run`.

## 8. Orca integration

| Orca concept | How SGA Workflow uses it |
| --- | --- |
| `orca orchestration worker-start --spec-file <order>` | How every job starts (via `atlas wave`). Antigravity gets `--model <id>` from `models.yaml`. |
| `worker_done` wake | Orca wakes Atlas when a worker finishes. Atlas never polls. |
| Worktrees | Parallel Forge waves isolate every writer in its own worktree. Other waves use the repo checkout. |
| `orca orchestration send --to dispatch:<id>` | Send a close gap or review findings back to the owning worker. |
| `orca orchestration ask` | A worker blocked on a decision asks instead of guessing. |
| `orca orchestration gate-create` | Owner decision gates on specific jobs. |
| `worker-show` | Source of truth for lifecycle. Absence from `worker-list` is never treated as exit. |
| Persistent bot chats (`~/.orca/bots/*`) | For the owner to talk to. Not used for firm jobs. `SOUL.md` is owner-editable; Orca owns `AGENTS.md`, `CLAUDE.md`, `bot.json`. |

## 9. Restart and recovery

Guarantees (scenarios RG-1 to RG-7 in `docs/v6-remediation-prd.md`, covered offline with a fake Orca and real Git, mainly in `tests/test_v6_remediation.py`):

- Killed after launch, before the ledger write → recovered by request ID/title, zero duplicate starts.
- Killed after merge, before receipts → replay does zero repeated merges and runs zero checks.
- Missed wake → one `resume` integrates every finished job and starts dependents exactly once; a second `resume` starts nothing.
- Gated jobs stay `BLOCKED` while others advance.
- Live workers are integrated but never cleaned up.
- Concurrency cap is total active attempts, not per wave.
- Gauge vendor selection is per model vendor; no independent vendor → skipped with a blocker.

If anything breaks: give Atlas the project folder and say "resume". It runs `atlas fishbone show` / `atlas resume` and starts nothing that already passed.

## 10. Hard boundaries

- No push, remote merge, PR, or deploy without explicit owner OK.
- No third blind retry of a failing job.
- No same-vendor final review.
- No rerunning a check a worker already passed (only for a gap or contradiction).
- Workers write only their declared outputs and never start other workers.
- Max 2 review rounds, then escalate to the owner with evidence.

## 11. Install

```bash
./install.sh --force && atlas doctor && atlas bots lint
./uninstall.sh
```

Installs the CLI to `~/.local/bin/atlas` and skill assets (`SKILL.md`, `RULES.md`, `bots/`, `templates/`, `models.yaml`, `atlas.toml`, `VERSION`) to `~/.agents/skills/atlas`. Windows: `install.ps1` / `bin/atlas.cmd`. `install.py` is the shared implementation (symlink, or copy mode).

CI (`.github/workflows/ci.yml`) runs `atlas bots lint` and the offline unittest suite on Ubuntu, macOS, and Windows × Python 3.10 / 3.12.

## 12. Repo map

| Path | What |
| --- | --- |
| `RULES.md` | 14 normative rules (R-01 to R-14). Read first. |
| `README.md` | Overview, roster, quickstart, flowchart. |
| `skills/atlas/SKILL.md` | Atlas's operating loop. |
| `ARCHITECTURE.md` | Module map and legacy scoped-launch topology. |
| `bots/`, `models.yaml`, `atlas.toml` | Roles, model tiers, budgets/intake/metrics config. |
| `templates/` | Every file Atlas or a worker fills in. |
| `bin/` | CLI and modules (`atlas_wave`, `atlas_fishbone`, `atlas_forge_merge`, `atlas_reconciliation`, `atlas_io`, …). |
| `tests/` | Offline suite with a fake Orca (`tests/fakebin.py`) and real Git. |
| `PILOT.md`, `release-evidence/` | Live runs: v3, v4, v6 pilot. |
| `docs/` | Fishbone CLI, PRDs (v6 remediation, workflow efficiency), prior art, legacy unattended-progression guide. |
| `examples/` | Worked examples (v3, v4) and skill-routing work-order samples. |
| `firm-memory/` | Correction log and playbooks (see §14). |
| `bench/` | Benchmark tasks and RTK pilot. |

## 13. Evidence so far

- **v6 pilot (2026-12-03):** interval timer on a disposable repo. ~14 min brief to delivery, 7 fresh workers (4 in parallel), zero owner interventions. Gauge plan check found 3 blockers that were fixed; final review `APPROVED` round 1. `npm test` 10/10, browser walkthrough clean. Details in `PILOT.md`.
- **Offline:** full suite plus `bots lint` green in CI on three OSes.
- **Not yet proven live:** restart/missed-wake recovery on a real Orca run (offline only so far), paired/remote hosts (`--environment local` only).

## 14. Known gaps and legacy content

- `firm-memory/playbooks/*` and `firm-memory/correction-log.md` predate v6 and name retired roles (Helm, Compass, Prism, Ledger, Grunt, Relay). The lessons (file-based handoffs, explicit owners, version-bound approval) still hold; the staffing does not.
- `ARCHITECTURE.md` "Legacy" section and `docs/unattended-progression.md` describe the v5 `coordinate`/`dispatch` path, kept for R-11 hardened work.
- `PRD.md` holds v5 goals; v6 scope lives in `docs/v6-*-prd.md`.
- Some CLI help strings and `atlas.toml` comments still say "v5".
- Fishbone outputs must sit under the project dir, so code paths go in the work order and `artifacts/<FB-ID>.md`.
- RTK output compression is an opt-in pilot (`bench/rtk_pilot.py`), adopted only at ≥ 25% less output with equal diagnostics.

## 15. History

| Version | PRs | Change |
| --- | --- | --- |
| v4 | #1 | Earlier firm structure. |
| Fishbone | #2 | Fishbone board planning, gating, reconciliation. |
| v5 | #4–#6 | Capability-scoped dispatch, handoff byte verification, durable native handoffs. Over-verified (see §2). |
| v6 | #7, #8 | Lean loop: fresh parallel native workers, verify once, three Gauge points. |
| v6 efficiency | #9 | Restart recovery, skill routing in work orders, Forge conflict reconciliation. |
| v6.1 | #10 | Restart-safe integration ledger, candidate-bound approval, CI rulesets, Windows support. |

## 16. Glossary

- **Atlas** — the coordinator agent.
- **Fishbone** — the job DAG in `FISHBONE.json`; "bones" are jobs, cut wide for parallelism.
- **Wave** — one batch of READY jobs started together by `atlas wave`.
- **Work order** — `orders/<FB-ID>.md`, the spec file a fresh worker starts from.
- **Handoff** — the worker's short report file.
- **Candidate** — the exact commit under review.
- **Gate** — an Orca owner-decision point attached to a job.
- **Close** — mechanical verification of handoff + outputs + evidence; no model turn.
- **Resume** — idempotent sweep run on every wake or restart.
- **Cross-vendor** — reviewer model from a different vendor than the authors.
- **Owner** — the human running SGA Workflow.
