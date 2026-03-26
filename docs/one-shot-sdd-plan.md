# One-Shot SDD Plan

This document defines the next roadmap after the runtime-platform work is landed.
Its purpose is to turn `codex-team` from a fixed supervisor into a spec-driven
team system that can finish eligible tasks in one run, including validation.

The scope is intentionally centered on three missing capabilities:

1. dynamic planning instead of workflow-only templates
2. repository-aware ownership and work partitioning
3. structured handoff and context continuity between stages and workers

To make those capabilities operationally useful, this plan also includes the
minimum validation loop required for one-shot completion.

## Target outcome

For an eligible coding task, `codex-team run --backend codex ...` should:

1. classify whether the task is safe for one-shot execution
2. produce an execution spec before any worker starts
3. split the repo impact into bounded work packages with explicit ownership
4. execute workers with structured handoff packets instead of free-form context
5. run planned validation commands automatically
6. finish as `completed` only when implementation and validation gates pass

The operator should not need a manual `replan` just to get basic code changes
and tests through for a normal bounded task.

## Non-goals

These items remain out of scope for this roadmap:

- arbitrary worker self-spawn without planner approval
- semantic auto-merge of overlapping code edits
- distributed scheduling across multiple machines
- guaranteeing one-shot completion for open-ended research or large refactors

## Definitions

### One-shot eligible task

A task is one-shot eligible when all of the following are true:

- the task has a bounded repository scope
- the likely write surface can be partitioned before execution
- validation can be expressed as explicit commands or stable checks
- the task does not require unresolved product or architecture decisions

### Execution spec

A persisted artifact created by the lead-planner before execution starts.

The execution spec records:

- task intent and success criteria
- assumptions and explicit unknowns
- repository areas to inspect
- candidate writable files or directories
- planned workers and stage graph
- validation bundle
- one-shot eligibility decision
- allowed replan triggers

### Work package

A planner-approved unit of work assigned to one worker.

Each work package must include:

- `package_id`
- `owner_role`
- `objective`
- `read_set`
- `write_set`
- `depends_on`
- `deliverables`
- `validation_targets`

### Handoff packet

A structured artifact passed from one stage to later stages.

Each handoff packet must contain:

- summary of what changed
- evidence used
- unresolved risks
- changed files
- commands run
- outputs relevant to downstream workers

## Required operator experience

The default successful flow for a bounded coding task should be:

1. classifier marks the task as `team` and `one_shot_candidate=true`
2. lead-planner builds an execution spec
3. planner renders a preview that includes:
   - one-shot eligibility
   - work packages
   - ownership summary
   - validation plan
4. implementation workers execute only their assigned packages
5. runtime generates handoff packets automatically
6. validation runs as an enforced gate
7. closeout workers consume the validated handoff data
8. run finishes as `completed`

If a task is not one-shot eligible, the preview must say why and fall back to
the current conservative behavior.

## One-shot SDD workflow

The intended spec-driven development flow is:

1. intake
   - classify the task
   - inspect repo shape
   - decide one-shot eligibility
2. spec
   - write `execution_spec.json`
   - record success criteria, assumptions, and validation bundle
3. package
   - derive `work_packages.json`
   - assign `read_set`, `write_set`, and dependencies
4. execute
   - run workers only against approved packages
   - persist worker outputs and merge artifacts
5. handoff
   - synthesize stage output into `handoff/<stage>.json`
   - inject bounded context into downstream workers
6. validate
   - execute required validation commands
   - persist `validation_results.json`
7. closeout
   - run review, test, and doc workers on top of validated facts
   - complete only if required gates pass

The core SDD rule is simple: every execution stage must consume a persisted spec
or handoff artifact from the previous stage, not only free-form natural-language
messages.

## Delivery phases

## Phase 13: Dynamic Planner And Execution Spec

### Target outcome

Replace keyword-driven plan templates with a planner that builds a bounded
execution spec from repository signals and task intent.

### Scope

Phase 13 introduces:

- classifier v2 with one-shot eligibility assessment
- execution-spec artifact generation
- planner-owned stage graph expansion from repo evidence
- structured replan triggers

### New artifacts

- `execution_spec.json`
- `planner_notes.md`
- `repo_scan.json`

### Required planner behavior

The lead-planner must:

1. inspect repository shape before fixing the graph
2. identify likely touched files or directories
3. decide whether the task is one-shot eligible
4. choose stage shape based on task evidence, not only workflow label
5. persist the decision rationale

### Code touch points

- `src/codex_team/classifier.py`
- `src/codex_team/planner.py`
- `src/codex_team/contracts.py`
- `src/codex_team/run_ops.py`
- new `src/codex_team/spec_ops.py`

### Acceptance criteria

- two tasks with the same workflow label but different repo shapes may produce
  different stage graphs
- the plan preview includes one-shot eligibility and rationale
- execution starts only after `execution_spec.json` is written

## Phase 14: Ownership Planner And Work Packages

### Target outcome

Convert vague write scopes into planner-approved work packages with explicit file
or directory ownership.

### Scope

Phase 14 introduces:

- repository-aware ownership planning
- write-set and read-set inference
- package dependency graph
- pre-execution collision checks for parallel workers

### New artifacts

- `work_packages.json`
- `ownership_map.json`
- `dependency_graph.json`

### Required behavior

The planner must:

1. assign each writable file to at most one active package in a stage
2. downgrade parallel work to serial when safe ownership cannot be proven
3. record why a package is blocked, serial-only, or parallel-safe
4. expose ownership in the preview and persisted artifacts

### Code touch points

- `src/codex_team/planner.py`
- `src/codex_team/contracts.py`
- `src/codex_team/runtime.py`
- `src/codex_team/merge_ops.py`
- new `src/codex_team/ownership.py`

### Acceptance criteria

- parallel workers never start with overlapping `write_set` entries
- `status` and `logs` expose package ownership and dependency state
- merge recovery can reference package ownership instead of only worker role

## Phase 15: Structured Handoff And Context Memory

### Target outcome

Make downstream workers operate on planner-approved context packets instead of
reconstructing state from raw repo reads every time.

### Scope

Phase 15 introduces:

- stage-level handoff packets
- per-worker context bundles
- evidence and findings normalization
- downstream prompt assembly from structured artifacts

### New artifacts

- `handoff/<stage>.json`
- `handoff/<stage>.md`
- `workers/<stage>__<role>/context.json`

### Required behavior

The runtime must:

1. capture a structured packet when a stage completes
2. feed the packet into downstream worker prompts
3. preserve evidence provenance in worker outputs
4. keep prompts bounded by summarizing rather than replaying full logs

### Code touch points

- `src/codex_team/runtime.py`
- `src/codex_team/worker.py`
- `src/codex_team/state_store.py`
- new `src/codex_team/handoff.py`

### Acceptance criteria

- implementation workers can consume design decisions without rereading the full
  lead output manually
- closeout workers receive changed files, commands run, and residual risks as
  structured inputs
- resumed runs can reuse prior handoff packets safely

## Phase 16: One-Shot Validation Gate

### Target outcome

Turn validation from a prompt suggestion into an enforced runtime gate so a run
can genuinely finish code plus tests in one pass.

### Scope

Phase 16 introduces:

- validation-plan artifacts
- runtime-executed validation commands
- pass/fail gating before `completed`
- validation summaries for closeout workers

### New artifacts

- `validation_plan.json`
- `validation_results.json`
- `validation.log`

### Required behavior

The planner must assign validation targets to each work package and to the run
as a whole.

The runtime must:

1. execute validation commands after implementation packages finish
2. fail or replan the run when required validation fails
3. surface structured validation results to reviewer and doc workers
4. mark a run `completed` only when required validation passes

### Code touch points

- `src/codex_team/planner.py`
- `src/codex_team/runtime.py`
- `src/codex_team/worker.py`
- new `src/codex_team/validation.py`

### Acceptance criteria

- a coding run cannot finish as `completed` without validation results
- closeout workers see the exact commands and outcomes, not only self-reports
- failed validation produces a machine-readable reason for resume or replan

## Process spec changes required

The following process rules should replace the current minimal baseline once the
roadmap is complete:

1. team-mode planning must persist an execution spec before worker start
2. one-shot eligibility must be explicit in the preview
3. parallel execution requires package-level ownership proof, not only role
   intent
4. downstream workers must receive structured handoff packets
5. validation must be runtime-enforced for one-shot eligible coding tasks
6. `completed` means implementation plus required validation passed

## Test strategy

Each phase should land with unit, integration, and at least one real-backend
check.

### Unit tests

- classifier v2 eligibility decisions
- package graph generation
- ownership collision detection
- handoff-packet serialization and prompt assembly
- validation-plan execution and failure mapping

### Integration tests

- same workflow label producing different execution specs on different repos
- bounded feature task producing multiple non-overlapping packages
- downstream worker prompts containing prior-stage structured context
- validation failure blocking completion
- resume preserving execution spec and prior handoff packets

### Real backend checks

- one small feature task that edits code and passes a real test command
- one task that is rejected from one-shot mode with a clear reason
- one multi-package task that runs in parallel worktrees and validates cleanly

## Definition of done

This roadmap is done only when all of the following are true:

- eligible bounded tasks can finish code plus tests in one run
- non-eligible tasks fail closed into conservative planning
- ownership is visible and auditable in persisted artifacts
- handoff packets are first-class runtime inputs
- validation results are machine-readable and operator-visible
- the new flow has real `codex` backend coverage, not only scripted tests
