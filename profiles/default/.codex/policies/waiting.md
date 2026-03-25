# waiting

## Default policy

Use patient wait.

## Rules

1. Do not terminate a worker only because it is slow.
2. Wait at stage barriers until required workers finish.
3. Interrupt only for failure, stall, dependency invalidation, or operator override.
4. A worker is stalled only after clear evidence of no forward progress.

