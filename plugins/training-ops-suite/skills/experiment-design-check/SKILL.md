---
name: experiment-design-check
description: P0 训练工程子技能：实验设计核对。在启动训练或复现前，按 lite/standard/strict 档位校验实验契约卡（目标/假设、基线与单变量消融、精度与算子锁、拓扑数学不变量、全链路含评测预算、Go/No-Go 判据）并强制确认重型实验总目录归属。
---

# P0 · `experiment-design-check`（实验设计核对）

开跑任何训练、消融或论文复现前，先把实验设计收敛为一份**机器可校验、无隐蔽硬编码**的契约卡，避免烧完几小时卡才发现超参、拓扑或目录归属有硬伤。

---

## 核对清单（Schema 驱动，不限配置后缀）

1. **核心科学契约**
   - 明确阶段定位（SFT / RL / 蒸馏 / 评测）、可证伪假设、成功门槛（Go）与止损线（No-Go）。
   - 明确下界基线、可选参考上界与**单变量消融矩阵**（对照实验组尽量保持同题序、同种子、同批次切分）。
2. **目录归属显式审批门禁（硬红线）**
   - 清晰拆分 `paths.repo_root`（代码/配置/轻结论）、`paths.heavy_root`（检查点/轨迹/大日志）、`paths.results_root`（轻量证据）、`paths.readonly_eval`（只读评测）与 `paths.local_cache_root`（节点本地盘缓存）。
   - **严禁未经用户明确同意私自新建 `paths.heavy_root` 实验总目录**；确认后将 `paths.heavy_root_approved = true` 写入契约卡再继续。
3. **数值精度与算子配方锁**
   - 明确初始化模型路径/Revision、`precision`（`bf16`/`fp8`/`fp16`）、`attention_impl`、`compile_mode`（`eager`/`torch_compile`）、`grad_clip`、`stop_token_ids` 与 `save_contents` / `save_total_limit`。
4. **全链路算力与磁盘预算（含正式评测）**
   - 同时估算训练与**正式评测**（如大采样次数 × 长输出轨迹）的时间与落盘体积，不漏算评测与合并检查点所需临时空间。
5. **按范式 Profile 动态开启的拓扑不变量**（由 `[checks]` 布尔项控制，零范式名硬编码）
   - `require_dp_divisibility`：`global_batch_size` 与 `mini_batch_size` 必须整除 `dp_size`，且 `global_batch_size % mini_batch_size == 0`。
   - `require_off_policy_inner_updates`：满足 `global_batch_size * n_responses > mini_batch_size` 或 `ppo_epochs > 1`（否则离策略刷新类算法如 M4 静默不触发）。
   - `require_explicit_domain_teacher_map`：使用显式 `domain -> teacher_path` 字典映射，禁止依赖位置顺序以防静默错路由。
   - `require_all_teachers_param_offload`：全部教师（含主教师 Teacher 0）显式声明 offload 与 tokenizer 一致性。

---

## 执行命令

`<ops_dir>` 为同级 `../training-ops` 目录（AGY 插件与 Codex 平铺目录均可解析）：

```bash
python3 "<ops_dir>/scripts/validate_card.py" \
  --card "<card_path>" \
  --profile "<ops_dir>/templates/profiles/generic.toml" \
  --profile "<project_or_paradigm_profile>" \
  --json
```

仅当返回 `passed: true`（无未豁免 Blocker）后，方可进入 `data-and-eval-audit` 与 `cluster-and-smoke-test`。
