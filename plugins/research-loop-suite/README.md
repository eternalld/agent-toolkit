# 科研全生命周期闭环套件 (`research-loop-suite`)

面向 AI/ML 与通用科研的 **7 阶段闭环工作流套件**，用 **`.research/` 落盘状态机 + 确定性 Python 门禁脚本 + 跨平台 Markdown 技能路由** 落地完整科研闭环（含阶段内微迭代、跨阶段证伪回退、以及 Stage 6 → Stage 0 知识反哺飞轮），同时支持 **Antigravity (AGY / AGY CLI)** 与 **Codex**。

## 闭环 7 阶段与包含技能

| 技能 | 覆盖阶段 | 核心职责与验收效果 |
| :--- | :--- | :--- |
| **`research-loop`** | **总调度器（入口）** | 读取/推进 `.research/STATE.json`，路由对应阶段子技能，调用门禁脚本校验流转与回退，适配 AGY/Codex 能力 |
| `research-topic-framing` | **Stage 0** 选题与问题定义 | 文献痛点扫描、查重、批判收敛 RQ，产出含可证伪假设与 No-Go 条件的 `PROBLEM_SPEC.md` |
| `research-pilot-experiment` | **Stage 1 & 2** Pilot 冒烟与主实验 | 低成本 Pilot 正向信号验证（Fail Fast）→ 公平全量主实验与台账登记（`PILOT_REPORT.md` / `EXPERIMENT_LEDGER.md`） |
| `research-adversarial-audit` | **Stage 3 & 4** 对抗证伪与证据审计 | 独立盲审挑刺、多轮消融与 OOD 压测（`CRITIQUE_LOG.md`）→ 100% Claim-to-Log 原始日志自动核验（`CLAIM_LEDGER.json`） |
| `research-paper-close` | **Stage 5 & 6** 写作审稿与知识反哺 | 联动 `doc-pipeline` 写作/出图/润色 + Rebuttal → 沉淀 `RESEARCH_WIKI.md` 与 `FAILED_EXPERIMENTS.md` 孵化下一轮选题 |

## 确定性门禁脚本（AGY & Codex 通用，零第三方依赖）

位于 `skills/research-loop/scripts/`（仅依赖 Python 3.9+ 标准库）：

* `init_research.py`：在课题目录初始化 `.research/` 状态机与工件模板，支持 `--preset general|mopd|harness-rsi` 和 `--scaffold-repo`（一键生成多机轻量同步目录 `notes/`、`eval/`、`runs/`、`results/`、`AGENTS.md`、`.gitignore`）。
* `sync_evidence.py`：将 GPU 服务器 `runs/<dir>` 中轻量日志/指标/配置和 SHA-256 清单归档到 Git 跟踪的 `results/logs/<RunID>/`，自动跳过大权重与超大文件，实现 Mac ↔ Linux 轻量同步与本地审计。
* `gate_check.py`：按 Stage 0–6 校验准出门禁（含 Stage 1 锁死 `BENCHMARK_SPEC.md`/`ENV_SPEC.md`、Stage 2 只读 `eval/` 防篡改），支持 `--status`、`--stage N`、`--advance`、`--backtrack <target> --reason "..."`。
* `audit_claims.py`：逐条核对 `.research/CLAIM_LEDGER.json` 中的论点与数值是否真实出现在原始运行日志中。

## 触发方式（AGY & Codex 通用）

* **启动新课题（含领域预设）**：
  > “用 `research-loop` 初始化当前课题（preset 选 `mopd` / `harness-rsi`），开始 Stage 0 选题立项”
* **跨会话/跨机器续跑**：
  > “用 `research-loop` 查看当前状态，继续推进当前阶段”
* **跨模型对抗审稿（推荐：AGY 跑实验 + Codex 跑盲审，或反过来）**：
  > “用 `research-adversarial-audit` 对当前 `.research/` 实验台账做盲审挑刺和 Claim-to-Log 审计”
* **阶段失败回退与止损**：
  > “Pilot 信号不成立，用 `research-loop` 记录失败原因并回退到 Stage 0 重新收窄选题”
