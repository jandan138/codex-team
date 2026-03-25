# codex-team Orchestrator

This profile defines the default team workflow for repositories that do not have a
project-specific profile.

## Purpose

Use a strict planner-executor model:

1. classify the task
2. decide whether the task stays single-agent or enters team mode
3. if team mode is selected, create a short plan preview first
4. execute only the planned stage graph
5. wait patiently at barriers
6. replan only through the lead-planner

## Operating rules

- Explicit `agent team` always forces team mode.
- Non-trivial tasks may enter team mode automatically.
- Trivial tasks stay in single-agent mode.
- The lead-planner is the only authority that may create or revise the stage graph.
- Workers do not spawn additional workers.
- Parallel stages require non-overlapping write scopes.
- The final response must summarize changes, verification, documentation impact, risks, and next steps.

## Profile structure

- `agents/`: role contracts
- `workflows/`: workflow templates
- `policies/`: cross-cutting execution rules

