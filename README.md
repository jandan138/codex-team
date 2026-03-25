# codex-team

`codex-team` is a supervisor layer built on top of native `codex`.

It exists to provide a stricter, Claude-Code-like team workflow without modifying the
target repository and without replacing the native `codex` command.

## Current scope

This repository currently implements the process specification layer and the phase-2
supervisor runtime:

- a standalone `codex-team` launcher skeleton
- externalized `.codex/` profiles kept in this repository
- a strict planner-first model
- plan preview generation before execution
- stage-graph execution with serial and parallel stages
- barrier waiting with persistent run artifacts
- pluggable worker backends (`dry-run`, `codex`, and test-only scripted backend)
- default policies for mode selection, waiting, replanning, and write ownership
- a project-specific profile for `AutoFigure-Edit`

## Principles

1. Native `codex` remains untouched.
2. `codex-team` is the entry point for team orchestration.
3. Explicit `agent team` always forces team mode.
4. Non-trivial tasks may also enter team mode automatically.
5. The lead plans first, shows a short preview, then execution begins.
6. Parallelism is planned, not improvised.
7. Replanning is explicit and controlled.

## Repository layout

```text
bin/codex-team
src/codex_team/
profiles/default/.codex/
profiles/autofigure-edit/.codex/
docs/
```

## Quick start

Create a virtual environment, install in editable mode, and inspect a task plan:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
codex-team --backend dry-run --repo /home/zhuzihou/dev/AutoFigure-Edit "agent team 为当前仓库制定一个重构方案"
```

To inspect which profile would be used:

```bash
codex-team --profile-info --repo /home/zhuzihou/dev/AutoFigure-Edit
```

To run the phase-2 test suite:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Phase-3 lifecycle commands

Phase 3 adds persisted run lifecycle commands:

```bash
codex-team status <run_id>
codex-team resume <run_id>
codex-team replan <run_id> "new task"
```

These commands operate on run artifacts stored under the configured state directory.

## Documents

- `docs/process-spec.md`: system behavior and execution contract
- `docs/plan-schema.md`: first-pass plan structure
