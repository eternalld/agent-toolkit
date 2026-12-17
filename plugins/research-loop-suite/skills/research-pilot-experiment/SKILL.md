---
name: research-pilot-experiment
description: 科研闭环 Stage 1 与 Stage 2 子技能：低成本 Pilot 冒烟验证（Fail Fast）与工程化全量主实验。用于搭建确定性数值/接口探针、跑通极简基线对比、决定 Go/No-Go，以及登记可复现实验台账 .research/EXPERIMENT_LEDGER.md。
---

# Stage 1 & Stage 2：Pilot 冒烟验证与全量主实验

执行前务必先读 `.research/PROBLEM_SPEC.md`、`.research/PRESET_RULES.md` 和 `.research/FAILED_EXPERIMENTS.md`。

---

## Stage 1：方法设计与 Pilot 冒烟（Fail Fast）

### 目的
用 **1% 数据 / 极简模型 / 50~100 步短跑**，尽早验证“技术链路无静默 Bug + 核心机制存在可复现正向信号”。如果方向不对，在烧大算力前果断止损。

### 多轮迭代流程
1. **先立确定性探针（Oracle），再写主代码**：
   - 常规科研：验证数据读取、标签对齐、梯度/输出无 NaN、评估脚本确定性可复现。
   - 若预设为 `mopd`：强制先跑 **Tokenizer & Logprob 对齐探针**（比对 Teacher / Student Rollout / Student Trainer 的逐 token ID 与 `logprob` 误差）与 **64 样本短步数闭环冒烟**。
   - 若预设为 `harness-rsi`：强制先验证 **沙箱隔离、轨迹完整落盘与 OOD 目录物理不可见**。
2. **极简基线 vs 候选方法小规模对照**：
   - 保持相同随机种子、相同数据切片与相同评测脚本，把原始终端输出保存到真实日志文件（如 `logs/pilot_*.log`）。
3. **多轮诊断与 Go / No-Go 决策**：
   - 若属于实现 Bug / 接口错位：在 Stage 1 内修补后重跑 Pilot。
   - 若实现确认无误、多轮探针依然无正向信号或触发 `PROBLEM_SPEC.md` 的 No-Go 条件：
     - 将 `.research/PILOT_REPORT.md` 标为 `Decision: NO-GO`；
     - **严禁硬闯 Stage 2**，立即运行回退命令并沉淀教训：
       ```bash
       python3 "../research-loop/scripts/gate_check.py" --root . --backtrack 0 --reason "Pilot NO-GO: <具体信号与日志路径>" --append-failure
       ```
4. **落盘 `.research/PILOT_REPORT.md` 并过门禁**：
   - 填清 `Decision: GO`、真实存在的 `Evidence Log Paths`、对照表与诊断结论，运行：
     ```bash
     python3 "../research-loop/scripts/gate_check.py" --root . --stage 1 --advance
     ```

---

## Stage 2：系统实现与全量主实验

### 目的
把 Pilot 原型升级为**公平、稳定、可复现**的完整实验体系，拿到过硬的主性能结果，且不污染只读评测区。

### 多轮迭代流程
1. **锁死实验纪律**：
   - 固定随机种子、明确配置文件、锁定只读评测目录（`eval/` 等，严禁修改）。
   - 多路候选架构/超参并行探索时，使用独立分支/工作目录隔离，避免覆盖中间产物。
2. **跑强基线 + 主方法全量实验**：
   - 监控关键异常信号（训练崩溃、KL 爆炸、熵塌陷、域间梯度支配、Harness Token/步数失控）。
   - 遇到难缠的单点系统/数值 Bug 时：在 AGY 环境建议抽离最小复现现场用 `/boost` 攻克；在 Codex 环境切独立最小复现脚本逐层定位，切忌盲目改参掩盖根因。
   - 任何中途跑崩或无收益的变体，如实记入 `.research/FAILED_EXPERIMENTS.md`。
3. **逐条登记 `.research/EXPERIMENT_LEDGER.md`**：
   - 至少登记 1 条 `Role=baseline` 和 1 条 `Role=main`，每行必须包含真实存在的 `LogPath`、精确的 Git `Commit`、固定 `Seed` 与主指标。
4. **过 Stage 2 门禁**：
   ```bash
   python3 "../research-loop/scripts/gate_check.py" --root . --stage 2 --advance
   ```
   *(门禁脚本会自动核验每条日志真实存在，且只读评测路径在 git 中未被篡改。)*
