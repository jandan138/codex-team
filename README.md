# codex-team

`codex-team` is a planner-first supervisor for native `codex`.

It gives teams a stricter, more traceable multi-worker runtime without
replacing the native `codex` command and without requiring invasive repository
changes.

Use it when you want:

- team-mode execution with an explicit plan before workers start
- persistent run state with `status`, `watch`, `logs`, `resume`, and `replan`
- worktree isolation and merge artifacts for write tasks
- runtime validation gates before a run is treated as complete
- proof-backed confidence for merge, failure, recovery, and queue flows

Start here:

- new to the project: `docs/getting-started.md`
- latest proof evidence: `docs/proof-results.md`
- latest release notes: `docs/releases/v0.1.0.md`

## At A Glance

`codex-team` is for teams that want native `codex` execution with a more
structured runtime:

- planner-first team mode instead of ad hoc multi-agent behavior
- persisted runs with `status`, `watch`, `logs`, `resume`, and `replan`
- worktree isolation and merge artifacts for write tasks
- runtime validation gates before a run can be treated as complete
- queue and daemon support for detached or background execution

Current readiness:

- internal-alpha gate: satisfied
- beta-proof gate: satisfied
- latest proof evidence: see `docs/proof-results.md`

## What It Does

At a high level, `codex-team` keeps native `codex` as the execution engine and
adds:

1. task classification into single-agent or team mode
2. stage-graph planning before execution
3. per-worker workspace isolation
4. structured handoff and runtime context persistence
5. validation, merge, recovery, and proof tooling

## Current scope

This repository currently implements the process specification layer and the
phase-7 supervisor runtime:

- a standalone `codex-team` launcher skeleton
- externalized `.codex/` profiles kept in this repository
- a strict planner-first model
- plan preview generation before execution
- stage-graph execution with serial and parallel stages
- barrier waiting with persistent run artifacts
- pluggable worker backends (`dry-run`, `codex`, and test-only scripted backend)
- persisted lifecycle commands: `status`, `resume`, `replan`
- observability commands: `status --latest`, `watch`, and `logs`
- configurable workspace isolation (`auto`, `none`, `worktree`)
- stall detection via per-worker timeout
- default policies for mode selection, waiting, replanning, and write ownership
- a project-specific profile for `AutoFigure-Edit`

## Principles

1. Native `codex` remains untouched.
2. `codex-team` is the entry point for team orchestration.
3. Explicit `agent team` always forces team mode.
4. Non-trivial tasks may also enter team mode automatically.
5. The lead plans first, shows a short preview, then execution begins.
6. Parallelism is planned, not improvised.
7. Replanning is explicit and controlled.

## Repository layout

```text
bin/codex-team
src/codex_team/
profiles/default/.codex/
profiles/autofigure-edit/.codex/
docs/
```

## Quick start

Create a virtual environment, install in editable mode, and inspect a task plan:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
codex-team --backend dry-run --repo /home/zhuzihou/dev/AutoFigure-Edit "agent team 为当前仓库制定一个重构方案"
```

To inspect which profile would be used:

```bash
codex-team --profile-info --repo /home/zhuzihou/dev/AutoFigure-Edit
```

To run the full automated test suite:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Phase-3 lifecycle commands

Phase 3 adds persisted run lifecycle commands:

```bash
codex-team status <run_id>
codex-team resume <run_id>
codex-team replan <run_id> "new task"
```

These commands operate on run artifacts stored under the configured state directory.

## Phase-4 observability commands

Phase 4 adds inspection commands for in-progress and completed runs:

```bash
codex-team status --latest --repo /home/zhuzihou/dev/AutoFigure-Edit
codex-team watch --latest --repo /home/zhuzihou/dev/AutoFigure-Edit --show-events
codex-team logs <run_id> --kind events
codex-team logs <run_id> --kind message --stage implement --worker implementation-engineer
```

`watch` polls persisted run state and exits when the run reaches `completed` or `failed`,
or when its timeout/iteration limit is reached.

## Real backend verification

For a small real end-to-end validation against native `codex`, use a tiny read-only task first:

```bash
codex-team run \
  --backend codex \
  --state-dir /tmp/codex-team-state \
  --repo /home/zhuzihou/dev/codex-team \
  "看一下当前仓库是否存在 tests 目录，只用一句话回答"
```

Then inspect the resulting run:

```bash
codex-team status --latest --repo /home/zhuzihou/dev/codex-team --state-dir /tmp/codex-team-state
codex-team logs --latest --repo /home/zhuzihou/dev/codex-team --state-dir /tmp/codex-team-state --kind message
```

## Phase-5 isolation and stall control

Use worktree isolation and stall timeout controls like this:

```bash
codex-team run \
  --backend codex \
  --isolation worktree \
  --stall-timeout 120 \
  --repo /home/zhuzihou/dev/codex-team \
  "agent team 调研当前仓库是否存在 tests 目录，只用两句话总结"
```

Rules:

- `auto`: use source repo for single-agent runs; prefer worktree for team runs when safe
- `none`: always run in the source repo
- `worktree`: attempt worktree isolation for each worker
- if the source repo is dirty, worktree mode falls back to the source repo and records a note in events and worker metadata
- if a worker exceeds `--stall-timeout`, it is marked `stalled`, the run becomes resumable/replannable, and later stages do not execute

## Worktree smoke and merge recovery

Use the clean-repo smoke command to verify that multiple real workers can run in separate
worktrees:

```bash
codex-team smoke-worktree \
  --backend codex \
  --repo /path/to/clean/repo \
  --state-dir /tmp/codex-team-smoke
```

The smoke run passes only if:

- the run completes
- every worker result reports `workspace_mode=worktree`
- a smoke report is written to `smoke_worktree.json`

For write-capable worktree workers, `codex-team` exports per-worker merge artifacts:

- `workers/<stage>__<role>/patch.diff`
- `workers/<stage>__<role>/changed_files.txt`
- `workers/<stage>__<role>/merge.json`

Inspect or apply them with:

```bash
codex-team merge <run_id> --strategy plan
codex-team merge <run_id> --strategy apply-safe
```

`apply-safe` only applies patches when the source repository is clean and worker file sets do
not overlap.

## Phase-7 heartbeat and detached execution

`codex-team` now supports finer worker heartbeat tracking and detached supervisor runs.

Run a background job:

```bash
codex-team run \
  --backend dry-run \
  --detach \
  --repo /path/to/repo \
  "agent team 后台执行一个小任务"
```

Then inspect it:

```bash
codex-team status <run_id>
codex-team watch <run_id>
codex-team logs <run_id> --kind heartbeat --stage implement --worker implementation-engineer
```

Behavior:

- `--detach` returns immediately with a `run_id` and supervisor pid
- the detached child continues execution and updates `summary.json`
- workers emit liveness/progress heartbeats into `heartbeat.json`
- `events.jsonl` also records `worker_heartbeat` events
- stall detection now uses observed progress heartbeats, not only coarse total runtime

## Documents

- `docs/getting-started.md`: beginner-friendly installation and usage guide
- `docs/changelog.md`: PR-style summary of the major implementation milestones
- `docs/releases/v0.1.0.md`: release notes for the current proof-backed baseline
- `docs/process-spec.md`: system behavior and execution contract
- `docs/plan-schema.md`: first-pass plan structure
- `docs/runtime-platform-plan.md`: fully landed roadmap for merge recovery,
  cleanup, heartbeat recovery, and queue/daemon mode
- `docs/one-shot-sdd-plan.md`: roadmap for dynamic planning, ownership
  partitioning, structured handoff, and one-shot code-plus-test execution
- `docs/runtime-proof-plan.md`: proof roadmap for hygiene, merge, failure,
  recovery, and internal-alpha gating
- `docs/runtime-beta-proof-plan.md`: next-stage proof roadmap for merge
  conflicts, daemon behavior, cross-repo confidence, soak, and beta gating
- `docs/proof-results.md`: latest successful real proof runs
- `docs/runbooks/runtime-proof.md`: operator runbook for executing proofs
- `docs/runbooks/internal-alpha.md`: internal-alpha release checklist
- `docs/runbooks/beta-gate.md`: beta release checklist
