# write ownership

## Rules

1. Every writable file has one owner per stage.
2. Parallel workers must have non-overlapping write scopes.
3. Shared files require a single designated owner.
4. Read-only workers may inspect any needed file unless a narrower scope is declared.

