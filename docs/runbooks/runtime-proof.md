# Runtime Proof Runbook

This runbook describes how to execute the proof flows defined in
`docs/runtime-proof-plan.md`.

## Entry point

Use the proof runner:

```bash
python3 scripts/run_runtime_proofs.py write-merge
python3 scripts/run_runtime_proofs.py validation-fail
python3 scripts/run_runtime_proofs.py recovery
python3 scripts/run_runtime_proofs.py merge-conflict
python3 scripts/run_runtime_proofs.py daemon-queue
python3 scripts/run_runtime_proofs.py cross-repo
python3 scripts/run_runtime_proofs.py soak
python3 scripts/run_runtime_proofs.py all
```

The default output root is:

```bash
.proof-runs/
```

Each proof creates:

- a temporary fixture repository
- a state directory
- one or more `codex-team` runs
- machine-readable JSON printed to stdout

## Write-and-merge proof

Goal:

- prove a real `codex` backend write run can be merged back through
  `merge --strategy plan` and `merge --strategy apply-safe`

Success criteria:

- run status is `completed`
- validation status is `passed`
- merge plan succeeds
- apply-safe succeeds
- the expected line exists in the source repository after merge

## Validation-fail proof

Goal:

- prove the validation gate halts false completion on a real run

Success criteria:

- run status is `failed`
- validation status is `failed`
- `validation_results.json` exists
- the run does not end as `completed`

## Recovery proof

Goal:

- prove a real failed run can recover through `resume`

Success criteria:

- the initial run fails validation
- the fixture is corrected
- `resume` produces a new completed run
- the recovered run records parent linkage

## Merge-conflict proof

Goal:

- prove overlapping real write artifacts are reported and blocked safely

Success criteria:

- merge plan is not safe to apply
- merge report is written
- `apply-safe` refuses the merge

## Daemon and queue proof

Goal:

- prove daemon-backed detached submission, queue ordering, cancellation, and
  restart behavior remain inspectable

Success criteria:

- one detached queued run completes
- a second queued run can be cancelled
- daemon restart does not lose the active job state

## Cross-repository proof

Goal:

- prove planner and runtime behavior remain stable across multiple repository
  shapes

Success criteria:

- at least three repository fixture classes run successfully
- proof results record repo areas and validation behavior for each fixture

## Soak proof

Goal:

- prove repeated proof runs do not degrade runtime stability

Success criteria:

- the proof sequence completes
- statuses are recorded for each component proof
- artifact counts remain inspectable

## Operator notes

- run the proofs from a clean working tree
- prefer a fresh `.proof-runs/` directory for each proof session
- retain proof JSON output and run ids in `docs/proof-results.md`
