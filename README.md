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
└── plugins/
    └── doc-writing-suite/                   # AGY 插件包（同时提取其中技能同步给 Codex）
        ├── plugin.json
        ├── README.md
        ├── assets/logo.svg
        └── skills/
            └── doc-pipeline/SKILL.md        # 总调度技能
```

> 后续扩展新工具时：
> - 完整套件放入 `plugins/<plugin-name>/`；
> - 单个独立技能放入 `skills/<skill-name>/SKILL.md`；
> - 重新运行 `./install.sh` 即可自动同步到 AGY 与 Codex。

---

## 使用示例

在 Antigravity、AGY CLI 或 Codex 中直接说：

* **交互式共创模式（默认，适合重要方案 / PRD / RFC）**：
  > “用 `doc-pipeline` 帮我写一份 XX 系统的架构重构方案文档”
* **全自动直出模式（适合日常文档 / 已有素材）**：
  > “用 `doc-pipeline` 快速模式，根据这些资料直接出终稿文档，复杂架构配 Excalidraw 图”
