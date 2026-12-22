---
name: eval-and-report
description: P1 训练工程子技能：批量评测与复盘归档。覆盖检查点交付与推理等价冒烟、大规模两阶段评测防原地污染与 cgroup 核数适配、Fail-Closed 完整度核算、全领域对照复盘表生成，以及重资产大盘与轻证据 Git 的安全分离归档。
---

# P1 · `eval-and-report`（批量评测与复盘归档）

把训练产出的检查点变成**可信、可复现、账目清晰**的实验结论，严防“训练很认真、评测和归档全漏风”。

---

## 四步闭环规程

### Step 0 · 检查点交付门禁
- 核对检查点目录非半写状态（分片索引与文件完整）；若需 FSDP→HF 或 LoRA 合并，须在空输出目录、确认可用空间 `>= 1.2x` 权重体积且开启 `pipefail` 下执行。
- 合并/导出后必须用目标推理引擎跑一次最小独立加载与短生成等价冒烟，确认无缺权重/错模板。

### Step 1 · 大规模两阶段评测工程护栏
- **协议绝对对齐**：所有对照模型（起点基线 + 各消融组 + 参考上界）必须使用完全一致的只读评测协议，先跑 `audit_data_eval.py eval-parity` 校验生效参数。
- **防原地写回污染**：部分官方打分脚本会原地修改 rollout `.parquet` 写回 `score` 列；打分前须记录原始生成校验和或对副本/只读备份打分，并支持分片断点续生成。
- **容器 CPU 与长上下文护栏**：代码沙箱并发数必须对齐 cgroup 可用核数（`sched_getaffinity`）防假超时；长上下文生成检查日志零 OOM 与异常 KV Cache 抢占（`retract`）风暴。

### Step 2 · Fail-Closed 统计与定性抽查
- 严禁剔除缺失/解析失败/超时样本后重归一化分母；必须汇报 `scored/total` 完整度、截断率、解析失败率、超时率与模型失败 vs 兜底分离率。
- 全领域指标齐报（禁止只报涨点域隐藏退化域）；小样本高方差基准须标明采样次数 `n`；每个领域抽查若干条失败样例做定性归因。
- 跨环境/跨协议变更后的旧结果明确标注 `Legacy`，禁止与新协议结果直接混表对比。

### Step 3 · 轻重资产分离归档与复盘表
- 重型检查点与原始轨迹保留在 `paths.heavy_root`；仅将 `< max_evidence_kb` 的轻量日志、汇总 JSON、配置文件与复盘 Markdown 同步至 `paths.results_root`。
- 若项目启用了 `research-loop-suite`（`integrations.research_loop` 检测到 `.research/`），调用 `sync_evidence.py`（AGY 插件布局下位于 `../../../research-loop-suite/skills/research-loop/scripts/sync_evidence.py`，Codex 平铺目录位于 `../research-loop/scripts/sync_evidence.py`）时务必使用 **`--extra-include`**（追加而非覆盖默认规则），核查 `skipped_oversize` / `skipped_symlinks` / `renamed_collisions`，并回写实验台账。
- 复盘报告固定包含：① 精确对照表；② 实测 vs 预期诊断；③ 下一步消融或改进分叉建议。
