---
name: cluster-and-smoke-test
description: P0 训练工程子技能：集群与冒烟测速。核查多机 GPU/内存/动态挂载点磁盘余量、工作树真实补丁生效、真实沙箱探针、跨节点缓存与非交互环境一致性，并执行 2–5 步微型冒烟实测真显存、稳态耗时、步内阶段占比与核心算法开关断言。
---

# P0 · `cluster-and-smoke-test`（集群与冒烟测速）

杜绝“假绿预检”与拍脑袋估算——在提交数小时全量训练前，用 3–5 分钟实测把集群、补丁、沙箱、显存、耗时与算法开关全部锁死。

---

## 核查清单（严防假绿）

1. **硬件、共存服务与动态磁盘余量**
   - 在实际工作节点核查 GPU 空闲数/显存、CPU 核数、可用内存、以及是否存在共存推理服务占卡或端口冲突。
   - 用 `statvfs` 针对**实际目标路径所在挂载点**检查剩余空间（绝不写死挂载名），确保满足 `estimated_total_disk_gb * disk_safety_margin_ratio`。
2. **代码、环境锁与“防假绿”双校验**
   - 记录 Git Commit、依赖版本（PyTorch/vLLM/CUDA/FlashAttn 等），验证模型权重与数据路径在**所有工作节点**均直接可读。
   - **工作树真实补丁校验**：绝不只算 `.patch` 文件哈希，必须执行 `git apply --reverse --check <patch>` 验证目标仓库工作树已真实应用补丁。
   - **真实沙箱执行探针**：绝不只跑 `--version`，必须通过 `--cmd` 实际跑通一条最小隔离样例（如命名空间 + 内存/CPU 限额）。
3. **多节点环境与本地缓存隔离**
   - 非交互远端环境核验 `ulimit -n`（文件句柄）、`ulimit -l`（RDMA memlock）、系统时钟同步与离线/代理变量。
   - 确保 `isolated_cache_env_vars` 中声明的 JIT 与临时目录（如 `TRITON_CACHE_DIR`、`TORCHINDUCTOR_CACHE_DIR`、`VLLM_CACHE_ROOT`、`RAY_TMPDIR`）**按节点隔离在本地高速盘**，避免多机争抢共享盘锁。
   - 跨机单作业时核查启动脚本未锁死单机、验证通信链路未退化到 Socket 且无不兼容 NCCL 预加载。
4. **2–5 步微型冒烟 + 稳态反算**
   - 落盘并核对框架**实际生效配置（Effective Config）**，防止 CLI/Hydra 语法漏加前缀导致参数静默回退默认值。
   - 跑通 2–5 步真实训练，跳过 Step 1 预热后记录**稳态单步秒数、峰值显存、GPU 功率（W）、Host RAM 与 `/dev/shm`**，反算全量墙钟时间并据此锁定正式步数。
   - 拆解步内阶段耗时（生成 / 教师打分 / 规则奖励 / 反传更新），拦截不必要回调（如纯蒸馏误留高耗时规则沙箱）。
   - 校验 Profile 中声明的关键断言（如零 NaN/Inf、教师蒸馏信号量级、关键开关日志值、师生词表/Logprob 对齐误差）。

---

## 执行命令

```bash
# 1. 目标路径动态挂载点余量检查
python3 "<ops_dir>/scripts/check_cluster_smoke.py" disk \
  --path "<heavy_root>" --path "<repo_root>" --profile "<profile_path>" --json

# 2. 工作树真实补丁逆向校验（防假绿）
python3 "<ops_dir>/scripts/check_cluster_smoke.py" patch \
  --repo "<upstream_repo>" --patch "<patch_file>" --json

# 3. 真实沙箱或对齐探针命令执行
python3 "<ops_dir>/scripts/check_cluster_smoke.py" probe \
  --cmd "<minimal_real_probe_command>" --timeout 30 --json

# 4. 冒烟日志校验（步数、零 NaN、断言、跳过首步稳态耗时外推）
python3 "<ops_dir>/scripts/check_cluster_smoke.py" smoke-log \
  --log "<smoke_log>" --profile "<profile_path>" --total-steps 80 --json
```
