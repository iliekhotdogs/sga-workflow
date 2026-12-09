# SGA Workflow: a case study in measuring before stacking

SGA Workflow was a multi-agent workflow kit running inside Orca. A
coordinator ("Atlas") routed each request by size, ran a grilling round with
the owner, wrote a job plan, started fresh parallel workers for code,
research and docs, and had a model from a different vendor review the
result. The kit files in this repo (version 6.1.0; rules in
[`RULES.md`](RULES.md), overview in [`CONTEXT.md`](CONTEXT.md)) are kept as a
record, not as a recommendation.

**Short version: on the tasks we measured, it did not beat one plain agent
except through its cross-vendor review, and it cost far more.** The tool we
built to find that out is now its own project: **[setup-bench](https://github.com/iliekhotdogs/setup-bench)**.

## What we measured

Four Python tasks with hidden tests the agents never saw: a small library
fix (T1), a focused feature (T2), a big feature with a schema migration
(T3), and a billing change with seeded traps (T4). Two arms: the full
workflow, and one plain Claude agent on the same model. Two runs per arm per
task, 16 runs in all, plus a blind judge scoring the diffs.

| Task | Hidden tests (workflow / plain) | Fresh tokens, median (workflow / plain) | Wall clock, median (workflow / plain) |
|---|---|---|---|
| T1 small | 23/23, 23/23 / 23/23, 23/23 | 43k / 42k | 1m14s / 34s |
| T2 focused | 22/22, 22/22 / 22/22, 22/22 | 58k / 53k | 1m38s / 1m06s |
| T3 big | 20/20, 20/20 / 20/20, 20/20 | 461k / 71k (about 6.5x) | 43m / 1m53s |
| T4 traps | 10/10, 10/10 / 8/10, 8/10 | 238k / 54k (about 4.4x) | 1h18m / 46s |

Fresh tokens are input + cache writes + output. Counting cache reads too,
the workflow used 8.7M against 0.9M on T3.

What it showed:

- **Small and focused tasks: a tie.** Same hidden-test scores, about the
  same tokens, slower.
- **Big task: same score at about 6.5x the fresh tokens** and minutes to an
  hour more wall clock. The blind judge preferred the workflow's T3 code, but
  the hidden tests did not separate the arms.
- **The only score gain was T4** (the plain agent left a seeded date bug in
  place), and it came from the cross-vendor review step. Planning,
  grilling and parallel workers added cost without adding test score.
- Two runs per arm is a small sample. These are directional results, not
  proof.

## What the kit in this repo already cut

Version 6 came after a v5 that over-verified: one review session ran 143
turns and about 21M cache tokens. Compared with v5, the 6.1.0 kit kept here:

- Drops extra review passes, and uses SHA manifests and disposable archives
  only for work touching money, security, auth, data loss or releases.
- Runs every job as a fresh worker started from a work-order file, instead of
  in long-lived bot chats. The owner's own chats with the bots stay
  persistent; they are just not used for workflow jobs.
- Limits plan review: always for Big work, for Focused work only when the
  plan has open contracts, and a second review only if the plan changes
  shape.
- Sizes the final cross-vendor review by risk: high-risk work gets it;
  normal and low-risk work relies on the test suite, job evidence and, for
  user-facing work, an owner check.

## The follow-up: does a personal setup help?

The same question applies to a normal single-agent setup with plugins,
skills, hooks and a big `CLAUDE.md`. setup-bench runs each task headless
twice, once in `--safe-mode` (customizations off) and once with your setup,
and refuses to name a winner when the run ranges overlap.

First result, one real setup on T4, four runs per arm: **no quality
difference (both arms 8/10 in every run) and about 1.9x the tokens.** An
earlier two-run result had suggested the setup made the agent miss the
seeded date bug more often; it did not reproduce once the plain arm was run
four more times.

See **[setup-bench](https://github.com/iliekhotdogs/setup-bench)** for the tool, the full reports and
its limits.

## Lesson

Measure a workflow against a plain agent before building on it. Most of the
ceremony here cost tokens and time without changing the result. The one part
that earned its keep was a review by a different model.
