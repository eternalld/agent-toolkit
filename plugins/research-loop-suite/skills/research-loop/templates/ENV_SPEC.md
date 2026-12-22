# Execution Environment & Multi-Machine Sync Spec (Stage 1 Lock)

> 规则：本文件作为**多执行环境总索引**，在进入 Stage 2 前必须锁死（无 `TODO`）。各套训练/评测/沙箱环境的依赖锁、补丁与自检脚本独立存放在 `envs/<env>/`（含 `env.toml` + `doctor.py`），与只读 `eval/` 解耦。

## 1. Environment Registry

| EnvID | Role | Dir | Compute / Sandbox | Core Stack & Lock | Health Check |
| :--- | :--- | :--- | :--- | :--- | :--- |
| TODO_TRAIN | train | `envs/train/` | TODO: GPU / CUDA | TODO: `uv.lock` / `pixi.toml` / patches | `python3 envs/train/doctor.py` |
| TODO_EVAL | eval_sandbox | `envs/eval_sandbox/` | TODO: `bwrap` / container | TODO: verifier deps | `python3 envs/eval_sandbox/doctor.py` |

## 2. Determinism & Run Isolation
- **Fixed Seeds**: TODO（如 `seeds: [42, 137, 2026]`）
- **Run Directory Convention**: 每次运行独占 `runs/<YYYYMMDD>_s<stage>_<RunID>/`，自动保存 `config.yaml`、`git_commit.txt`、`stdout.log`、`metrics.jsonl`。
- **Large Artifacts Storage**: `runs/`、`data/`、模型权重（`checkpoints/`）存放在 GPU 机本地大盘/共享存储并 `.gitignore`。

## 3. Multi-Machine Lightweight Sync Protocol
- **Git-Tracked Truth**: `.research/`、`notes/`、`envs/`、`eval/`、`src/`、`configs/`、`scripts/`、`results/`（含 `results/logs/<RunID>/` 与 `results/aggregated/`）通过 Git 在 Mac 与 Linux 服务器间同步。
- **Evidence Promotion**: 关键实验完成后运行 `sync_evidence.py --root . --run-dir runs/<dir> --run-id <RunID>` 归档轻量证据包并 `git push`，Mac 端拉取后即可直接运行 `audit_claims.py` 与跨模型盲审。
