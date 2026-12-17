# Problem Specification (Stage 0)

- **Topic Title**: TODO: 课题名称
- **Preset**: {{PRESET}}
- **Cycle**: {{CYCLE}}
- **Owner / PI**: TODO: 负责人

## Research Question
TODO: 用 1~2 句话明确核心科学问题（避免泛泛而谈）。

## Falsifiable Hypotheses
1. **H1**: TODO: 可被实验证伪的假设 1（写清预期方向与因果机制）。
2. **H2**: TODO: 可被实验证伪的假设 2。

## Novelty & Literature Gap
TODO: 现有代表工作的具体局限是什么？本方案相对最强基线的核心信息增量是什么？

## Primary Metrics
- **Main Metric**: TODO: 主评测指标与固定评测集路径（如 `eval/`）
- **Guardrail Metrics**: TODO: 成本/延迟/OOD 泛化/其他子域防退化指标

## No-Go / Failure Criteria
TODO: 明确满足什么条件时判定假设失败并触发止损或回退（例如：Pilot 阶段相对基线无显著正收益 / 数值误差超过阈值 / OOD 掉点超过 X%）。

## Compute & Data Budget
- **Compute Budget**: TODO: GPU/算力/时间上限
- **Data & Environment**: TODO: 数据集边界、只读目录声明、隔离环境说明
