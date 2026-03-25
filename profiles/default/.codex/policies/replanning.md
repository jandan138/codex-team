# replanning

## Authority

Only `lead-planner` may replan.

## Valid triggers

- worker failure
- worker stall
- invalidated dependency or assumption
- plan graph no longer matches reality

## Rules

1. Replanning must record a reason.
2. Replanning creates a new plan version.
3. Workers continue only after the new plan is accepted by the supervisor.

