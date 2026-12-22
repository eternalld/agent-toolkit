---
name: training-ops
description: 模型训练与复现工程套件总中枢（Schema 驱动、零硬编码）。统一调度实验设计核对、数据评测审计、集群冒烟测速、训练监控止损、批量评测归档与跨模型迁移 6 个子技能，支持 lite/standard/strict 三档严格度与 .toml/.json/.yaml 任意命名配置。用于规划或执行 SFT、GRPO、MOPD、Agent 评测等训练工程闭环，可独立使用或嵌入 research-loop Stage 1–2。
---

# `training-ops`：模型训练与复现工程中枢

你负责调度 `training-ops-suite` 的 6 个分层工程子技能，用**可复用的声明式配置 + 确定性标准库脚本**把模型训练、论文复现与系统消融做成「不白烧卡、可审计、零硬编码」的标准化流水线。

---

## 一、与 `research-loop-suite` 的边界分工

- **`research-loop-suite`（宏观科研治理）**：管 Stage 0–6 选题立项、假设证伪、盲审挑刺、Claim-to-Log 审计与论文写作。
- **`training-ops-suite`（微观训练与复现工程）**：管实验设计契约、数据质量与评测一致性、集群体检与冒烟测速、训练盯盘止损、检查点交付与批量评测归档、跨模型/跨领域迁移。
- 联动策略由 `integrations.research_loop` 控制（`auto` | `enabled` | `disabled`）：`auto` 下仅当项目存在 `.research/` 时联动台账与 `sync_evidence.py`，否则完全独立运行。

---

## 二、6 个分层子技能路由表

| 优先级 | 技能（同级相对路径） | 适用时机 | 关键脚本（位于本技能 `scripts/`） |
| :---: | :--- | :--- | :--- |
| **P0** | `../experiment-design-check/SKILL.md` | 立项/开跑前核对实验契约、拓扑不变量与目录归属 | `config_loader.py`、`validate_card.py` |
| **P0** | `../data-and-eval-audit/SKILL.md` | 换数据集/配比/评测集前做分布、去污染与协议审计 | `audit_data_eval.py` |
| **P0** | `../cluster-and-smoke-test/SKILL.md` | 换机器/改并行度或正式开训前做资源核验与 2–5 步冒烟 | `check_cluster_smoke.py` |
| **P1** | `../training-monitor/SKILL.md` | 训练启动后定时盯盘、解析指标、异常红线止损 | `parse_metrics.py`、`ops_state.py` |
| **P1** | `../eval-and-report/SKILL.md` | 训练结束后检查点交付、批量评测、汇总对比与轻重分离归档 | `audit_data_eval.py`、`ops_state.py` |
| **P2** | `../recipe-transfer-guide/SKILL.md` | 迁移到新基座模型或新业务领域前核对架构与护栏差异 | `config_loader.py` |

---

## 三、三档严格度与零硬编码约定

1. **三档严格度（按实验成本自由选择）**：
   - **`lite`**：快速调试/短实验，只守防炸底线（目标目录已确认、盘不爆、路径存在、2 步不 OOM/NaN）。
   - **`standard`（默认）**：常规复现与多组消融，跑齐 P0 体检 + 2–5 步冒烟测速 + 训练监控 + 同口径对比表。
   - **`strict`**：正式主实验/发论文，启用全量哈希与**不可豁免诚信红线**。
2. **零硬编码配置契约**：
   - 仅约束逻辑 Schema，不写死配置文件名或后缀。项目可自由使用 `.toml`、`.json` 或 `.yaml`/`.yml`，并通过 `--card <path>` / `--profile <path>` / `--state-file <path>` 传入。
   - 套件内置参考模板位于 `templates/experiment_card.toml` 与 `templates/profiles/{generic,sft,grpo,mopd,agent-eval}.toml`（零依赖开箱即用）。
3. **软硬分级 + 单次作用域豁免（Waiver）**：
   - **Blocker（硬阻断）**：必须修复，或显式通过 `ops_state.py waive` 记录单次豁免（强制 `scope="single_run"`、理由与批准人，严禁跨次静默继承）。
   - **不可豁免红线（`strict` 模式拒绝豁免）**：`readonly_eval_integrity`、`train_eval_decontamination`、`fail_closed_denominator`、`no_fabricated_logs`、`heavy_root_approved`。
   - **Advisory（软提示）**：照亮风险并由用户自主决定是否继续。
4. **实验总目录显式审批铁律**：
   - 任何涉及新建重型实验总目录（`paths.heavy_root`）的操作，**必须先向用户呈现具体路径规划并获得明确同意**（将 `paths.heavy_root_approved` 置为 `true`），再创建目录或落盘重资产。

---

## 四、推荐标准执行流

```bash
# 1. 初始化本次运行状态卡（文件名可自定义，默认 ops_manifest.json，避免与 sync_evidence 的 manifest.json 撞名）
python3 "<ops_dir>/scripts/ops_state.py" init --state-file "<run_state>" --run-id "<run_id>" --mode standard

# 2. P0 三连体检（按需调用全部或单个子技能）
python3 "<ops_dir>/scripts/validate_card.py" --card "<card_path>" --profile "<profile_path>" --json
python3 "<ops_dir>/scripts/audit_data_eval.py" profile --input "<train_file>" --profile "<profile_path>" --json
python3 "<ops_dir>/scripts/check_cluster_smoke.py" disk --path "<heavy_root>" --profile "<profile_path>" --json

# 3. 训练中监控与异常红线判定
python3 "<ops_dir>/scripts/parse_metrics.py" --log "<train_log>" --profile "<profile_path>" --json
```
