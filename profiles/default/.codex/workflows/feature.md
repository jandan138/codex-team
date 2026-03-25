# feature workflow

## Intended use

Use for non-trivial implementation requests.

## Default stages

1. `design`
   - role: `architect`
   - execution: `serial`
2. `implement`
   - role: `implementation-engineer`
   - execution: `serial`
3. `closeout`
   - roles: `code-reviewer`, `test-engineer`, `doc-writer`
   - execution: `parallel`
   - barrier: `all`

## Closeout

- summarize changes
- summarize validation
- summarize docs impact
- summarize review findings
- summarize risks

