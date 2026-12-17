---
name: research-paper-close
description: 科研闭环 Stage 5 与 Stage 6 子技能：论文/技术报告写作、模拟审稿与 Rebuttal，以及知识沉淀（RESEARCH_WIKI.md / FAILED_EXPERIMENTS.md）与下一轮选题反哺。可自动联动 doc-pipeline 套件完成高密度图表与去 AI 味润色。
---

# Stage 5 & Stage 6：成果表达、审稿迭代与知识沉淀反哺

执行前先读 `.research/CLAIM_LEDGER.json`、`.research/CRITIQUE_LOG.md` 与 `.research/EXPERIMENT_LEDGER.md`。

---

## Stage 5：成果表达与外部审稿迭代

### 目的
把经受过 Stage 4 证据链审计的技术真相，转化为逻辑严密、图表高密度、无 AI 套话的论文/技术报告，并通过多轮模拟或真实审稿打磨。

### 多轮迭代流程
1. **严格基于审计台账写正文（零编造数字）**：
   - 正文与主表中的所有定量指标必须直接引用 `.research/CLAIM_LEDGER.json` 中已通过核验的数据。
   - 优先使用确定性脚本（Python/Matplotlib/TikZ）直接从原始结果文件生成图表，禁止手抄数字画图。
2. **自动联动 `doc-writing-suite`（如已安装）**：
   - 撰写技术报告 / 架构论文 / 汇报材料时，可直接按技能名联动已安装的文档套件技能（Codex 位于同级 `../<skill>/SKILL.md`，AGY 位于 `../../../doc-writing-suite/skills/<skill>/SKILL.md`）：
     - `doc-pipeline`（目的对齐、大纲共创、域外小白盲测与图表路由）
     - `excalidraw-diagram`（机制/系统架构示意图）
     - `visual-explainer`（汇报/评审用高密度交互式 HTML 页）
     - `humanizer-zh` 或 `humanizer`（按语言去 AI 腔与废话，严格保留技术事实与数值精度）
3. **多轮模拟顶会审稿 & Rebuttal**：
   - 至少执行 1 轮严格模拟审稿（检查叙事逻辑、公式一致性、Limitations 诚实度、图表可读性），修改后将轮次更新到 `.research/PAPER_STATUS.md` 的 `Review Rounds Completed`。
   - 若收到真实审稿意见（Rebuttal 阶段）：逐条拆解问题 → 定向补实验并登记 `EXPERIMENT_LEDGER.md` & `CLAIM_LEDGER.json` → 重跑 `audit_claims.py` → 输出逐条带证据的 Rebuttal。
4. **更新 `.research/PAPER_STATUS.md` 并过 Stage 5 门禁**（`<research_loop_dir>` 为本 `SKILL.md` 同级的 `../research-loop` 绝对路径）：
   ```bash
   python3 "<research_loop_dir>/scripts/gate_check.py" --root . --stage 5 --advance
   ```

---

## Stage 6：知识沉淀与大闭环反哺（Stage 6 → 下一轮 Stage 0）

### 目的
不让科研止步于发完一篇文章，而是把**有效方法论 + 被证伪的失败路线 + 本轮暴露的新瓶颈**沉淀为复利资产，直接触发下一轮更锋利的选题。

### 执行流程
1. **更新 `.research/FAILED_EXPERIMENTS.md`**：
   - 确认所有本轮被证伪的假设、崩溃配置、无收益变体和边界失效条件均已完整归档，清除占位 `TODO:`。
2. **更新 `.research/RESEARCH_WIKI.md`**：
   - 提炼 `Key Takeaways`（经日志验证的 3~5 条硬结论）；
   - 梳理 `Reusable Assets & Recipes`（可复用的脚本、评测套件、超参经验或 Skill）；
   - 如实记录 `Limitations & Failure Boundaries`；
   - 基于上述 Limitations，孵化 1~3 个高价值的 `Next-Cycle Candidate Topics`。
3. **过 Stage 6 门禁并完成大闭环**：
   ```bash
   python3 "<research_loop_dir>/scripts/gate_check.py" --root . --stage 6 --advance
   ```
   *(门禁通过后，`STATE.json` 会自动将本轮工件归档至 `.research/archive/cycle_<N>/`，重置新模板并将 `cycle` 加 1 流转回 `Stage 0`，开启下一轮科研飞轮！)*
