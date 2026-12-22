---
name: training-monitor
description: P1 训练工程子技能：训练监控与异常止损。负责无头会话守护、GPU 功率与步数真实递增看门狗、框架无关指标解析与声明式缩放变换、分领域/RL 健康巡检、安全清理止损动作与失败留痕。
---

# P1 · `training-monitor`（训练监控与止损）

训练跑起来后，用**低成本自动化巡检 + 明确早停红线**守住算力，既不盲目死等假死任务，也不被框架监控指标的统计怪癖误导。

---

## 监控与止损规程

1. **无头守护与日志持久化**
   - 长时间作业一律在无头会话（`tmux` / `slurm` / 守护进程）中运行，stdout/stderr 实时持久化到目标运行日志目录，避免终端断连误杀任务。
2. **功率 + 步数双维度看门狗（破除“假 100% 利用率”）**
   - 分布式死锁或通信卡死时 `nvidia-smi` 仍可能显示 100% 利用率；必须同时监控 **GPU 功率（W）** 与 **`global_step` 真实递增时间间隔**。
   - 触发疑似卡死先采栈留证（如 `py-spy dump --native` 或堆栈转储），再决定终止。
3. **框架无关指标解析 + 声明式指标变换**
   - 通过 `parse_metrics.py` 读取 `regex` 或 `jsonl` 日志，并由 Profile 的 `[monitoring.metric_transforms]` 自动做口径换算（例如 `verl` 3D Top-16 下 `pg_clipfrac` 乘 `0.0625` 还原真实裁剪比例），避免监控脚本硬编码框架细节。
4. **核心健康指标与范式盲区**
   - **通用**：Loss、Grad Norm、学习率、生成长度与截断率、Host RAM、`/dev/shm` 与检查点磁盘余量（配合 `save_total_limit` 防撑爆）。
   - **RL / GRPO**：拆开看格式分与正确性得分、监控零优势组占比、熵塌陷、KL 散度与 Rollout–Trainer 权重同步漂移。
   - **多域蒸馏（MOPD）**：盯分领域 `token_share`、`loss_weight`、`reward_abs_mean` 与刷新开关值，防某域梯度淹没或权值爆炸。
5. **标准止损与安全清理动作**
   - 触发 Blocker 级异常或不可恢复发散时：① 先保留完整日志尾段与异常快照；② 使用精准作业标识（避免通配符误杀 SSH 会话或同机无关进程）清理全部相关节点进程；③ 若为科研课题，将根因与日志路径记录到失败登记簿（如 `FAILED_EXPERIMENTS.md`）并更新 `ops_manifest.json`。
6. **汇报三要素**
   - 每次巡检汇报固定包含：① 精确进度与关键指标表；② 实测曲线与预期是否一致；③ 若异常，具体的排查或参数分叉方案。

---

## 执行命令

```bash
python3 "<ops_dir>/scripts/parse_metrics.py" \
  --log "<train_log>" \
  --profile "<profile_path>" \
  --last-step-age-min 5 \
  --gpu-power-w 380 \
  --json
```
