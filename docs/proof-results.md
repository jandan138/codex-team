# Proof Results

This document records the latest successful runtime proof runs.

## Status

Latest proof session completed on 2026-03-26.

## Real review-team proof

- date: 2026-03-26
- run id: `run_20260326T123113Z_repo_review_636cae72`
- final status: `completed`
- validation status: `not_required`
- note: real `codex` backend team-mode review run completed under worktree isolation

## Real feature-team validation proof

- date: 2026-03-26
- run id: `run_20260326T123736Z_repo_feature_3c915e2c`
- final status: `completed`
- validation status: `passed`
- note: real `codex` backend feature run completed with runtime validation gate enabled

## Real write-and-merge proof

- date: 2026-03-26
- run id: `run_20260326T134321Z_repo_feature_1898b5f6`
- final status: `completed`
- validation status: `passed`
- merge safe to apply: `yes`
- merge applied patches: `1`
- note: line `- runtime proof: write-merge` was present after `apply-safe`

## Real validation-fail proof

- date: 2026-03-26
- run id: `run_20260326T134439Z_repo_feature_924b6d9f`
- final status: `failed`
- validation status: `failed`
- note: validation failed on `python3 -m unittest discover -s tests -v` and the run did not complete

## Real recovery proof

- date: 2026-03-26
- failed run id: `run_20260326T134525Z_repo_feature_17fc9992`
- recovered run id: `run_20260326T134632Z_repo_feature_b3d866d2`
- recovered final status: `completed`
- recovered validation status: `passed`
- note: recovery was proven through `resume` after fixing the validation fixture

Update this file after each new proof session with:

- date
- proof type
- run id
- final status
- validation status
- notes
