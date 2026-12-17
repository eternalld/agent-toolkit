# Execution Environment & Multi-Machine Sync Spec (Stage 1 Lock)

> 规则：明确实验运行的软硬件环境、隔离方式与 Mac ↔ GPU 服务器轻量同步约定，确保任意机器可复现。

## 1. Hardware & Runtime Stack
- **Compute Nodes**: TODO: 如 `8x H100 80GB (CUDA 12.4)` / `Local Mac M3 Max`
- **Container / Env Isolation**: TODO: Docker 镜像 tag 或 `uv.lock` / `conda env export` 路径
- **Core Frameworks & Versions**:
  - Training / RL / Distillation: TODO（如 `verl==x.y.z` / `NeMo-RL` / `PyTorch 2.x`）
  - Inference / Rollout Engine: TODO（如 `vLLM==x.y.z` / `SGLang==x.y.z`，MOPD 须记录与 Trainer 的 logprob 对齐误差上限）
  - Agent Sandbox (if Harness RSI): TODO（如 Docker / Firecracker / 只读挂载卷、网络隔离、单任务超时与内存上限）

## 2. Determinism & Run Isolation
- **Fixed Seeds**: TODO（如 `seeds: [42, 137, 2026]`）
- **Run Directory Convention**: 每次运行独占 `runs/<YYYYMMDD>_s<stage>_<RunID>/`，自动保存 `config.yaml`、`git_commit.txt`、`stdout.log`、`metrics.jsonl`。
- **Large Artifacts Storage**: `runs/`、`data/`、模型权重（`checkpoints/`）存放在 GPU 机本地大盘/共享存储并 `.gitignore`。

## 3. Multi-Machine Lightweight Sync Protocol
- **Git-Tracked Truth**: `.research/`、`notes/`、`eval/`、`src/`、`configs/`、`scripts/`、`results/`（含 `results/logs/<RunID>/` 轻量证据包）通过 Git 在 Mac 与 Linux 服务器间同步。
- **Evidence Promotion**: 每次关键实验完成后，在 GPU 机运行 `sync_evidence.py --root . --run-dir runs/<dir> --run-id <RunID>`，仅把轻量日志/指标/配置和 SHA-256 清单归档到 `results/logs/<RunID>/` 再 `git push`，Mac 端拉取后即可直接运行 `audit_claims.py` 和跨模型盲审。
