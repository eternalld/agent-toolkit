#!/usr/bin/env python3
"""Initialize a .research/ closed-loop state directory and optional multi-machine repo scaffold."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

STAGE_NAMES = {
    0: "Stage 0: Topic & Problem Framing",
    1: "Stage 1: Method Design & Pilot Verification",
    2: "Stage 2: Engineering & Main Experiments",
    3: "Stage 3: Adversarial Critique & Ablation",
    4: "Stage 4: Claim-to-Log Audit & Freeze",
    5: "Stage 5: Writing, Review & Rebuttal",
    6: "Stage 6: Knowledge Distillation & Next-Cycle Trigger",
}

PRESET_READONLY_DEFAULTS = {
    "general": ["eval", "data/raw"],
    "mopd": ["eval", "data/raw"],
    "harness-rsi": ["eval", "eval/ood_heldout"],
}

TEMPLATE_FILES = [
    "PROBLEM_SPEC.md",
    "BENCHMARK_SPEC.md",
    "ENV_SPEC.md",
    "PILOT_REPORT.md",
    "EXPERIMENT_LEDGER.md",
    "CRITIQUE_LOG.md",
    "CLAIM_LEDGER.json",
    "PAPER_STATUS.md",
    "FAILED_EXPERIMENTS.md",
    "RESEARCH_WIKI.md",
]

SCAFFOLD_DIRS = [
    "notes/literature/papers",
    "notes/ideas",
    "notes/decisions",
    "envs",
    "data/raw",
    "data/processed",
    "eval/benchmarks",
    "eval/ood_heldout",
    "src",
    "configs",
    "scripts",
    "scratch",
    "runs",
    "results/tables",
    "results/figures",
    "results/logs",
    "results/aggregated",
    "results/case_studies",
    "results/paper",
]

GITIGNORE_CONTENT = """# === Heavy artifacts (stay on GPU server / local disk; never commit to Git) ===
runs/
data/
scratch/
*.ckpt
*.pt
*.pth
*.bin
*.safetensors
*.onnx
*.parquet
*.arrow
*.tar
*.tar.gz
*.zip
wandb/
mlruns/
tensorboard/

# === Python / OS / LaTeX build noise ===
__pycache__/
*.py[cod]
.venv/
.pytest_cache/
.DS_Store
results/paper/*.aux
results/paper/*.fdb_latexmk
results/paper/*.fls
results/paper/*.out
results/paper/*.synctex.gz
"""

PROJECT_AGENTS_MD = """# Research Project Rules (AGENTS.md)

1. **State-First**: Before editing code or running experiments, read `.research/STATE.json`, `.research/PRESET_RULES.md`, and `.research/FAILED_EXPERIMENTS.md`.
2. **Read-Only Eval Guardrail**: NEVER modify `eval/`, `eval/ood_heldout/`, or `data/raw/` to make metrics look better. Each benchmark lives in its own `eval/benchmarks/<bench>/` folder (`spec.toml`, optional `data.sha256`, `eval.py`, `test_oracle.py`).
3. **Decoupled Environments**: Keep runtime/sandbox environments under `envs/<env>/` (`env.toml`, lock/patch files, `doctor.py`), separate from read-only `eval/`. Run `doctor.py` before large GPU jobs.
4. **Immutable Runs & Light Sync**: Keep heavy artifacts in `runs/` and `data/` (git-ignored). Promote lightweight evidence via `sync_evidence.py` into `results/logs/<RunID>/`, keep aggregated metrics in `results/aggregated/`, and register runs in `.research/EXPERIMENT_LEDGER.md`.
5. **Hard Gate Discipline**: Advance or backtrack stages only via `gate_check.py`, and verify all quantitative claims via `audit_claims.py`.
"""

SURVEY_SUMMARY_MD = """# Literature & Baseline Survey Summary

| Paper / System | Core Idea | Benchmarks Used | Key Limitation | Relevance to Our RQ |
| :--- | :--- | :--- | :--- | :--- |
| Example-2026 | ... | ... | ... | ... |
"""

IDEA_TEMPLATE_MD = """# Idea 001: Initial Hypothesis Draft

- **Status**: DRAFT *(DRAFT | TESTING | VALIDATED | FALSIFIED)*
- **Stage**: Stage 0
- **Core Intuition**: Record the key idea, math intuition, or mechanism sketch here.
- **Expected Signal**: What concrete pilot signal would validate or falsify this idea?
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def scaffold_repository(root: Path, force: bool = False) -> tuple[list[str], list[str]]:
    created: list[str] = []
    skipped: list[str] = []

    for rel in SCAFFOLD_DIRS:
        d = root / rel
        d.mkdir(parents=True, exist_ok=True)
        # Keep tracked empty directories visible in git (skip git-ignored heavy dirs)
        if not rel.startswith(("runs", "data", "scratch")):
            keep = d / ".gitkeep"
            if not any(d.iterdir()):
                keep.write_text("", encoding="utf-8")
                created.append(f"{rel}/.gitkeep")

    scaffold_files = [
        (".gitignore", GITIGNORE_CONTENT),
        ("AGENTS.md", PROJECT_AGENTS_MD),
        ("notes/literature/survey_summary.md", SURVEY_SUMMARY_MD),
        ("notes/ideas/001_initial_idea.md", IDEA_TEMPLATE_MD),
    ]
    for rel_path, content in scaffold_files:
        dst = root / rel_path
        if not force and dst.exists():
            skipped.append(rel_path)
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(content, encoding="utf-8")
        created.append(rel_path)

    return created, skipped


def init_research(
    root: Path,
    title: str | None = None,
    preset: str = "general",
    readonly_paths: list[str] | None = None,
    scaffold_repo: bool = False,
    force: bool = False,
) -> dict:
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    research_dir = root / ".research"
    research_dir.mkdir(parents=True, exist_ok=True)

    templates_dir = Path(__file__).resolve().parent.parent / "templates"
    preset_file = templates_dir / "presets" / f"{preset}.md"
    if not preset_file.is_file():
        raise FileNotFoundError(f"Unknown preset '{preset}': {preset_file} not found")

    topic_title = title.strip() if title and title.strip() else root.name
    ro_paths = readonly_paths if readonly_paths is not None else list(PRESET_READONLY_DEFAULTS.get(preset, ["eval"]))

    created: list[str] = []
    skipped: list[str] = []
    now = utc_now()

    state_path = research_dir / "STATE.json"
    if force or not state_path.exists():
        state = {
            "schema_version": 1,
            "topic_title": topic_title,
            "preset": preset,
            "cycle": 1,
            "stage": 0,
            "stage_name": STAGE_NAMES[0],
            "round": 1,
            "status": "in_progress",
            "readonly_paths": ro_paths,
            "created_at": now,
            "updated_at": now,
            "history": [
                {
                    "timestamp": now,
                    "action": "init",
                    "cycle": 1,
                    "stage": 0,
                    "note": f"Initialized research loop (preset={preset}, scaffold_repo={scaffold_repo})",
                }
            ],
        }
        state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        created.append(".research/STATE.json")
    else:
        skipped.append(".research/STATE.json")

    for name in TEMPLATE_FILES:
        src = templates_dir / name
        dst = research_dir / name
        if not force and dst.exists():
            skipped.append(f".research/{name}")
            continue
        content = src.read_text(encoding="utf-8")
        content = content.replace("{{PRESET}}", preset).replace("{{CYCLE}}", "1")
        if name == "PROBLEM_SPEC.md" and title and title.strip():
            content = content.replace("TODO: 课题名称", topic_title)
        dst.write_text(content, encoding="utf-8")
        created.append(f".research/{name}")

    preset_dst = research_dir / "PRESET_RULES.md"
    if force or not preset_dst.exists():
        preset_dst.write_text(preset_file.read_text(encoding="utf-8"), encoding="utf-8")
        created.append(".research/PRESET_RULES.md")
    else:
        skipped.append(".research/PRESET_RULES.md")

    if scaffold_repo:
        sc_created, sc_skipped = scaffold_repository(root, force=force)
        created.extend(sc_created)
        skipped.extend(sc_skipped)

    return {
        "root": str(root),
        "research_dir": str(research_dir),
        "preset": preset,
        "topic_title": topic_title,
        "scaffold_repo": scaffold_repo,
        "created": created,
        "skipped": skipped,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Initialize .research/ closed-loop state directory.")
    parser.add_argument("--root", default=".", help="Target research project root directory (default: .)")
    parser.add_argument("--title", default=None, help="Topic title (defaults to directory name)")
    parser.add_argument(
        "--preset",
        choices=["general", "mopd", "harness-rsi"],
        default="general",
        help="Domain preset rules to inject (default: general)",
    )
    parser.add_argument(
        "--readonly-paths",
        default=None,
        help="Comma-separated read-only paths guarded in Stage 2 (e.g. eval,data/raw)",
    )
    parser.add_argument(
        "--scaffold-repo",
        action="store_true",
        help="Also scaffold multi-machine lightweight-sync repo dirs (notes/, eval/, runs/, results/, AGENTS.md, .gitignore)",
    )
    parser.add_argument("--force", action="store_true", help="Overwrite existing template files")
    parser.add_argument("--json", action="store_true", help="Output result as JSON")
    args = parser.parse_args(argv)

    ro = None
    if args.readonly_paths is not None:
        ro = [p.strip() for p in args.readonly_paths.split(",") if p.strip()]

    result = init_research(
        root=Path(args.root),
        title=args.title,
        preset=args.preset,
        readonly_paths=ro,
        scaffold_repo=args.scaffold_repo,
        force=args.force,
    )

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(
            f"[research-loop] Initialized at {result['research_dir']} "
            f"(preset={result['preset']}, scaffold_repo={result['scaffold_repo']})"
        )
        if result["created"]:
            print(f"  Created ({len(result['created'])}): {', '.join(result['created'])}")
        if result["skipped"]:
            print(f"  Skipped ({len(result['skipped'])}): {', '.join(result['skipped'])}")
        print("  Next step: fill .research/PROBLEM_SPEC.md (Stage 0) and verify with gate_check.py --stage 0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
