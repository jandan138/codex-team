# AutoFigure-Edit codex-team profile

This profile customizes the default `codex-team` behavior for the AutoFigure-Edit repository.

## Repository context

- `autofigure2.py`: core pipeline, single large file, high-conflict write target
- `server.py`: FastAPI backend
- `web/`: frontend
- `web/vendor/svg-edit/`: read-only vendor code

## Repository-specific rules

1. `autofigure2.py` should have a single owner in any implementation stage.
2. `web/vendor/svg-edit/` is read-only for all workers.
3. Pipeline behavior changes should route through `feature` or `bugfix` workflows, not ad-hoc single-agent edits unless the task is clearly trivial.
4. Closeout should usually include docs and a lightweight validation note because the repository has no full test suite yet.

## Active policy overrides

- prefer `feature` workflow for multi-step pipeline edits
- prefer `bugfix` workflow for regressions or rendering defects
- bias toward patient wait for investigation tasks because image/model steps can be slow

