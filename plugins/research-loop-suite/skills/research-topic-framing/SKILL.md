---
name: research-topic-framing
description: 科研闭环 Stage 0 子技能：选题与问题定义。用于将宽泛研究方向收敛为清晰、有新颖性、可证伪的 Research Question、核心假设、主指标、No-Go 失败判据与算力预算，并产出 .research/PROBLEM_SPEC.md。
---

# Stage 0：选题与问题定义（Topic & Problem Framing）

## 本阶段目的
锁定一个**有明确信息增量、可被实验证伪、且与当前算力/数据预算匹配**的真问题，避免在伪问题、概念炒作或已被做透的方向上空耗算力。

---

## 多轮迭代流程

1. **读旧忆（若存在）**：
   - 先读 `.research/RESEARCH_WIKI.md`（是否有上一轮 Limitations 孵化的候选方向）与 `.research/FAILED_EXPERIMENTS.md`（避免重复踩坑），以及 `.research/PRESET_RULES.md`。
2. **痛点扫描与问题拆解（Round 1）**：
   - 如果信息不足（PI 共创模式），向用户一次性提出 3~5 个高杠杆问题：
     1. 核心想解决的瓶颈/现象是什么？
     2. 手头可用的基座模型、数据集、框架与算力/时间上限是多少？
     3. 当前领域最强的 2~3 个代表基线是什么？
     4. 什么样的结果算“明确失败、值得立刻止损”？
3. **新颖性查重与批判式收窄（Round 2+）**：
   - 主动扮演挑剔的审稿人反问自己：
     - 这个问题是不是把“工程调参技巧”包装成了科研问题？
     - 假设是否**可证伪**（如果无论实验结果好坏都能自圆其说，说明假设不合格）？
     - 评测指标是否有漏洞（例如只看训练集不看 OOD，或只看单域不看多域帕累托）？
   - 若上述任一项不达标，继续收窄或重塑 RQ，直至无明显逻辑漏洞。
4. **落盘 `.research/PROBLEM_SPEC.md` 与 `BENCHMARK_SPEC.md` 草案**：
   - 填满 `PROBLEM_SPEC.md` 全部必填章节，清理所有 `TODO:` 占位符：
     - `Research Question`
     - `Falsifiable Hypotheses`（2~3 条可证伪假设）
     - `Novelty & Literature Gap`
     - `Primary Metrics`（主指标 + 护栏指标 + 固定评测口径）
     - `No-Go / Failure Criteria`（硬退出标准）
     - `Compute & Data Budget`
   - 同步在 `notes/literature/survey_summary.md` 与 `notes/ideas/` 沉淀调研卡片和灵感草案，并起草 `.research/BENCHMARK_SPEC.md`（三层基准矩阵与评判标准，须在 Stage 1 结束前锁死）。

---

## 准出门禁（要达到的效果）

完成 `.research/PROBLEM_SPEC.md` 后，在 PI 共创模式下先向用户展示核心 RQ、假设与 No-Go 条件等待确认；确认后运行（`<research_loop_dir>` 为本 `SKILL.md` 同级的 `../research-loop` 绝对路径）：

```bash
python3 "<research_loop_dir>/scripts/gate_check.py" --root . --stage 0 --advance
```

仅当脚本返回 `PASS`（退出码 `0`）时，才允许进入 **Stage 1（方法设计与 Pilot 冒烟）**。
