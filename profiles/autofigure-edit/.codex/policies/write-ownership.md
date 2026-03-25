# AutoFigure-Edit write ownership

## Rules

1. `autofigure2.py` may have only one implementation owner in a stage.
2. `server.py` and `web/` may be split across parallel workers only if their write scopes do not overlap.
3. `web/vendor/svg-edit/` is read-only.
4. If both backend and frontend change, prefer separate owners and a barrier before closeout.
