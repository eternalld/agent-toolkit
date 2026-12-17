# Pilot Verification Report (Stage 1)

- **Decision**: PENDING
  *(完成冒烟验证后改为 `GO` 或 `NO-GO`；若为 `NO-GO`，须在 `FAILED_EXPERIMENTS.md` 记录原因并回退 Stage 0)*
- **Pilot Date**: TODO: YYYY-MM-DD
- **Evidence Log Paths**:
  - TODO: 填入至少 1 个真实存在的冒烟日志/产物路径（如 `results/logs/PILOT_01/stdout.log` 或 `runs/20261217_s1_pilot/stdout.log`）

## Deterministic Sanity Checks
- [ ] 数据与接口对齐检查通过（无静默 NaN / 形状错位 / 评测泄漏）
- [ ] 核心数值/机制探针通过（如 MOPD 的 logprob 对齐、Harness RSI 的沙箱隔离）
- [ ] 极简基线与候选方法在相同小样本/短步数下可复现

## Pilot Comparison
| Variant | Dataset / Slice | Steps / Budget | Primary Metric | Guardrail Metric | Log Path |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Baseline | TODO | TODO | TODO | TODO | TODO |
| Candidate | TODO | TODO | TODO | TODO | TODO |

## Signal Diagnosis & Go / No-Go Rationale
TODO: 明确说明是否观察到可复现的正向信号、遇到的异常以及下一步进入 Stage 2 或回退 Stage 0 的理由。
