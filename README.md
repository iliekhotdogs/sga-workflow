# SGA Workflow v6

Capability-scoped multi-agent workflow kit for [Orca](https://github.com/orca-cli) (`1.4.284+`).

All normative rules live in **[`RULES.md`](RULES.md)**. Bot profiles live in **`bots/*.yaml`** (indexed in **[`bots/INDEX.md`](bots/INDEX.md)**) and model tiers in **[`models.yaml`](models.yaml)**.

## Install & Uninstall

```bash
./install.sh          # refuses to overwrite ~/.local/bin/atlas without --force
./install.sh --force  # overwrite an existing install
./uninstall.sh        # remove ~/.local/bin/atlas and ~/.agents/skills/atlas
```

## Roster (v6)

| Role | Agent | Does |
| --- | --- | --- |
| **Atlas** | codex, deep | Grills open decisions, writes `BRIEF.md` + `FISHBONE.json`, starts workers, closes jobs, integrates, delivers. Small tasks itself. |
| **Forge** | codex, balanced | Code, tests, Python analysis, frontend + browser evidence. Skills: `tdd`, `incremental-implementation`, `ponytail`, `browser-testing-with-devtools`. |
| **Scout** | Antigravity, fast | Primary-source research into `artifacts/`. |
| **Quill** | Antigravity, balanced | Markdown deliverables. |
| **Gauge** | Antigravity, review-xvendor | Fresh-context reviewer in three modes: `plan`, `diagnose`, `review`. Cross-vendor with Forge. |

Every job runs as a **fresh** native Orca worker started from a work order. Check `agy models` for the configured Gemini IDs before launching Antigravity workers. The optional **Vex** red-team role uses Antigravity's deep tier.

## Quickstart

```bash
./install.sh --force && atlas bots lint
atlas init my-feature --goal "Build feature X" --route Big --ac "Users see X" --workspace /path/to/repo
# Atlas writes FISHBONE.json and orders/<FB-ID>.md from templates/, then:
atlas fishbone lint /path/to/repo/projects/<id>
atlas wave /path/to/repo/projects/<id> --dry-run     # see what would start
atlas wave /path/to/repo/projects/<id>               # start READY jobs in parallel; Orca wakes Atlas on worker_done
atlas resume /path/to/repo/projects/<id>
# Commit the verified candidate, outcome evidence and review order, then:
atlas fishbone finish /path/to/repo/projects/<id>
atlas review /path/to/repo/projects/<id>             # when the route requires review
atlas approval /path/to/repo/projects/<id>           # after Gauge completes
```

## Workflow

```mermaid
flowchart TD
    U[Goal from owner] --> R{Route R-01}
    R -->|Small| S[Atlas does it + one check] --> D[Deliver]
    R -->|Focused / Big| G[One grill round R-02 -> BRIEF.md]
    G --> P[FISHBONE.json + lint R-03]
    P -->|Big| PC[Fresh Gauge: plan check R-04]
    P -->|Focused| W
    PC --> W[atlas wave: up to 4 fresh workers in parallel R-05..07]
    W --> E[Atlas ends turn; Orca wakes it on worker_done]
    E --> C{atlas resume R-08}
    C -->|pass| W
    C -->|failed twice| DG[Fresh Gauge: diagnose R-09] --> P
    C -->|all closed| I[Integrate + outcome check]
    I -->|Review required| RV[atlas review R-10, max 2 rounds]
    I -->|Review optional| D
    RV -->|CHANGES_REQUIRED| W
    RV -->|APPROVED| D
    RV -->|ESCALATE| O[Owner decides]
```

## Documentation
- **[`CONTEXT.md`](CONTEXT.md)** — Everything needed to understand the workflow, in one place. Start here.
- **[`RULES.md`](RULES.md)** — 14 short normative rules.
- **[`ARCHITECTURE.md`](ARCHITECTURE.md)** — Module map and Orca 1.4.284 terminal-scoping topology.
- **[`PILOT.md`](PILOT.md)** — first live test of v6.
- **[`PRD.md`](PRD.md)** — v5 product goals and acceptance criteria (`V5-01`–`V5-08`).
- **[`docs/fishbone.md`](docs/fishbone.md)** — Fishbone board schema and CLI usage.
- **[`docs/unattended-progression.md`](docs/unattended-progression.md)** — Evidence boundaries and first-draft scope for durable unattended progression.
