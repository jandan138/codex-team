# Getting Started

这是一篇面向新手的 `codex-team` 使用文档。

目标不是解释所有内部设计，而是让你第一次上手时知道：

1. 怎么安装
2. 怎么先跑一个安全的 dry-run
3. 怎么跑一个真实 `codex` backend 任务
4. 怎么查看运行状态、日志和验证结果
5. 什么时候应该用 worktree、merge、resume、replan

## 1. 这是什么

`codex-team` 是一个包在原生 `codex` 外面的 supervisor。

它不替换原生 `codex`，而是在上面加一层：

- planner-first 团队流程
- stage graph 执行
- worktree 隔离
- validation gate
- 持久化状态和日志
- resume / replan / merge / daemon / queue

你可以把它理解成：

- 原生 `codex` 负责执行单个 worker
- `codex-team` 负责把多个 worker 按可追踪流程组织起来

## 2. 环境要求

最少需要：

- Python 3.8+
- 本机可执行的 `codex`
- Git

先确认 `codex` 可用：

```bash
which codex
codex --version
```

如果这里失败，先不要继续用 `codex-team` 跑真实任务。

## 3. 安装

在仓库根目录执行：

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
```

如果你只是在当前仓库里开发和验证，也可以直接：

```bash
PYTHONPATH=src python3 -m codex_team.cli --help
```

## 4. 第一次运行：先用 dry-run

第一次不要直接跑真实写任务，先用 `dry-run` 看 planner 和 artifacts 是否正常。

例子：

```bash
PYTHONPATH=src python3 -m codex_team.cli run \
  --backend dry-run \
  --repo /absolute/path/to/repo \
  "agent team 看一下当前仓库的 README 和 tests，只用一句话总结"
```

你会先看到 plan preview，然后看到：

- `Run ID`
- `Status`
- `Run dir`

这是最安全的上手方式，因为不会真的调用 `codex`。

## 5. 第一次真实运行：用小而只读的任务

确认 dry-run 没问题后，再跑一个真实 `codex` backend 的只读任务：

```bash
PYTHONPATH=src python3 -m codex_team.cli run \
  --backend codex \
  --repo /absolute/path/to/repo \
  "agent team 看一下当前仓库是否存在 tests 目录，只用一句话回答"
```

建议第一次只做：

- read-only
- 小任务
- 可快速验证

不要上来就跑大范围改代码任务。

## 6. 常用命令

### 6.1 只看计划，不执行

```bash
PYTHONPATH=src python3 -m codex_team.cli run \
  --plan-only \
  --repo /absolute/path/to/repo \
  "agent team 为当前仓库制定一个小型重构方案"
```

适合在你不确定 planner 会怎么拆任务时先看预览。

### 6.2 查看最近一次运行状态

```bash
PYTHONPATH=src python3 -m codex_team.cli status \
  --latest \
  --repo /absolute/path/to/repo
```

### 6.3 查看指定 run

```bash
PYTHONPATH=src python3 -m codex_team.cli status <run_id>
```

### 6.4 持续观察运行过程

```bash
PYTHONPATH=src python3 -m codex_team.cli watch <run_id>
```

如果你想连 event 也一起看：

```bash
PYTHONPATH=src python3 -m codex_team.cli watch <run_id> --show-events
```

### 6.5 看事件日志

```bash
PYTHONPATH=src python3 -m codex_team.cli logs <run_id> --kind events
```

### 6.6 看某个 worker 的最终消息

```bash
PYTHONPATH=src python3 -m codex_team.cli logs <run_id> \
  --kind message \
  --stage implement \
  --worker implementation-engineer
```

### 6.7 看 heartbeat

```bash
PYTHONPATH=src python3 -m codex_team.cli logs <run_id> \
  --kind heartbeat \
  --stage implement \
  --worker implementation-engineer
```

### 6.8 看 handoff / context / validation

```bash
PYTHONPATH=src python3 -m codex_team.cli logs <run_id> \
  --kind handoff \
  --stage design
```

```bash
PYTHONPATH=src python3 -m codex_team.cli logs <run_id> \
  --kind context \
  --stage implement \
  --worker implementation-engineer
```

```bash
PYTHONPATH=src python3 -m codex_team.cli logs <run_id> --kind validation-results
PYTHONPATH=src python3 -m codex_team.cli logs <run_id> --kind validation-log
```

## 7. 什么时候用 worktree

如果任务可能改文件，优先用：

```bash
--isolation worktree
```

例如：

```bash
PYTHONPATH=src python3 -m codex_team.cli run \
  --backend codex \
  --isolation worktree \
  --repo /absolute/path/to/repo \
  "agent team 为 README 增加一行说明，如果已经存在就不要重复添加"
```

`worktree` 的意义：

- worker 不直接在 source repo 里写
- 更适合真实写任务
- 后续可以走 merge artifacts / `apply-safe`

注意：

- source repo 必须干净，worktree 才更可靠
- 如果 source repo 脏了，系统可能回退到 source 模式

## 8. 写任务完成后怎么 merge

如果 run 在 worktree 中产生了 patch artifacts，可以先看 merge plan：

```bash
PYTHONPATH=src python3 -m codex_team.cli merge <run_id> --strategy plan
```

如果 plan 显示安全，再执行：

```bash
PYTHONPATH=src python3 -m codex_team.cli merge <run_id> --strategy apply-safe
```

如果是不安全冲突，先看 report：

```bash
PYTHONPATH=src python3 -m codex_team.cli merge <run_id> --strategy report
```

## 9. validation gate 是什么

对可写任务，`codex-team` 现在会在实现阶段后自动跑 validation。

这意味着：

- worker 说“改完了”不算结束
- 必须 validation 通过，run 才能真正 `completed`
- 如果 validation fail，run 会停下来，closeout 不会被误当成成功

你在 `status` 里会看到：

- `Validation required`
- `Validation status`
- `Validation stage`

## 10. 失败后怎么恢复

### 10.1 resume

适合：

- 上次 run 因为失败或 stall 中断
- 计划本身没问题

```bash
PYTHONPATH=src python3 -m codex_team.cli resume <run_id> \
  --backend codex \
  --isolation worktree
```

### 10.2 replan

适合：

- 任务理解错了
- 计划需要重拆
- 上次失败后你想换一个任务描述

```bash
PYTHONPATH=src python3 -m codex_team.cli replan <run_id> \
  "agent team 用另一种方式完成这个任务"
```

## 11. 后台运行

如果你不想盯着终端，可以：

```bash
PYTHONPATH=src python3 -m codex_team.cli run \
  --backend codex \
  --detach \
  --repo /absolute/path/to/repo \
  "agent team 后台执行一个小任务"
```

之后再用：

```bash
PYTHONPATH=src python3 -m codex_team.cli status <run_id>
PYTHONPATH=src python3 -m codex_team.cli watch <run_id>
```

如果 daemon 已启动，`--detach` 会优先走 queue。

## 12. proof / smoke 命令

如果你想验证系统本身，而不是做业务任务，可以看：

- [docs/runbooks/runtime-proof.md](./runbooks/runtime-proof.md)
- [docs/proof-results.md](./proof-results.md)

当前 proof runner：

```bash
python3 scripts/run_runtime_proofs.py write-merge
python3 scripts/run_runtime_proofs.py validation-fail
python3 scripts/run_runtime_proofs.py recovery
python3 scripts/run_runtime_proofs.py merge-conflict
python3 scripts/run_runtime_proofs.py daemon-queue
python3 scripts/run_runtime_proofs.py cross-repo
python3 scripts/run_runtime_proofs.py soak
```

## 13. 新手最容易踩的坑

### 坑 1：source repo 不干净就直接跑写任务

后果：

- worktree 可能回退
- merge 结果会变脆

建议：

```bash
git status --short
```

先保证 source repo 干净。

### 坑 2：第一次就跑大任务

建议顺序：

1. `dry-run`
2. 真实 read-only
3. 小写任务
4. 再做复杂任务

### 坑 3：只看最后一句输出，不看 artifacts

最重要的检查点其实是：

- `status`
- `events`
- `validation-results`
- `merge plan/report`

不是 worker 最后那一句自然语言。

### 坑 4：validation failed 还以为任务算成功

不是。

只要 `Validation status: failed`，就不能算成功完成。

### 坑 5：merge plan 不安全还强行 apply

先看：

```bash
codex-team merge <run_id> --strategy plan
codex-team merge <run_id> --strategy report
```

确认安全再 `apply-safe`。

## 14. 一个推荐的新手路径

如果你第一次真正使用，建议按这个顺序来：

1. 安装并确认 `codex --version`
2. 跑一次 `dry-run`
3. 跑一次真实 read-only team task
4. 跑一次小写任务并查看 `validation-results`
5. 跑一次 `merge --strategy plan`
6. 最后再考虑 `apply-safe`

## 15. 你还应该看什么

- [README.md](../README.md)
- [process-spec.md](./process-spec.md)
- [runtime-proof-plan.md](./runtime-proof-plan.md)
- [runtime-beta-proof-plan.md](./runtime-beta-proof-plan.md)
- [runbooks/runtime-proof.md](./runbooks/runtime-proof.md)

如果你已经不是新手，而是想理解系统怎么设计和如何证明可靠性，优先看这些文档，而不是只看这篇入门文档。
