# Domain Preset: MOPD (Multi-Teacher On-Policy Distillation)

> 针对多教师同策略蒸馏小模型训练的专属硬门禁与验证规则。

## Mandatory Stage 1 (Pilot) Oracles
1. **Tokenizer & Logprob Alignment Probe（最高优先级）**：
   - 在开训前必须跑通对齐脚本：对同一批 `prompt + completion`，校验 Teacher 推理服务、Student Rollout 引擎（vLLM/SGLang）与 Student Trainer 前向的 token ID 完全一致，且逐 token `logprob` 最大绝对误差在可接受阈值内（建议 `< 1e-3` 或明确记录精度容差）。
2. **Micro 50-100 Step Overfit / Convergence Smoke**：
   - 未在微型样本集（如 32~64 条样本）上跑通 `Student Rollout -> Teacher Logprob -> Token-level Advantage -> Backward -> Loss/KL 稳定变化` 前，严禁提交大规模 GPU 作业。

## Mandatory Stage 2 & 3 Guardrails
3. **Domain Dominance Monitoring（防多域梯度淹没）**：
   - 必须分领域记录 $\hat{A}_t$ 均值/方差、有效 KL 与各领域梯度贡献占比（如 Math / Code / Instruction Following），检测高离散度领域是否淹没低方差推理领域（必要时引入 DN-MOPD 域归一化）。
4. **Pareto Multi-Domain Evaluation & Read-Only Eval**：
   - 严禁修改只读评测集与固定解码参数（`temperature`、`top_p`、`max_tokens`、Judge Prompt）；每个 Checkpoint 必须汇报多域全套指标，严禁只报涨点域而隐藏退化域。
5. **Anomaly Early-Stop Checklist**：
   - 监控熵塌陷（Entropy Collapse）、生成长度异常暴涨/塌缩、KL 爆炸与异步 Rollout 掉队；触发异常立即保存诊断现场并写入 `.research/FAILED_EXPERIMENTS.md`。
