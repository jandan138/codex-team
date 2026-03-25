# Runtime Platform Plan

This document defines the next fully landed roadmap after the current phase-7
runtime. It turns the existing prototype into an operational supervisor platform.

The plan covers four capability areas:

1. merge recovery and conflict handling for worker worktrees
2. detached-run cleanup and retention
3. heartbeat-derived health states and smarter stall recovery
4. multi-run queueing and daemon mode

## Current baseline

The repository already has a usable foundation:

- per-worker workspace isolation with `auto`, `none`, and `worktree`
- per-worker merge artifact export
- `merge --strategy plan` and `merge --strategy apply-safe`
- `run --detach` with persisted run state on disk
- `status`, `watch`, and `logs` for detached runs
- progress and liveness heartbeats
- manual `resume` and `replan`

The main gaps are:

- merge safety is file-level only and stops at overlap detection
- detached execution has no retention or garbage collection policy
- heartbeat data is persisted but not elevated into operator-facing health states
- stall recovery is manual and stage-level only
- the runtime is still single-run oriented and has no persistent scheduler

## Recommended order

The order below is deliberate and should not be inverted.

1. Merge recovery hardening
2. Detached cleanup and retention
3. Heartbeat health and automated recovery
4. Queue and daemon mode

The reasoning is simple:

- worktree isolation is only operationally safe if result recovery is reliable
- detached runs already exist and can leak artifacts today
- automated recovery should build on stable persisted state and cleanup rules
- queue and daemon mode are the largest changes and should sit on top of stable
  merge, lifecycle, and recovery primitives

## Non-goals

These items are intentionally out of scope for this roadmap:

- distributed scheduling across multiple machines
- semantic auto-merge of conflicting code changes
- arbitrary in-process checkpoint/resume inside a running worker command
- automatic merge application into a dirty source repository

## Default policy decisions

This roadmap uses the following concrete defaults unless a later change request
overrides them:

- non-overlapping hunks in the same file may be auto-merged
- overlapping hunks stop automatic merge and generate a conflict report
- unresolved merge-conflict runs retain their worktrees until merged or garbage
  collected
- successful completed runs keep run artifacts for 7 days
- failed, stalled, and replan-required runs keep run artifacts for 14 days
- at least the latest 20 runs per repository are always retained
- scheduler global concurrency defaults to 2 active runs
- scheduler per-repository concurrency defaults to 1 active run
- automatic retry budget defaults to 1 retry for worktree-isolated workers and
  0 retries for source-repo workers

## Delivery phases

The roadmap is split into four implementation phases plus one hardening phase.

## Phase 8: Merge Recovery Hardening

### Target outcome

The system must safely merge independent worker results back into the source
repository, produce deterministic conflict reports for collisions, and support
an optional lead-owned conflict-resolution flow.

### Why first

Without a strong merge story, worktree isolation solves only the execution
isolation half of the problem. The system still lacks a safe convergence layer.

### Scope

Phase 8 introduces:

- hunk-aware merge planning
- stronger merge metadata
- deterministic conflict reports
- safer auto-apply with preflight checks
- optional lead-owned conflict resolution in a dedicated resolver worktree

### Milestone 8A: richer merge metadata

Add the following fields to worker merge records:

- `base_commit`
- `workspace_head_commit`
- `patch_id`
- `changed_files`
- `changed_hunks`
- `has_binary_changes`
- `has_rename_changes`
- `apply_check_status`
- `apply_check_error`
- `merge_class`
- `retention_reason`

`changed_hunks` should store parsed unified-diff locations per file, not only
the file list. That enables safe same-file merges when hunk ranges do not
overlap.

Artifacts to add:

- `workers/<stage>__<role>/merge.json` version 2
- `workers/<stage>__<role>/patch.diff`
- `workers/<stage>__<role>/changed_files.txt`
- `workers/<stage>__<role>/hunks.json`

### Milestone 8B: merge planner v2

Upgrade `build_merge_plan()` to classify worker outputs into these buckets:

- `safe_non_overlapping`
- `safe_same_file_disjoint_hunks`
- `unsafe_overlap`
- `unsafe_binary_or_rename`
- `not_applicable`

The plan output should include:

- `safe_to_apply`
- `conflict_count`
- `safe_patch_count`
- `conflicting_files`
- `conflicting_hunks`
- `blocked_workers`
- `recommended_strategy`

The recommended strategy rules are:

- apply automatically when all patches are safe
- generate a report and stop when any overlap exists
- generate a report and stop when binary or rename changes exist

### Milestone 8C: safer apply path

Replace the current all-or-nothing file-overlap check with this flow:

1. ensure the source repository is clean
2. ensure the run is in a terminal state
3. preflight every patch with `git apply --check --3way`
4. apply safe patches in deterministic worker order
5. write `merge_result.json`
6. write `merge_report.json` and `merge_report.md`

Deterministic worker order should be:

1. stage order
2. worker order inside the stage

This keeps reruns stable and simplifies debugging.

### Milestone 8D: conflict reporting

Add a report-only strategy:

```bash
codex-team merge <run_id> --strategy report
```

The report must include:

- run id
- repo root
- source HEAD
- worker owners
- safe patches
- blocked patches
- conflicting files
- conflicting hunks with line ranges when available
- unresolved worktree paths
- next-step recommendation

`merge_report.md` should be readable by both humans and a future lead agent.

### Milestone 8E: lead-owned conflict resolution

Add an opt-in strategy:

```bash
codex-team merge <run_id> --strategy lead-resolve
```

Behavior:

1. create a resolver worktree from the source repository HEAD
2. apply all safe patches automatically
3. start a single lead-owned resolution task with access to the conflict report
4. require explicit validation commands before finalizing the resolution
5. emit a new `merge_resolution.json` artifact

This strategy should remain opt-in until it has real-backend validation coverage.

### Phase-8 code touch points

Likely touched existing modules:

- `src/codex_team/merge_ops.py`
- `src/codex_team/runtime.py`
- `src/codex_team/cli.py`
- `src/codex_team/workspace.py`

Likely new modules:

- `src/codex_team/diff_ops.py`
- `src/codex_team/merge_report.py`

### Phase-8 tests

Add or expand tests for:

- different files with no overlap
- same file with disjoint hunks
- same file with overlapping hunks
- binary file changes
- rename or delete changes
- dirty source repository blocks merge
- deterministic merge ordering
- report generation for conflicts
- lead-resolve artifact generation

### Phase-8 acceptance criteria

- non-overlapping patches merge without manual intervention
- same-file disjoint hunks merge without manual intervention
- overlapping hunks never auto-apply
- every blocked merge produces a machine-readable and human-readable report
- the system never auto-applies into a dirty source repository

## Phase 9: Detached Cleanup And Retention

### Target outcome

Detached runs must leave behind only the artifacts that are intentionally
retained by policy. Finished runs should finalize their state, release owned
worktrees when safe, and allow periodic garbage collection.

### Why second

Detached execution already exists today. Cleanup is the next operational gap
after merge safety.

### Scope

Phase 9 introduces:

- explicit retention classes
- run finalization
- owned-worktree release
- stale supervisor detection
- garbage collection commands

### Milestone 9A: finalize terminal runs

Add finalization metadata to `summary.json`:

- `created_at`
- `started_at`
- `ended_at`
- `finalized_at`
- `cleanup_status`
- `retention_class`
- `retention_until`
- `gc_eligible`

Retention classes:

- `completed`
- `failed`
- `stalled`
- `replan_required`
- `merge_pending`
- `pinned`

`merge_pending` applies when a run has unresolved merge conflicts or unresolved
patch artifacts.

### Milestone 9B: owned worktree release

Each run-owned worktree should carry provenance metadata so the system can
delete only worktrees that it created.

Add:

- `run_root/worktrees_manifest.json`
- per-worker `workspace_owner.json`

Release rules:

- immediately remove worktrees for workers with no patchable changes
- immediately remove worktrees after a successful merge apply
- retain worktrees when merge resolution is still pending
- remove retained worktrees during garbage collection once retention expires

Use `git worktree remove --force` first and `git worktree prune` during GC.

### Milestone 9C: stale detached supervisor detection

Add a lightweight process liveness check:

- record `supervisor_pid`
- record `supervisor_started_at`
- record `supervisor_exited_at` when known
- mark runs as `abandoned` when the supervisor pid is gone and the run is not in
  a terminal state

Recovery rule:

- abandoned runs are resumable or replannable, but not silently rewritten

### Milestone 9D: garbage collection command

Add:

```bash
codex-team gc
codex-team gc --repo /path/to/repo
codex-team gc --dry-run
```

The GC pass should:

- scan all runs under the state root
- finalize terminal runs missing finalization metadata
- delete expired completed runs
- delete expired detached worktrees
- prune stale worktree references
- keep pinned runs untouched
- emit a `gc_report.json`

### Milestone 9E: retention policy config

Support policy overrides through CLI and environment variables later, but ship
with stable defaults first.

Default retention policy:

- keep at least the newest 20 runs per repo
- keep completed runs for 7 days
- keep failed, stalled, and replan-required runs for 14 days
- keep merge-pending runs for 14 days
- keep pinned runs until explicitly removed

### Phase-9 code touch points

Likely touched existing modules:

- `src/codex_team/cli.py`
- `src/codex_team/runtime.py`
- `src/codex_team/state_store.py`
- `src/codex_team/workspace.py`

Likely new modules:

- `src/codex_team/cleanup.py`
- `src/codex_team/retention.py`
- `src/codex_team/process_ops.py`

### Phase-9 tests

Add or expand tests for:

- finalization metadata on terminal runs
- retained versus immediately deleted worktrees
- stale pid detection
- `gc --dry-run`
- retention cutoffs by age
- minimum latest-run preservation
- merge-pending retention behavior

### Phase-9 acceptance criteria

- detached runs do not leak owned worktrees after successful merge or expiry
- old completed runs are removed by policy
- failed and stalled runs preserve extra diagnostics longer
- stale supervisors are detectable without manual filesystem inspection

## Phase 10: Heartbeat Health And Automated Recovery

### Target outcome

Heartbeat data must become actionable operator state. The system should detect
the difference between slow progress, alive-but-stuck execution, and terminal
stall, then apply a bounded recovery policy.

### Why third

This phase depends on stronger persisted state and cleanup semantics, but does
not need a daemon yet.

### Scope

Phase 10 introduces:

- richer heartbeat storage
- derived worker health states
- operator-facing health output in `status` and `watch`
- bounded automatic retry
- optional automatic replan handoff after retry exhaustion

### Milestone 10A: heartbeat history and health state

Replace the single-snapshot-only model with:

- `heartbeat.json` for latest snapshot
- `heartbeat.jsonl` for append-only history

Derived worker health states:

- `running_progressing`
- `running_alive_no_progress`
- `suspected_stall`
- `retrying`
- `stalled`
- `failed`
- `completed`

Add health fields to worker result and summary projections:

- `last_progress_at`
- `last_liveness_at`
- `progress_age_seconds`
- `liveness_age_seconds`
- `retry_count`
- `recovery_state`

### Milestone 10B: operator-facing status and watch improvements

Enhance `status` and `watch` output to surface:

- last progress age
- last liveness age
- current health state
- retry count
- whether the worker is only alive or making observable progress

`watch` should treat `stalled` as terminal, not only `completed` and `failed`.

### Milestone 10C: bounded automatic retry

Automatic retry policy:

1. if no progress is seen for `stall_timeout`, mark `suspected_stall`
2. wait for one grace window equal to `min(heartbeat_interval * 2, 10 seconds)`
3. if still no progress, terminate the worker
4. retry once when the worker ran in a run-owned worktree
5. do not auto-retry when running in the source repository
6. on retry exhaustion, mark the worker `stalled`

Retries should use a fresh worktree when isolation mode is `worktree`.

### Milestone 10D: automatic replan handoff

Add an opt-in policy:

- `--auto-replan-on-stall`

Behavior:

- disabled by default
- when enabled, exhausted stalls produce a lead-only replanning run
- the parent linkage and reason must be persisted

This step should not attempt in-process continuation. Recovery remains
stage-scoped and artifact-driven.

### Phase-10 code touch points

Likely touched existing modules:

- `src/codex_team/worker.py`
- `src/codex_team/runtime.py`
- `src/codex_team/run_ops.py`
- `src/codex_team/cli.py`

Likely new modules:

- `src/codex_team/heartbeat_ops.py`
- `src/codex_team/recovery.py`

### Phase-10 tests

Add or expand tests for:

- liveness-only workers entering `running_alive_no_progress`
- progress heartbeats resetting the stall deadline
- grace-window behavior
- one-shot automatic retry for worktree workers
- no automatic retry in source mode
- stalled runs appearing as terminal in `watch`
- auto-replan parent linkage

### Phase-10 acceptance criteria

- operators can distinguish slow progress from likely stall
- the first bounded recovery attempt happens automatically when safe
- the system never retries destructive in-source workers automatically
- exhausted stall cases remain resumable and replannable

## Phase 11: Queue And Daemon Mode

### Target outcome

The runtime must support durable queued execution, concurrency control, and
observability after the caller terminal exits.

### Why last

This is the largest architectural step. It should reuse the mature runtime,
cleanup, and recovery layers rather than reinvent them midstream.

### Scope

Phase 11 introduces:

- durable queued job records
- a single daemon per state root
- scheduling and concurrency limits
- repo-level exclusivity
- queue inspection and cancellation

### Milestone 11A: persistent job model

Add new scheduler artifacts:

- `state_root/daemon/daemon.json`
- `state_root/daemon/queue.json`
- `state_root/daemon/history.jsonl`
- `state_root/daemon/leases/`

Job states:

- `queued`
- `starting`
- `running`
- `waiting_barrier`
- `retrying`
- `completed`
- `failed`
- `stalled`
- `cancelled`
- `abandoned`

Every queued job should include:

- `job_id`
- `run_id`
- `repo_slug`
- `priority`
- `submitted_at`
- `started_at`
- `ended_at`
- `requested_by`
- `concurrency_group`
- `scheduler_note`

### Milestone 11B: daemon lifecycle

Add commands:

```bash
codex-team daemon start
codex-team daemon stop
codex-team daemon status
codex-team queue ls
codex-team queue cancel <job_id>
```

Daemon rules:

- only one daemon may manage a given state root at a time
- daemon ownership is enforced with a pid file or lock file
- daemon restart should reconstruct queue state from persisted artifacts
- the daemon should launch existing `SupervisorRuntime` executions rather than
  duplicating runtime logic internally

### Milestone 11C: scheduler policy

Default scheduler rules:

- FIFO within the same priority
- lower numeric priority means earlier dispatch
- global active-run limit defaults to 2
- per-repository active-run limit defaults to 1
- write-capable runs for the same repo never execute concurrently by default

This default protects the source repository from overlapping write workloads.

### Milestone 11D: integrate detached mode

After the daemon exists, redefine detached submission as:

- `run --detach` submits a job to the daemon when a daemon is available
- fallback mode may still spawn a standalone detached supervisor when the daemon
  is not running

This preserves backward compatibility while enabling persistent scheduling.

### Milestone 11E: cancellation and restart recovery

Add bounded control behavior:

- queued jobs may be cancelled before start
- running jobs may be marked cancelled and allowed to finalize safely
- daemon restart should detect abandoned jobs and either resume monitoring or
  mark them for operator intervention

### Phase-11 code touch points

Likely touched existing modules:

- `src/codex_team/cli.py`
- `src/codex_team/run_ops.py`
- `src/codex_team/runtime.py`
- `src/codex_team/state_store.py`

Likely new modules:

- `src/codex_team/daemon.py`
- `src/codex_team/queue_ops.py`
- `src/codex_team/locks.py`

### Phase-11 tests

Add or expand tests for:

- daemon singleton lock
- enqueue and dequeue lifecycle
- FIFO scheduling under equal priority
- global concurrency limit
- per-repository exclusivity
- cancellation before start
- daemon restart and state reconstruction
- fallback detached mode without a daemon

### Phase-11 acceptance criteria

- users can submit multiple runs without keeping a terminal open
- the system enforces concurrency limits deterministically
- repo-local write tasks do not overlap by default
- daemon restart does not lose queued jobs

## Phase 12: Hardening And Rollout

### Target outcome

Before calling the platform layer stable, run a hardening pass across all new
capabilities with real backend validation and migration checks.

### Scope

Phase 12 includes:

- migration compatibility for old run directories
- real-backend smoke coverage for merge, detach, recovery, and queue flows
- documentation and operator-runbook updates
- default-policy review after first real usage

### Required validation matrix

The hardening pass must cover at least:

- one real non-overlapping merge run
- one real conflicting merge report run
- one detached run that is later garbage-collected
- one alive-but-slow worker that avoids false stall
- one worktree-isolated stalled worker that retries once
- one daemon run with two queued jobs and a concurrency cap of 1

## Proposed implementation sequence by repository change set

The recommended commit sequence is:

1. merge metadata model and diff parsing
2. merge planner v2 and report generation
3. safer merge apply path
4. run finalization metadata
5. worktree ownership tracking and cleanup command
6. heartbeat history and health rendering
7. bounded automatic retry and optional auto-replan
8. persistent queue model
9. daemon lifecycle and scheduler policy
10. hardening, migration, and docs cleanup

## Backward compatibility rules

New code must preserve the ability to read old run directories that only contain
the current phase-7 artifacts.

Compatibility expectations:

- missing new fields should be treated as unknown, not fatal
- old `merge.json` payloads should still load with defaults
- old runs without `heartbeat.jsonl` should remain visible in `status` and `logs`
- old detached runs without finalization metadata should be finalizable by `gc`

## Definition of done

This roadmap is complete only when all of the following are true:

- worker results can be merged back safely with deterministic reporting
- detached runs finalize cleanly and old artifacts can be collected by policy
- heartbeat data drives operator-facing health output and bounded recovery
- queued execution works without an interactive terminal
- the daemon can be restarted without losing durable scheduler state
- the full test suite covers the new states and upgrade paths
