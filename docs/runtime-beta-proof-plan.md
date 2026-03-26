# Runtime Beta Proof Plan

This document defines the next proof-oriented roadmap after the runtime reached
internal-alpha readiness.

The repository already has strong evidence for:

1. spec-driven planning
2. repository-aware work packaging
3. structured handoff and worker context
4. runtime validation gating
5. internal-alpha proof scenarios for real review, write, merge, failure, and
   recovery

That is enough for controlled dogfooding.

The next gap is broader trust: the repository still needs stronger proof for
merge conflicts, daemon behavior, cross-repository stability, and repeated
runtime use over time.

## Target outcome

After this roadmap is complete, the repository should be able to claim all of
the following for beta readiness:

1. real merge conflicts are detected, reported, and blocked safely
2. daemon and queue behavior is reliable for real background runs
3. planner and validation behavior remain stable across different repository
   shapes
4. repeated runtime use does not degrade the operator experience
5. the repository has an explicit beta release gate backed by concrete proof

## Current baseline

The repository already proves:

- real review-team proof passes
- real feature-team validation proof passes
- real write-and-merge proof passes
- real validation-fail proof passes
- real recovery proof passes
- internal-alpha proof results are documented

The remaining gaps are:

- no published real merge-conflict proof
- no published daemon and queue proof on real background work
- no published cross-repository proof set
- no soak-style proof showing repeated runtime stability
- no beta-specific release gate

## Scope

This roadmap covers five capability areas:

1. real merge-conflict proof
2. daemon and queue proof
3. cross-repository proof
4. soak and dogfood proof
5. beta release gate

## Non-goals

These items remain out of scope for this roadmap:

- distributed scheduling across multiple machines
- semantic merge resolution
- hosted service concerns
- unrestricted autonomous worker self-spawn
- UI-heavy productization work

## Proof principles

This roadmap keeps the same proof philosophy as the internal-alpha phase:

- real backend evidence matters more than synthetic success alone
- proof runs must be reproducible
- proof runs must emit inspectable artifacts
- operators must be able to understand failures without reading source code
- release claims must map to concrete run ids and dates

## Recommended order

The order below is deliberate and should not be inverted.

1. Real merge-conflict proof
2. Daemon and queue proof
3. Cross-repository proof
4. Soak and dogfood proof
5. Beta release gate

The reasoning is simple:

- merge conflict handling is the most important remaining write-path proof
- daemon behavior is the next highest operational risk
- cross-repository proof should build on proven merge and runtime behavior
- soak proof is only meaningful after core behavior is stable
- beta gating should summarize already-proven scenarios, not speculative ones

## Phase B1: Real Merge-Conflict Proof

### Target outcome

The repository must prove that a real write run producing overlapping edits is
handled safely:

1. the runtime completes isolated work
2. merge planning identifies the conflict
3. report generation is readable
4. safe apply refuses to merge conflicting output

### Scope

Phase B1 introduces:

- a deterministic conflict fixture
- a conflict-proof execution path in the proof harness
- operator-facing merge-report expectations

### Required proof flow

For the chosen conflict fixture:

1. run a real team-mode task with worktree isolation
2. produce two conflicting write artifacts
3. inspect `merge --strategy plan`
4. inspect `merge --strategy report`
5. verify `apply-safe` refuses the merge

### Required operator-visible facts

The operator must be able to verify:

- which workers own the conflicting output
- which file or hunk overlaps exist
- why `apply-safe` is blocked
- where unresolved artifacts remain

### Code touch points

- `src/codex_team/merge_ops.py`
- `scripts/run_runtime_proofs.py`
- proof fixtures and runbooks

### Acceptance criteria

- at least one real conflict proof run succeeds as a proof case
- the run does not produce a false successful merge
- `merge_report.json` and `merge_report.md` are sufficient for operator triage

## Phase B2: Daemon And Queue Proof

### Target outcome

The repository must prove that daemon and queue features are stable on real
background work, not only in narrow tests.

### Scope

Phase B2 introduces:

- reproducible daemon and queue proof scenarios
- proof notes for concurrency, cancellation, and recovery
- operator runbook guidance for background scheduling

### Required proof scenarios

At minimum, prove:

1. a single queued job completes under daemon control
2. two jobs for the same repository respect queue ordering or repo-level
   exclusivity
3. a queued or running job can be cancelled cleanly
4. daemon restart or abandoned-run behavior remains diagnosable

### Required operator-visible facts

The operator must be able to verify:

- daemon state transitions
- queue contents and job ordering
- cancellation or abandonment outcomes
- background run linkage to persisted run artifacts

### Code touch points

- `src/codex_team/daemon.py`
- `src/codex_team/queue_ops.py`
- proof harness and runbooks

### Acceptance criteria

- real background proof runs exist for each required scenario
- queue and daemon state are inspectable through existing commands
- restart and abandonment behavior is explainable without reading implementation

## Phase B3: Cross-Repository Proof

### Target outcome

The repository must prove that the runtime behaves reasonably across different
repository structures, not only on local fixtures or this repository.

### Scope

Phase B3 introduces:

- a small cross-repository proof matrix
- recorded proof outcomes for multiple repository shapes
- heuristic refinements when planner behavior is noisy or misleading

### Suggested repository classes

At minimum, prove behavior on:

1. a small Python repository
2. a documentation-heavy repository
3. a non-Python or mixed-layout repository

### Required operator-visible facts

The operator must be able to answer:

- whether repo scan selected sensible areas
- whether validation bundles were reasonable
- whether work packages avoided obvious noise
- whether the runtime stayed interpretable on unfamiliar layouts

### Code touch points

- `src/codex_team/spec_ops.py`
- `src/codex_team/planner.py`
- `src/codex_team/validation.py`
- runbooks and proof results

### Acceptance criteria

- at least two or three repository classes are covered
- no major planner regressions appear under alternative layouts
- proof results identify any remaining heuristics that need tightening

## Phase B4: Soak And Dogfood Proof

### Target outcome

The repository must prove that repeated runtime use does not degrade into a
fragile operator experience.

### Scope

Phase B4 introduces:

- repeated-run proof sessions
- failure classification over multiple runs
- documentation of artifact hygiene under sustained use

### Required proof flow

Run a bounded repeated session that mixes:

- read-only runs
- write-and-validate runs
- validation-fail runs
- recovery runs

Track:

- completion rate
- failure categories
- orphaned worktrees or leaked artifacts
- operator interventions required

### Code touch points

- `src/codex_team/cleanup.py`
- `src/codex_team/retention.py`
- `src/codex_team/daemon.py`
- proof harness and runbooks

### Acceptance criteria

- repeated runs do not create obvious state corruption
- artifact cleanup remains understandable
- common failures are classifiable and recoverable

## Phase B5: Beta Release Gate

### Target outcome

The repository should have an explicit beta release gate backed by the full
proof matrix, not only the internal-alpha checklist.

### Scope

Phase B5 introduces:

- a beta gate checklist
- a stable mapping from proof claims to run ids
- an operator-readable release decision surface

### Suggested documents

- `docs/runbooks/beta-gate.md`
- `docs/proof-results.md`
- optionally a summarized beta proof matrix if the runbook grows too large

### Required beta checks

At minimum, the gate should require:

- full test suite green
- repo-scan hygiene green
- internal-alpha proof set green
- real merge-conflict proof green
- real daemon and queue proof green
- real cross-repository proof green
- real soak proof green

### Acceptance criteria

- another operator can inspect the gate and see what remains open
- beta readiness is tied to concrete proof records
- the release decision is reproducible and auditable

## Test strategy

This roadmap continues to require three layers of verification.

### Unit tests

- merge conflict classification and reporting
- queue or daemon reconciliation edge cases
- planner and scan heuristics on alternative repo shapes

### Integration tests

- conflict-report generation
- daemon cancellation and restart behavior
- repeated-run cleanup and retention behavior

### Real backend checks

- merge-conflict proof
- daemon and queue proof
- cross-repository proof
- soak and dogfood proof

## Definition of done

This beta-proof roadmap is done only when all of the following are true:

- real merge-conflict proof is complete
- real daemon and queue proof is complete
- real cross-repository proof is complete
- real soak proof is complete
- the beta release gate is documented
- proof records are current and reproducible

## Immediate next step

The first implementation step should be Phase B1.

That is the most important remaining write-path proof, and it will likely reveal
whether merge reporting and operator-facing conflict handling need refinement
before broader beta claims are justified.
