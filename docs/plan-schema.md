# Plan Schema

First-pass machine-readable shape for the supervisor plan.

```json
{
  "mode": "team",
  "reason": "explicit `agent team` request",
  "workflow": "feature",
  "repo_slug": "autofigure-edit",
  "stages": [
    {
      "stage_id": "design",
      "execution": "serial",
      "agents": [
        {
          "role": "architect",
          "goal": "Translate the request into an implementation plan.",
          "write_scope": [],
          "no_write_scope": ["*"],
          "deliverables": ["design summary"],
          "validation_commands": []
        }
      ]
    },
    {
      "stage_id": "implement",
      "execution": "serial",
      "agents": [
        {
          "role": "implementation-engineer",
          "goal": "Implement the requested change.",
          "write_scope": ["repo owned scope"],
          "no_write_scope": ["foreign scopes"],
          "deliverables": ["code changes", "notes"],
          "validation_commands": ["project-specific tests"]
        }
      ]
    },
    {
      "stage_id": "closeout",
      "execution": "parallel",
      "barrier": "all",
      "agents": [
        {"role": "code-reviewer"},
        {"role": "test-engineer"},
        {"role": "doc-writer"}
      ]
    }
  ],
  "wait_strategy": "patient barrier wait",
  "replanning_rule": "lead only"
}
```

## Invariants

1. `mode` is `single` or `team`.
2. Team mode must include at least one stage.
3. Each writable file must have exactly one owner in a stage.
4. Parallel stages must define a barrier rule.
5. Replanning mutates the active plan version and records a reason.

