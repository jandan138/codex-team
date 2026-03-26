# Beta Gate

This checklist defines the minimum proof bar before calling the runtime ready
for beta-level confidence.

## Required checks

- [x] full unit and integration suite is green
- [x] repo-scan hygiene checks are green
- [x] internal-alpha proof set is current
- [x] real merge-conflict proof passed
- [x] real daemon and queue proof passed
- [x] real cross-repository proof passed
- [x] real soak proof passed

## Required evidence

For each beta proof, record:

- date
- proof type
- run id or job id
- repository root
- state root
- final status
- validation status when applicable
- merge or queue notes when applicable

## Operator expectations

A beta-ready runtime should let an operator:

- understand why a merge conflict was blocked
- understand daemon and queue state without reading implementation details
- compare planner behavior across repository classes
- inspect repeated-run artifacts without state corruption

## Exit criteria

The runtime is beta-ready only when all checks are marked complete and the
latest successful proof evidence is recorded in `docs/proof-results.md`.

## Current assessment

As of 2026-03-26, the beta gate is satisfied.
