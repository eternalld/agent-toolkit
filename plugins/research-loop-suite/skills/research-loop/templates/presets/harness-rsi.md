# Domain Preset: Harness RSI (Recursive Self-Improvement)

> 针对 Agent 脚手架递归自进化的专属硬门禁与防过拟合规则。

## Mandatory Structural Guardrails
1. **Strict Train / Dev / Held-Out OOD Isolation（防背题生命线）**：
   - 外环进化/改写 Harness 的 Agent **严禁读取** `eval/ood_heldout/` 下的题目原文、测试用例与逐题轨迹；仅允许读取训练集轨迹与 OOD 的聚合标量分数。
2. **Anti-Bloat & Pruner Budget（防脚手架膨胀污染）**：
   - 必须在 `PROBLEM_SPEC.md` 中写死复杂度预算：System Prompt Token 上限、工具数量上限、平均交互轮次/Token 成本上限。
   - 每隔 N 轮进化必须执行一次**减法剪枝（Pruning / Ablation）**，删除对 OOD 无净增益的规则、Prompt 片段或工具。
3. **Pre-Commit Admission Gating（准入门禁）**：
   - 候选 Harness 补丁只有同时满足：`OOD 聚合分净提升 ∧ Token/延迟成本未越界 ∧ 静态审计无针对特定题目的硬编码特判`，才允许合入主分支；未通过补丁须记录到 `.research/FAILED_EXPERIMENTS.md`。
4. **Isolated Worktree / Sandbox Execution**：
   - 并行进化多路候选脚手架时必须隔离工作目录（如 Git worktree）与任务执行沙箱，严禁互相污染状态或篡改评测脚本。
