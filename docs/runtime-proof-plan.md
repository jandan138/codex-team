# Runtime Proof Plan

This document defines the proof-oriented roadmap after the spec-driven planning
and validation-gate work landed.

The system is now functionally capable of:

1. spec-driven planning
2. repository-aware work packages
3. structured stage handoff and worker context
4. runtime-enforced validation gates

That is no longer the primary gap.

The new gap is proof quality: the repository still needs stronger evidence that
the runtime is reliable in the scenarios that matter operationally.

## Target outcome

After this plan is completed, the repository should be able to claim all of the
following for internal alpha use:

1. real worktree-isolated write runs can be merged back safely
2. real validation failures stop the run before false completion
3. real failed runs can be recovered through resume or replan
4. repository scan heuristics are clean enough for bounded planning
5. operators have a stable proof checklist and can reproduce the evidence

## Current baseline

The repository already has evidence for these behaviors:

- real `codex` backend review-team run completes under worktree isolation
- real `codex` backend feature-team run completes with `validation_status=passed`
- structured handoff and worker context are persisted
- unit and integration coverage is green

The remaining gaps are:

- no published proof that a real write run completes the merge loop end to end
- no published proof that a real validation failure halts closeout correctly
- no published proof that a real failed run recovers through resume or replan
- repo scanning still needs stricter noise filtering
- the repository lacks an explicit internal-alpha proof gate

## Scope

This proof plan covers five capability areas:

1. repo-scan hygiene
2. real write and merge proof
3. real validation-failure proof
4. real recovery proof
5. proof packaging and release gate

## Non-goals

These items remain out of scope for this roadmap:

- distributed scheduling across multiple machines
- semantic auto-merge of conflicting code edits
- autonomous worker self-spawn beyond planner authority
- broad productization, packaging, or hosted service concerns

## Proof requirements

The system must produce proof artifacts, not only green console output.

For every proof run, the repository should retain enough information to answer:

- what task was attempted
- which stage graph was used
- which work packages were assigned
- whether validation ran
- whether merge artifacts were created
- whether the run completed, failed, or recovered
- how an operator can replay or inspect the result

## Recommended order

The order below is deliberate and should not be inverted.

1. Repo-scan hygiene
2. Real write and merge proof
3. Real validation-failure proof
4. Real recovery proof
5. Proof packaging and release gate

The reasoning is straightforward:

- planning noise should be reduced before producing new proof artifacts
- merge proof is the most important write-path confidence check
- validation failure proof establishes that the gate really protects completion
- recovery proof should build on a real failed run, not a synthetic one
- release gating should summarize already-proven scenarios, not speculative ones

## Proof fixtures

This roadmap assumes the repository will maintain a small set of deterministic
proof fixtures.

Recommended fixture classes:

- `read-only-review`: tiny repo for review-only team-mode proof
- `write-merge`: tiny repo where one worker makes a deterministic text edit
- `validation-fail`: tiny repo where validation is guaranteed to fail
- `recovery`: fixture reused from the failed-validation proof to verify resume
  or replan

Fixture design rules:

- fixture repos must be small
- fixture tasks must be bounded and deterministic
- fixture validation commands must be explicit
- fixture expected outputs must be documented

## Phase P1: Repo-Scan Hygiene

### Target outcome

Planner-visible repository areas should exclude obvious noise so the system does
not waste work-package capacity on irrelevant paths.

### Scope

Phase P1 introduces:

- centralized ignore rules for scan noise
- filtered repository-area inference
- cleaner work-package read and write sets

### Noise to exclude

At minimum, the scan layer should ignore:

- `__pycache__/`
- `*.pyc`
- `.pytest_cache/`
- `.mypy_cache/`
- `.ruff_cache/`
- `node_modules/`
- `dist/`
- `build/`
- generated lock or cache artifacts not relevant to ownership

### Code touch points

- `src/codex_team/spec_ops.py`
- optionally a new helper for repository-path filtering

### Tests

Add tests proving that:

- repo areas do not include cache paths
- work packages do not list cache files in read or write sets
- existing planner behavior stays stable on clean repos

### Acceptance criteria

- planner previews no longer surface obvious cache artifacts
- work-package sets are cleaner on repositories with generated files
- the full test suite remains green

## Phase P2: Real Write And Merge Proof

### Target outcome

The repository must prove that a real `codex` backend write run can complete the
full path:

1. plan
2. isolated implementation
3. validation
4. merge plan
5. safe merge application

### Scope

Phase P2 introduces:

- a reproducible real-backend write fixture
- a documented merge-proof runbook
- proof artifacts for merge planning and apply-safe

### Required proof flow

For the chosen write fixture:

1. run `codex-team run --backend codex --isolation worktree ...`
2. confirm the implementation stage creates merge artifacts
3. inspect `merge --strategy plan`
4. execute `merge --strategy apply-safe`
5. confirm the source repository reflects the expected final state

### Required artifacts

The proof run should retain:

- `execution_spec.json`
- `work_packages.json`
- `validation_results.json`
- worker `patch.diff`
- worker `merge.json`
- `merge_report.json` or merge-plan output
- merge-apply result output

### Operator checks

The proof is only valid if an operator can verify:

- the implementation ran in a worktree
- validation passed before closeout
- merge artifacts identify the changed files
- `apply-safe` completed without manual intervention

### Acceptance criteria

- one real write run completes end to end
- `merge --strategy plan` is readable and correct
- `merge --strategy apply-safe` succeeds
- the source repo contains the expected change after merge

## Phase P3: Real Validation-Failure Proof

### Target outcome

The repository must prove that the validation gate prevents a false `completed`
 status on a real `codex` backend run.

### Scope

Phase P3 introduces:

- a deterministic failing-validation fixture
- a documented failure-proof runbook
- proof artifacts showing the halted run state

### Required proof flow

For the failing fixture:

1. run a real `codex` backend team-mode task
2. allow implementation to complete
3. force validation to fail
4. confirm the run ends `failed`
5. confirm closeout does not complete as if validation had passed

### Required operator-visible facts

The operator must be able to see:

- `validation_required=yes`
- `validation_status=failed`
- the validation command that failed
- the validation output
- that the run did not incorrectly finish as `completed`

### Acceptance criteria

- one real validation-failure run is retained with full artifacts
- `status` and `logs` are sufficient to diagnose the failure
- no manual interpretation of hidden state is required

## Phase P4: Real Recovery Proof

### Target outcome

The repository must prove that a real failed run can be recovered through a
supported operator path.

### Scope

Phase P4 introduces:

- a documented recovery-proof runbook
- proof that lineage and artifacts remain coherent across recovery

### Required proof flow

Start from the real failed-validation run from Phase P3.

Then prove at least one of:

- `resume` leads to a successful completion when the underlying issue is fixed
- `replan` creates a new plan version and the new run completes successfully

### Required operator-visible facts

The operator must be able to verify:

- parent linkage is preserved
- stage or plan restart boundaries are correct
- validation runs again in the recovery path
- the recovered run ends `completed`

### Acceptance criteria

- one real failed run is successfully recovered
- recovery artifacts are easy to inspect
- lineage is visible through status and persisted records

## Phase P5: Proof Packaging And Release Gate

### Target outcome

The repository should have an explicit internal-alpha proof gate rather than an
informal memory of what has been tested.

### Scope

Phase P5 introduces:

- proof runbooks
- an internal-alpha checklist
- a stable place to record the latest successful proof runs

### Suggested documents

- `docs/runtime-proof-plan.md`
- `docs/runbooks/internal-alpha.md`
- optionally a lightweight proof-results document if the team wants to record
  the latest successful run ids and dates

### Internal-alpha checklist

At minimum, the alpha gate should require:

- full unit and integration suite green
- real review-team smoke passed
- real feature-team validation smoke passed
- real write-and-merge smoke passed
- real validation-failure smoke passed
- real recovery smoke passed

### Acceptance criteria

- the checklist exists in-repo
- another operator can reproduce the proof flows
- proof claims are tied to concrete artifacts and run ids

## Test strategy

The proof roadmap needs three layers of verification.

### Unit tests

- scan ignore rules
- validation-result persistence and summary rendering
- recovery lineage preservation

### Integration tests

- merge artifacts produced for write fixtures
- validation failure halts completion
- resume or replan reuses prior context safely

### Real backend checks

- read-only review proof
- write-and-merge proof
- failing-validation proof
- recovery proof

## Definition of done

This proof roadmap is done only when all of the following are true:

- repo-scan noise is materially reduced
- at least one real write run proves the merge path
- at least one real run proves validation failure handling
- at least one real run proves recovery after failure
- proof artifacts are documented and reproducible
- the repository has an explicit internal-alpha release gate

## Immediate next step

The first implementation step should be Phase P1.

That keeps the planning output clean before more real-backend proof artifacts
are generated, and it reduces noise in later operator-facing demonstrations.
