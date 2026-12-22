---
name: data-and-eval-audit
description: P0 训练工程子技能：数据与评测审计。实测训练集/验证集分布、空值、内部重复率、长度分位与截断率、训练与评测去污染重合率、只读黄金标签自洽性、裁判正负故障注入单测以及生效评测命令与只读协议的一致性。
---

# P0 · `data-and-eval-audit`（数据与评测审计）

在把数据喂进 GPU 前，先用确定性探针照亮数据脏点、泄漏风险与评测口径漂移。

---

## 审计维度（通用项 + Profile 按需扩展）

1. **数据分布与质量实测**
   - 核对总行数、各子集/领域占比、文件 SHA-256、空值/损坏率、精确与规范化内部重复率。
   - 统计 Prompt / Response 长度分位数（`p50 / p90 / p99 / max`）及在目标长度上限下的截断率，避免绝大部分长推理样本被硬截断。
2. **防泄漏与切分纪律**
   - 实测训练集与全部评测集之间的精确/规范化重合率（`standard`/`strict` 默认要求 `0` 重合；`strict` 下不可豁免）。
   - 禁止训练框架对已切分数据再做隐式随机切分（如未显式关闭框架默认 `split_dataset_ratio`）；多源合并须按题面/样本组去重。
3. **只读黄金标签自洽审计（Gold Contract Audit）**
   - 用严格校验器直接扫只读评测集的黄金标注，提前识别标注规范冲突与理论天花板（**只读报告，严禁私改评测集**）。
4. **裁判正负双向故障注入单测（Verifier Oracle）**
   - 除正向正确答案外，必须覆盖负向畸形样例：空输出、乱码、超时、补零数字等价、非法格式，并确认**模型失败与下游兜底结果严格分离**。
   - 核验第三方判分依赖（如外部规则库、词典/NLTK 资源）与沙箱是否真实可用。
5. **评测协议一致性（防上游默认脚本静默覆盖）**
   - 对比**实际生效的评测命令行/配置**与项目只读评测规范（`temperature`、`top_p`、`top_k`、`max_tokens`、`max_model_len`、`n`、`stop_token_ids`），严禁盲信上游默认评测脚本参数。
   - 改动模型或解码参数时必须切换独立评测 `<label>` 或校验配置签名，防止误复用旧生成缓存。
6. **按范式扩展项**（由 Profile `[checks]` 开启）
   - **SFT**：核查多轮 `loss_mask` 可空整数浮点化（`NaN`）、零监督样本占比与防双 BOS（`add_special_tokens=False`）。
   - **Agent / 规则评测**：核查官方抽取器一致性与 LLM 裁判校准指标。

---

## 执行命令

```bash
# 1. 数据分布/质量/重复率体检（支持 jsonl/json/csv，含 pyarrow 时支持 parquet）
python3 "<ops_dir>/scripts/audit_data_eval.py" profile \
  --input "<train_file>" --text-field prompt --domain-field domain --profile "<profile_path>" --json

# 2. 训练 vs 评测去污染核验
python3 "<ops_dir>/scripts/audit_data_eval.py" overlap \
  --train "<train_file>" --eval "<eval_file_1>" "<eval_file_2>" --profile "<profile_path>" --json

# 3. 生效评测参数 vs 只读评测协议一致性校验
python3 "<ops_dir>/scripts/audit_data_eval.py" eval-parity \
  --spec "<eval_spec_path>" --effective "<effective_eval_config>" \
  --keys temperature,top_p,top_k,max_tokens,max_model_len,n --json
```
