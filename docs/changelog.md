# Changelog

This document summarizes the three major milestone commits that turned
`codex-team` from a runtime prototype into a proof-backed system suitable for
internal alpha and beta-style confidence checks.

## 2026-03-26: `3e64766`

Commit:

- `3e64766` `feat: add spec-driven planning and validation gate`

### PR summary

This change introduced the spec-driven execution model that now defines the core
runtime:

- dynamic planner output grounded in repository scan data
- explicit execution specs and work packages
- structured handoff packets and worker context files
- runtime-enforced validation gates
- richer status and logs for context, handoff, and validation artifacts

### Why it mattered

Before this commit, the repository had a usable supervisor but not a strong
spec-driven execution model.

After this commit, bounded coding tasks could:

- carry explicit ownership
- persist stage-to-stage context
- run validation before completion

This is the commit that made one-shot code-plus-test execution real.

### User-facing impact

Operators gained:

- better planning previews
- `context` and `handoff` logs
- machine-readable validation artifacts
- safer stage-level completion semantics

## 2026-03-26: `fd03a0b`

Commit:

- `fd03a0b` `feat: add runtime proof harness and alpha gate`

### PR summary

This change moved the repository from "features exist" to "core paths are
proved":

- repo-scan hygiene rules
- proof runner for write-merge, validation-fail, and recovery
- internal-alpha gate documentation
- proof result recording

### Why it mattered

This commit established reproducible proof scenarios and turned internal-alpha
readiness into a documented claim instead of a verbal assessment.

### User-facing impact

Operators and contributors gained:

- repeatable proof commands
- a proof runbook
- a documented alpha checklist
- persisted proof results in-repo

## 2026-03-26: `034f509`

Commit:

- `034f509` `feat: add beta runtime proofs and beginner guide`

### PR summary

This change extended proof coverage and made the project easier to adopt:

- beginner-friendly onboarding guide
- beta proof roadmap
- beta gate checklist
- real merge-conflict proof support
- real daemon and queue proof support
- cross-repository and soak proof support
- zombie-process detection fix for daemon reconciliation

### Why it mattered

This commit closed the next major confidence gap after internal alpha:

- conflict handling is now proof-backed
- daemon behavior has real proof coverage
- cross-repo and soak scenarios are documented and runnable

### User-facing impact

Teams gained:

- a clearer external-facing README
- a practical onboarding document
- beta-level proof artifacts and release criteria
- stronger confidence in daemon and queue behavior

## Current state

As of these three milestone commits:

- the runtime is proof-backed for internal alpha
- the beta proof checklist is also satisfied in the repository documentation
- the recommended starting documents are:
  - `docs/getting-started.md`
  - `docs/proof-results.md`
  - `docs/runbooks/runtime-proof.md`
  - `docs/runbooks/beta-gate.md`
