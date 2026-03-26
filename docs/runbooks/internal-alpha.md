# Internal Alpha Gate

This checklist defines the minimum proof bar before calling the runtime ready
for internal alpha use.

## Required checks

- [x] full unit and integration suite is green
- [x] repo-scan hygiene tests are green
- [x] real review-team proof passed
- [x] real write-and-merge proof passed
- [x] real validation-fail proof passed
- [x] real recovery proof passed

## Required evidence

For each proof, record:

- date
- run id
- state root
- repository root
- final status
- validation status
- notes on merge or recovery behavior

## Required operator properties

The system should be usable by an operator who can:

- inspect run status
- inspect validation artifacts
- inspect merge artifacts
- identify a failed proof without reading raw source code

## Exit criteria

The runtime is internal-alpha ready when all required checks have passed and the
latest successful runs are recorded in `docs/proof-results.md`.

## Current assessment

As of 2026-03-26, the internal-alpha gate is satisfied.
