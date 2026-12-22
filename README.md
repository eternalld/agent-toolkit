# agent-toolkit

个人精选的 AI Agent 工具集合与工作流编排仓库，支持在 **本地 Mac** 与 **Linux 服务器** 的 **Antigravity (AGY / AGY CLI)** 和 **Codex** 之间一键安装与同步。

本仓库保持极简轻量：**只托管自研编排技能、插件配置与同步脚本**，依赖的开源上游技能在执行 `./install.sh` 时自动按需拉取最新版本。

---

## 已收录工具

### 1. `doc-writing-suite`（高质量文档写作套件）

围绕四个核心写文档范式（**明确目的、核心清晰、域外小白可读大纲、高密度图表**）设计的四阶段文档写作流水线，由自研总调度技能 [`doc-pipeline`](plugins/doc-writing-suite/skills/doc-pipeline/SKILL.md) 编排以下 5 个开源上游技能：

| 阶段 | 技能 | 作用 | 上游来源 |
| :--- | :--- | :--- | :--- |
| **总入口** | **`doc-pipeline`** | 四阶段编排、双执行模式（交互式共创 / 全自动直出）、图表与语言路由 | 本仓库自研 |
| **Phase 1 & 4** | `doc-coauthoring` | 目的对齐、大纲共创、域外小白视角盲测 | [anthropics/skills](https://github.com/anthropics/skills) |
| **Phase 2（图）** | `excalidraw-diagram` | 复杂系统架构、可二次编辑 `.excalidraw` 手绘风图 | [coleam00/excalidraw-diagram-skill](https://github.com/coleam00/excalidraw-diagram-skill) |
| **Phase 2（页）** | `visual-explainer` | 汇报 / 评审 / 深度总结单页高密度交互式 HTML | [nicobailon/visual-explainer](https://github.com/nicobailon/visual-explainer) |
| **Phase 3（中）** | `humanizer-zh` | 中文去废话、去重复、去 AI 模板腔 | [op7418/humanizer-zh](https://github.com/op7418/humanizer-zh) |
| **Phase 3（英）** | `humanizer` | 英文去 AI 写作痕迹与冗余表达 | [blader/humanizer](https://github.com/blader/humanizer) |

*(轻量内联流程图 / 时序图 / 状态机由 `doc-pipeline` 直接使用克制的 Mermaid 内嵌到 Markdown 中。)*

### 2. `research-loop-suite`（科研全生命周期闭环套件）

面向 AI/ML（内置 **MOPD** 与 **Harness RSI** 预设）与通用科研的 **7 阶段闭环工作流套件**，通过 **`.research/` 落盘状态机 + 确定性 Python 门禁脚本（零第三方依赖）+ 跨平台技能路由** 实现「阶段内微迭代 + 跨阶段证伪回退 + Stage 6 反哺下一轮 Stage 0」完整科研飞轮，由总调度技能 [`research-loop`](plugins/research-loop-suite/skills/research-loop/SKILL.md) 统一编排：

| 阶段 | 技能 | 核心目的与准出门禁 | 上游来源 |
| :--- | :--- | :--- | :--- |
| **总入口** | **`research-loop`** | `.research/STATE.json` 状态机管理、门禁脚本调度、失败回退与 AGY/Codex 路由 | 本仓库自研 |
| **Stage 0** | `research-topic-framing` | 文献痛点扫描、查重、收敛 RQ 与可证伪假设，落盘 `PROBLEM_SPEC.md` | 本仓库自研 |
| **Stage 1 & 2** | `research-pilot-experiment` | 低成本 Pilot 冒烟（Go/No-Go）→ 公平全量主实验台账（`EXPERIMENT_LEDGER.md`）+ 只读 `eval/` 防篡改 | 本仓库自研 |
| **Stage 3 & 4** | `research-adversarial-audit` | 独立盲审/跨模型挑刺消融（`CRITIQUE_LOG.md`）→ `audit_claims.py` 100% Claim-to-Log 原始日志核验 | 本仓库自研 |
| **Stage 5 & 6** | `research-paper-close` | 联动 `doc-pipeline` 写作/出图/润色 + Rebuttal → 沉淀 `RESEARCH_WIKI.md` 孵化下一轮选题 | 本仓库自研 |

### 3. `training-ops-suite`（模型训练与复现工程套件）

面向 SFT、GRPO/RL、多教师同策略蒸馏（MOPD）与 Agent 评测的**通用模型训练与复现工程套件**，与 `research-loop-suite` 正交互补（既可嵌入 Stage 1–2，也可脱离科研闭环独立使用）。采用 **Schema 驱动 + 零硬编码** 设计，支持 `lite` / `standard` / `strict` 三档严格度与 `.toml`/`.json`/`.yaml` 任意命名配置，由轻量中枢 [`training-ops`](plugins/training-ops-suite/skills/training-ops/SKILL.md) 统筹 6 个分层子技能：

| 层级 | 优先级 | 技能 | 核心职责 |
| :--- | :---: | :--- | :--- |
| **中枢入口** | — | **`training-ops`** | 三档严格度路由、范式 Profile 叠加、运行状态卡与单次豁免（`waivers`）、零依赖检查脚本承载 |
| **L1 契约** | **P0** | `experiment-design-check` | 目标/基线/单变量消融、精度算子锁、拓扑不变量、全链路预算与重型实验总目录显式审批门禁 |
| **L2 数据评测** | **P0** | `data-and-eval-audit` | 数据分布/重复/长度/去污染审计、只读黄金标签自检、裁判正负单测、生效评测参数一致性 |
| **L3 集群冒烟** | **P0** | `cluster-and-smoke-test` | 多机资源与动态挂载点余量、工作树真实补丁逆向校验、真实沙箱探针、2–5 步冒烟测速与开关断言 |
| **L4 巡检守护** | **P1** | `training-monitor` | 无头守护、功率(W)+步数看门狗、声明式指标变换与异常止损清理 |
| **L5 评测归档** | **P1** | `eval-and-report` | 检查点交付冒烟、两阶段评测防原地污染与 cgroup 核数适配、Fail-Closed 汇总与轻重资产分离 |
| **L6 迁移复利** | **P2** | `recipe-transfer-guide` | 跨基座架构/词表/思考控制符/并行缩放、跨领域 Token 配平与强制重立新基线 |

---

## 快速安装与同步（本地 & 服务器通用）

### 方式一：克隆后安装（推荐，后续直接 `git pull` 同步）

```bash
git clone https://github.com/eternalld/agent-toolkit.git ~/.agent-toolkit
cd ~/.agent-toolkit
bash install.sh
```

以后在任意服务器上更新同步：

```bash
cd ~/.agent-toolkit && git pull && bash install.sh
```

### 方式二：按需选择目标与参数

```bash
# 同时安装到 Antigravity (AGY / AGY CLI) 和 Codex（默认）
bash install.sh

# 只安装到 Antigravity / AGY CLI (~/.gemini/config/plugins/)
bash install.sh --agy

# 只安装到 Codex (~/.codex/skills/)
bash install.sh --codex

# 仅同步本仓库自研技能与配置，跳过拉取上游 GitHub 仓库（修改 doc-pipeline 后快速同步）
bash install.sh --skip-upstream

# 仅同步指定插件（可重复传入），并保留既有持久化软链
bash install.sh --plugin training-ops-suite --skip-upstream

# 若 Codex 持久化目录与 ~/.codex/skills 分离，自动维护软链
CODEX_SKILLS_DIR=/path/to/persistent/.codex/skills \
  bash install.sh --plugin training-ops-suite --codex-symlink-dir "$HOME/.codex/skills" --skip-upstream

# 预览将执行的步骤，不写入文件
bash install.sh --dry-run

# 服务器访问 GitHub 需要镜像/代理前缀时
GITHUB_BASE="https://ghproxy.example.com/https://github.com" bash install.sh
```

---

## 仓库目录结构

```text
agent-toolkit/
├── README.md
├── LICENSE
├── install.sh                               # macOS & Linux 通用安装/同步脚本
├── tests/
│   └── test_research_loop.py                # 科研闭环状态机与门禁端到端测试
└── plugins/
    ├── doc-writing-suite/                   # 文档写作套件（同时提取技能同步给 Codex）
    │   ├── plugin.json
    │   ├── README.md
    │   ├── assets/logo.svg
    │   └── skills/
    │       └── doc-pipeline/SKILL.md
    └── research-loop-suite/                 # 科研 7 阶段闭环套件（AGY & Codex 通用）
        ├── plugin.json
        ├── README.md
        ├── assets/logo.svg
        └── skills/
            ├── research-loop/               # 总调度器 + scripts/ (init/sync_evidence/gate/audit) + templates/ (含 BENCHMARK/ENV 契约与 mopd/harness-rsi 预设)
            ├── research-topic-framing/      # Stage 0
            ├── research-pilot-experiment/   # Stage 1 & 2
            ├── research-adversarial-audit/  # Stage 3 & 4
            └── research-paper-close/        # Stage 5 & 6
```

> 后续扩展新工具时：
> - 完整套件放入 `plugins/<plugin-name>/`；
> - 单个独立技能放入 `skills/<skill-name>/SKILL.md`；
> - 重新运行 `./install.sh` 即可自动同步到 AGY 与 Codex。

---

## 使用示例

在 Antigravity、AGY CLI 或 Codex 中直接说：

### 文档写作 (`doc-writing-suite`)
* **交互式共创模式（默认，适合重要方案 / PRD / RFC）**：
  > “用 `doc-pipeline` 帮我写一份 XX 系统的架构重构方案文档”
* **全自动直出模式（适合日常文档 / 已有素材）**：
  > “用 `doc-pipeline` 快速模式，根据这些资料直接出终稿文档，复杂架构配 Excalidraw 图”

### 科研闭环 (`research-loop-suite`)
* **新课题立项（指定领域预设：`mopd` / `harness-rsi` / `general`）**：
  > “用 `research-loop` 初始化当前课题（preset 选 `mopd`），进入 Stage 0 选题与问题定义”
* **跨会话 / 跨机器续跑推进**：
  > “用 `research-loop` 查看当前 `.research/` 状态，继续推进当前阶段并跑门禁校验”
* **跨模型对抗盲审（如 AGY 跑实验 + Codex 跑审稿审计）**：
  > “用 `research-adversarial-audit` 独立盲审当前实验台账、挑刺补消融并跑 Claim-to-Log 审计”
* **假设证伪止损回退**：
  > “Pilot 信号不成立，用 `research-loop` 把失败原因写入 `FAILED_EXPERIMENTS.md` 并回退到 Stage 0”
