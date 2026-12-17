# Benchmark Selection & Evaluation Protocol (Stage 0 -> Stage 1 Lock)

> 规则：在进入 Stage 2 全量实验前必须锁死本文件；评测脚本与基准数据置于只读区（`eval/`），实验期间严禁擅自更改题目、解码参数或评判口径。

## 1. Benchmark Portfolio (Three-Tier Matrix)
- **Primary In-Distribution Benchmarks（核心主战场）**:
  - TODO: 列出 2~3 个强信号主基准（例：MOPD 选 MATH-500 / AIME24 / LiveCodeBench / IFEval；Harness RSI 选 SWE-bench Verified slice / Terminal-Bench）
- **Held-Out OOD Benchmarks（防过拟合与跨分布泛化）**:
  - TODO: 列出至少 1 个独立分布外基准（Harness RSI 必须放在只读 `eval/ood_heldout/`，外环 Agent 禁止读取明文）
- **Guardrail / Regression Benchmarks（护栏与防退化）**:
  - TODO: 列出防止能力退化或成本失控的护栏指标（如通用问答回归、安全拒答、平均 Token/延迟/步数预算）

## 2. Judging Criteria & Verification Oracle
- **Verifier Type**: TODO: 明确每个基准的裁判机制（优先确定性规则/单测/编译器/符号验真；若使用 LLM-as-a-Judge，必须写死 Judge 模型版本、温度 `0`、固定 Prompt 文件路径及双向位置去偏规则）
- **Decoding & Sampling Protocol**:
  - `temperature`: TODO
  - `top_p`: TODO
  - `max_tokens`: TODO
  - `num_samples (Pass@k / Avg@n)`: TODO（高方差推理/Agent 基准必须多采样取均值并报告标准差或置信区间）

## 3. Anti-Contamination & Fairness Rules
- **Baseline Parity**: 所有 Baseline 与主方法共享完全一致的 `eval/` 脚本、超时上限、沙箱配额与工具预算。
- **No Metric Cherry-Picking**: 每个 Checkpoint / Harness 版本必须汇报完整多维表格，严禁只汇报涨点子集而隐藏掉点域。
