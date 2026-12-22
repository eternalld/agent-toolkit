# 模型训练与复现工程套件 (`training-ops-suite`)

面向大模型微调（SFT）、强化学习（RL/GRPO）、多教师同策略蒸馏（MOPD）与 Agent 评测的**通用工程执行与运维套件**。它与宏观科研治理套件 `research-loop-suite` 正交互补：既可嵌入 Stage 1–2 作为底层工程引擎，也可在纯复现、模型微调或系统调优场景下**完全独立使用**。

## 设计核心原则（零硬编码）

1. **只约束数据结构（Schema），不卡文件名与后缀**：任何项目配置均可通过 `--card` / `--profile` / `--state-file` 传入自定义路径；统一加载器自动支持 `.toml`（标准库 `tomllib`）、`.json`（标准库 `json`）与 `.yaml/.yml`（检测到 `PyYAML` 即用，缺失则给出清晰引导）。
2. **三档严格度弹性适配**：
   - `lite`：快速试错/短调试，仅守防炸底线（路径、显存/磁盘余量、不 OOM/NaN）。
   - `standard`（默认）：常规复现与消融，跑齐 P0 体检 + 2–5 步冒烟测速 + 过程监控 + 对比归档。
   - `strict`：正式主实验/发论文，全量哈希锁、不可豁免诚信红线、可选联动 `.research/` 台账。
3. **软硬分级 + 单次豁免（Waiver）**：仅高危故障项为 Blocker，其余为 Advisory 风险提示；`strict` 模式下只读评测防篡改、去污染、Fail-Closed 完整性与禁造假不可豁免。
4. **目录归属显式确认**：正式创建重型实验总目录前必须先向用户明确呈现并获得同意，再落盘写入。

## 套件架构（1 轻量中枢 + 6 分层子技能）

| 层级 | 优先级 | 技能名称 | 核心职责 |
| :--- | :---: | :--- | :--- |
| **中枢入口** | — | **`training-ops`** | 模式路由（`lite`/`standard`/`strict`）、范式 Profile 叠加、运行状态卡与单次豁免管理、承载零依赖脚本与模板 |
| **L1 契约** | **P0** | `experiment-design-check` | 目标/假设、基线与单变量消融、精度与算子锁、拓扑不变量、全链路预算、目录确认门禁与 Go/No-Go 判据 |
| **L2 数据评测** | **P0** | `data-and-eval-audit` | 数据分布/空值/重复/Token分位、去污染、只读黄金标签自洽审计、正负裁判单测、生效评测命令 vs 协议一致性 |
| **L3 集群冒烟** | **P0** | `cluster-and-smoke-test` | 多机资源与挂载点动态余量、工作树真实补丁校验、真实沙箱探针、跨节点缓存隔离、2–5 步冒烟测速与开关断言 |
| **L4 巡检守护** | **P1** | `training-monitor` | 无头守护、功率(W)+步数看门狗、声明式指标转换与分领域监控、止损清理规范与失败留痕 |
| **L5 评测归档** | **P1** | `eval-and-report` | 检查点合并与推理等价冒烟、两阶段评测防原地污染与 cgroup 核数适配、Fail-Closed 汇总、轻重资产分离归档 |
| **L6 迁移复利** | **P2** | `recipe-transfer-guide` | 跨模型架构/词表/思考控制符/并行缩放检查、跨领域 Token 配平与防钻空子护栏、强制重立新基线 |

## 确定性脚本（位于 `skills/training-ops/scripts/`，Python 3.11+ 标准库零强制依赖）

- `config_loader.py`：统一配置加载器（`.toml`/`.json`/`.yaml` 自动分发 + 深合并）。
- `ops_state.py`：通用运行状态卡（默认 `ops_manifest.json`，文件名可配）与单次作用域 `waivers` 管理。
- `validate_card.py`：实验契约卡 Schema 校验、目录确认门禁、拓扑数学不变量与全链路预算核查。
- `audit_data_eval.py`：数据集分布/重复/长度/去污染审计、黄金标签自检与评测协议一致性校验。
- `check_cluster_smoke.py`：动态挂载点余量、工作树补丁逆向校验、真实沙箱探针、冒烟日志与耗时断言。
- `parse_metrics.py`：框架无关日志解析（`regex`/`jsonl`）、声明式指标变换与异常看门狗判定。

## 安装与校验

```bash
# 仅同步本套件到 AGY 与 Codex（保留既有持久化软链，不拉取上游）
bash install.sh --plugin training-ops-suite --skip-upstream

# 若 Codex 持久化目录与 ~/.codex/skills 分离
CODEX_SKILLS_DIR=/path/to/persistent/.codex/skills \
  bash install.sh --plugin training-ops-suite --codex-symlink-dir "$HOME/.codex/skills" --skip-upstream

# Antigravity 严格插件校验
agy plugin validate ~/.gemini/config/plugins/training-ops-suite --strict --json
```
