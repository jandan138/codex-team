# bugfix workflow

## Intended use

Use for regressions, runtime failures, or correctness defects.

## Default stages

1. `diagnose`
   - role: `implementation-engineer`
   - execution: `serial`
2. `fix`
   - role: `implementation-engineer`
   - execution: `serial`
3. `closeout`
   - roles: `code-reviewer`, `test-engineer`, `doc-writer`
   - execution: `parallel`
   - barrier: `all`

## Closeout

- summarize root cause
- summarize fix
- summarize regression coverage
- summarize risks

