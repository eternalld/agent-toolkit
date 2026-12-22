# Benchmark Selection & Evaluation Protocol (Stage 0 -> Stage 1 Lock)

> 规则：本文件作为**多基准总索引**，在进入 Stage 2 前必须锁死（无 `TODO`）。每个基准的唯一解码与评分真值放在只读子目录 `eval/benchmarks/<bench>/`（含 `spec.toml`、可选 `data.sha256`、`eval.py`、`test_oracle.py`），Stage 1 锁盘后由 `gate_check.py` 做全量 SHA-256 校验。

## 1. Benchmark Portfolio (Three-Tier Matrix)

| BenchmarkID | Tier | Dir | EnvRef | Metric | Decoding / Samples | Verifier |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| TODO_BENCH_1 | primary | `eval/benchmarks/<bench>/` | `envs/<env>/` | TODO | TODO | TODO |
| TODO_OOD | ood_heldout | `eval/ood_heldout/<bench>/` | `envs/<env>/` | TODO | TODO | TODO |
| TODO_GUARD | guardrail | `eval/benchmarks/<bench>/` | `envs/<env>/` | TODO | TODO | TODO |

## 2. Cross-Benchmark Aggregation & Fairness Rules
- **Aggregation Formula**: TODO: 明确跨基准汇总口径（如三级宏平均、头空间恢复率、配对统计检验与置信区间）。
- **Oracle Self-Test**: 每个主基准须在 Stage 1 前通过 `eval/benchmarks/<bench>/test_oracle.py`（黄金样本必过、合成缺陷必挂）。
- **Baseline Parity & No Cherry-Picking**: 所有对照与主方法共享完全一致的 `spec.toml` 与裁判；每个检查点必须汇报全部基准与截断/护栏指标。
