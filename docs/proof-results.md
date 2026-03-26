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

## Real merge-conflict proof

- date: 2026-03-26
- run id: `run_20260326T141901Z_repo_feature_01294dac`
- final status: `completed`
- merge safe to apply: `no`
- conflict count: `1`
- note: two real write stages produced overlapping README patches; `apply-safe` refused to merge

## Real daemon and queue proof

- date: 2026-03-26
- daemon pid: `94535`
- restarted daemon pid: `94545`
- first run id: `run_20260326T144955Z_repo_review_c6dce425`
- first job id: `job_b2042819`
- second run id: `run_20260326T144955Z_repo_feature_e9acc0bc`
- second job id: `job_c962a8b7`
- final queue state: `completed=1`, `cancelled=1`
- note: queued cancellation and daemon restart both completed without losing job state

## Cross-repository proof

- date: 2026-03-26
- python fixture run id: `run_20260326T142848Z_repo_feature_3387b657`
- docs fixture run id: `run_20260326T143221Z_repo_review_d8b3309d`
- mixed fixture run id: `run_20260326T143304Z_repo_feature_bc99da65`
- final states: all `completed`
- note: planner and runtime remained interpretable across Python, docs-heavy, and mixed-layout fixtures

## Soak proof

- date: 2026-03-26
- write-merge: `completed`
- read-only-review: `completed`
- validation-fail: `failed`
- recovery: `completed`
- merge-conflict: `completed`
- artifact summary: `run_dir_count=6`, `worktree_dir_count=9`
- note: repeated proof runs stayed classifiable and left inspectable artifacts

Update this file after each new proof session with:

- date
- proof type
- run id
- final status
- validation status
- notes
