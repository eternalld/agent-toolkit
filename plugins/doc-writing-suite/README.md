# 高质量文档写作套件 (`doc-writing-suite`)

将个人高标准文档写作范式与 4 个开源精选技能封装为统一的四阶段流水线，同时支持 **Antigravity** 与 **Codex**。

## 包含技能

| 技能 | 定位 | 上游来源 |
| :--- | :--- | :--- |
| **`doc-pipeline`** | **总调度器（入口）**：融合 4 条写作范式、双执行模式（交互式/全自动）与图表组合路由 | 本地编排 |
| `doc-coauthoring` | 阶段 1 & 4：目的对齐、大纲共创、读者视角盲测 | `anthropics/skills` |
| `humanizer-zh` | 阶段 3（中文）：去除中文空话、重复表述与 AI 模板腔 | `op7418/humanizer-zh` |
| `humanizer` | 阶段 3（英文）：去除英文 AI 写作痕迹与冗余套话 | `blader/humanizer` |
| `excalidraw-diagram` | 阶段 2 图表路由：生成可二次编辑的 `.excalidraw` 手绘风架构图 | `coleam00/excalidraw-diagram-skill` |
| `visual-explainer` | 阶段 2 图表路由：生成高密度单页交互式 HTML 汇报/评审页 | `nicobailon/visual-explainer` |

## 触发方式

* **交互式模式（默认，适合重要方案/PRD/RFC）**：
  > “用 `doc-pipeline` 帮我写一篇关于 XX 的技术方案文档”
* **全自动直出模式（适合日常文档/已有素材）**：
  > “用 `doc-pipeline` 快速模式，根据这些资料直接出终稿文档”
