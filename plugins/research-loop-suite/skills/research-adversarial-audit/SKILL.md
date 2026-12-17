---
name: research-adversarial-audit
description: 科研闭环 Stage 3 与 Stage 4 子技能：对抗式盲审挑刺、消融分析与 Claim-to-Log 证据链审计。用于以独立干净上下文（或跨模型视角）主动证伪当前实验结果、补齐消融与 OOD 压测，并核验每条论文论点 100% 匹配磁盘原始日志。
---

# Stage 3 & Stage 4：对抗证伪消融与证据链审计

执行前先读 `.research/PROBLEM_SPEC.md`、`.research/EXPERIMENT_LEDGER.md` 与 `.research/PRESET_RULES.md`。

---

## Stage 3：对抗式证伪、消融与深度分析

### 目的
**主动推翻自己**——确认主指标提升确实源于你声称的核心机制，而不是调参巧合、数据泄漏、评测漏洞、成本暴涨或单域刷分。

### 强制盲审隔离原则
- **AGY 环境**：优先派生一个**干净上下文的只读子智能体**（只给它看 `.research/PROBLEM_SPEC.md`、`.research/EXPERIMENT_LEDGER.md`、核心代码和原始日志，**不给它看主对话的自我辩护草稿**）来撰写第一轮尖锐质疑。
- **Codex / 跨模型对抗**：如果你前面是用 AGY 跑的 Stage 1–2，强烈推荐直接切到 **Codex**（不同模型家族）调用本技能执行盲审，彻底打破单模型确认偏误。

### 多轮对抗迭代流程
1. **从 5 个维度往死里挑刺，写入 `.research/CRITIQUE_LOG.md`**：
   - **消融完整性（`ablation`）**：去掉核心组件后是否真的掉点？多组件是否各自有独立贡献？
   - **OOD 与多域退化（`ood`）**：换分布/换任务是否崩盘？（MOPD 查非目标域是否退化；Harness RSI 查 OOD 聚合分与是否背题）
   - **泄漏与作弊检查（`leakage`）**：是否存在测试集污染、Prompt 硬编码特判或评测口径不一致？
   - **效率与复杂度预算（`efficiency`）**：Token 消耗、延迟、显存或步数是否悄悄暴涨？（Harness RSI 强制做一轮 Pruner 减法消融）
   - **失败 Case 与边界（`failure-case`）**：最典型的 3~5 个失败样本长什么样？方法在什么边界下必然失效？
2. **分级处置与补实验闭环**：
   - 为每条质疑标注 `Severity: CRITICAL | MAJOR | MINOR` 与 `Status: OPEN`。
   - 针对所有 `CRITICAL` 和 `MAJOR` 条目补充对照/消融实验，将新运行登记回 `.research/EXPERIMENT_LEDGER.md`，再把对应 `RunID` 或日志路径填入 `Evidence`，把状态更新为 `RESOLVED`。
   - **核心假设被击穿时必须回退**：若消融证明核心机制无贡献、或 OOD 严重退化，严禁强行解释，立刻回退 Stage 1 重构方法（`<research_loop_dir>` 为本 `SKILL.md` 同级的 `../research-loop` 绝对路径）：
     ```bash
     python3 "<research_loop_dir>/scripts/gate_check.py" --root . --backtrack 1 --reason "Stage 3 falsified: <具体反例与 RunID>" --append-failure
     ```
3. **过 Stage 3 门禁**：
   ```bash
   python3 "<research_loop_dir>/scripts/gate_check.py" --root . --stage 3 --advance
   ```

---

## Stage 4：证据链审计与可复现锁盘

### 目的
彻底消灭“合理但无证据支撑的伪成功（Plausible Unsupported Success）”，确保即将写入论文/报告的每一个关键结论和数值都能一键溯源到磁盘上的原始日志。

### 执行流程
1. **构建 `.research/CLAIM_LEDGER.json`**：
   - 列出所有准备写入正文/主表/摘要的核心论点（`CLM-01`, `CLM-02`, ...）。
   - 每条论点必须绑定真实的 `evidence_files`（原始日志文件相对路径）与 `expected_patterns`（日志中真实出现的指标数值或精确片段）。
2. **运行确定性自动审计脚本**：
   ```bash
   python3 "<research_loop_dir>/scripts/audit_claims.py" --root .
   ```
   - 任何一条匹配失败或文件缺失，立即核查是笔误还是未重跑——若日志与宣称不符，立刻回退 Stage 2/3 补测，**绝不修改日志凑通过**。
3. **冻结复现脚本并过 Stage 4 门禁**：
   - 确认出图脚本、随机种子与评测命令可一键复现，运行：
     ```bash
     python3 "<research_loop_dir>/scripts/gate_check.py" --root . --stage 4 --advance
     ```
