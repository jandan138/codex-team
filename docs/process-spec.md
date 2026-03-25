# Process Spec

This document defines the baseline behavior for `codex-team`.

## Entry model

- `codex-team` is a separate command from native `codex`.
- Native `codex` remains the base execution engine.
- `codex-team` owns planning, routing, waiting policy, stage barriers, and replanning.

## Trigger rules

1. If the user explicitly says `agent team`, force team mode even for a tiny task.
2. Otherwise classify the task as trivial or non-trivial.
3. Trivial tasks stay in single-agent mode.
4. Non-trivial tasks enter team mode.

## Planner-first rule

When a task enters team mode, the lead-planner must:

1. classify the workflow
2. choose serial vs parallel stages
3. assign role ownership per stage
4. assign write scope per worker
5. define validation commands
6. define the barrier/wait behavior
7. define when replanning is allowed

No worker may start before the plan preview exists.

## Preview-before-execute rule

Every team-mode task must show a short plan preview before execution.

The preview must include:

- mode
- reason
- workflow
- stages
- parallelism summary
- write ownership summary
- wait strategy

## Parallelism rule

- Parallelism is decided by the lead-planner during planning.
- Workers do not spawn their own workers.
- The execution graph may only change through replanning.
- Parallel workers must have non-overlapping write scopes.

## Waiting rule

- The default policy is patient wait.
- Slow workers are not terminated just for being slow.
- A worker may be interrupted only for failure, stall, dependency invalidation, or operator override.
- Barrier stages do not advance until required workers complete.

## Replanning rule

Replanning is allowed only when:

- a worker fails
- a worker stalls
- a required assumption becomes invalid
- a barrier cannot close because the plan was wrong

Replanning authority belongs to the lead-planner only.

## State model

Each run will eventually record:

- plan
- stage status
- worker status
- validation results
- risks and open items

Recommended runtime states:

- `queued`
- `running`
- `waiting_barrier`
- `completed`
- `failed`
- `stalled`
- `replanning`

## Phase-2 runtime behavior

The phase-2 supervisor runtime now enforces:

1. serial stages execute workers in order
2. parallel stages run workers concurrently
3. barrier stages wait for all planned workers
4. failed stages stop later stages
5. failures mark the run as `failed` and set `replan_required`
6. run artifacts are written under the configured runtime state directory

## Phase-3 lifecycle behavior

Phase 3 adds persisted run lifecycle operations:

1. `status` reads an existing run and renders its current summary
2. `resume` restarts execution from the first non-completed stage of a prior run
3. `replan` creates a new plan version derived from a prior run and records the parent run id
4. resumed and replanned runs must preserve parent linkage in run metadata
5. explicit replanning reasons must be recorded

## Phase-4 observability behavior

Phase 4 adds persisted run observability:

1. `status --latest` resolves the newest run for a repository profile
2. `watch` polls persisted run state until the run finishes or the caller stops watching
3. `logs` reads persisted event logs or worker-specific artifacts
4. running runs should expose incremental state through `summary.json`, not only final state
5. worker-specific logs should be addressable by `stage` and `worker` identifiers

## Real backend verification rule

Before treating a new runtime phase as usable, run at least one small real `codex` backend
verification against a read-only or low-risk task and confirm:

1. the worker process exits successfully
2. the final worker message is persisted
3. `status` and `logs` can read the resulting run artifacts

## Phase-5 workspace isolation behavior

Phase 5 adds per-worker workspace selection:

1. `none` runs workers in the source repository
2. `auto` keeps single-agent runs in the source repository and prefers worktree isolation for team runs
3. `worktree` attempts to create a detached git worktree for each worker
4. if the source repository is dirty, worktree isolation must fall back to the source repository and emit an explicit note
5. worker metadata must record the chosen workspace mode and path

## Phase-5 stall detection behavior

Phase 5 adds timeout-based stall detection:

1. each worker may be given a stall timeout
2. if the worker exceeds the timeout, it becomes `stalled`
3. a `stalled` worker makes the stage `stalled`
4. a `stalled` stage makes the run resumable and replannable
5. the stall outcome must be visible in summary, events, and worker result artifacts

## Phase-6 clean-repo worktree smoke behavior

Phase 6 adds a real smoke path for isolated workers:

1. `smoke-worktree` must refuse to run on a dirty repository
2. the smoke plan must use more than one worker before synthesis
3. all smoke workers must report `workspace_mode=worktree`
4. the smoke run must write a `smoke_worktree.json` report into the run directory

## Phase-6 merge recovery behavior

Phase 6 adds worktree result collection and safe merge recovery:

1. each worktree worker exports a patch and merge metadata when changes exist
2. merge metadata must record changed files and whether the patch is safe to apply
3. `merge --strategy plan` renders a summary of patch owners and file overlaps
4. `merge --strategy apply-safe` only applies patches when file sets do not overlap and the source repository is clean

## Phase-7 heartbeat behavior

Phase 7 refines stall handling with heartbeats:

1. workers emit liveness heartbeats while still running
2. workers emit progress heartbeats when observable progress occurs
3. progress heartbeats reset the stall deadline
4. liveness heartbeats alone do not count as progress
5. heartbeat artifacts must be persisted as `heartbeat.json` and mirrored into events

## Phase-7 detached execution behavior

Phase 7 adds detached supervisor execution:

1. `run --detach` allocates a run id before execution starts
2. the parent process returns immediately after spawning a detached child
3. the detached child owns the real execution and updates run state on disk
4. `status`, `watch`, and `logs` must work against detached runs
5. detached run summaries must record `detached=true` and the supervisor pid
