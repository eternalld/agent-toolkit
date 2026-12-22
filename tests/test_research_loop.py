#!/usr/bin/env python3
"""End-to-end automated tests for research-loop-suite scripts and gates."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "plugins" / "research-loop-suite" / "skills" / "research-loop" / "scripts"


def run_py(script_name: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / script_name), *args],
        capture_output=True,
        text=True,
        check=False,
    )


class TestResearchLoopSuite(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.proj = Path(self._tmp.name) / "demo_mopd_project"
        self.proj.mkdir(parents=True, exist_ok=True)
        # Initialize git repo with a protected eval/ file to test read-only guard
        subprocess.run(["git", "init", "-q"], cwd=self.proj, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=self.proj, check=True)
        subprocess.run(["git", "config", "user.name", "Test User"], cwd=self.proj, check=True)
        (self.proj / "eval").mkdir()
        (self.proj / "eval" / "benchmark.py").write_text("assert True\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=self.proj, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=self.proj, check=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_full_closed_loop_with_backtrack_and_guards(self) -> None:
        # 1. Init with mopd preset + --scaffold-repo
        r = run_py(
            "init_research.py",
            "--root",
            str(self.proj),
            "--title",
            "DN-MOPD Small LM",
            "--preset",
            "mopd",
            "--scaffold-repo",
        )
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue((self.proj / ".research" / "STATE.json").is_file())
        self.assertTrue((self.proj / ".research" / "BENCHMARK_SPEC.md").is_file())
        self.assertTrue((self.proj / ".research" / "ENV_SPEC.md").is_file())
        self.assertTrue((self.proj / "AGENTS.md").is_file())
        self.assertTrue((self.proj / ".gitignore").is_file())
        self.assertTrue((self.proj / "notes" / "literature" / "survey_summary.md").is_file())
        self.assertTrue((self.proj / "eval" / "ood_heldout").is_dir())
        self.assertTrue((self.proj / "envs").is_dir())
        self.assertTrue((self.proj / "results" / "aggregated").is_dir())
        self.assertIn("Tokenizer & Logprob Alignment", (self.proj / ".research" / "PRESET_RULES.md").read_text("utf-8"))
        # Commit scaffolded files so eval/ starts clean in git
        subprocess.run(["git", "add", "."], cwd=self.proj, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "scaffold"], cwd=self.proj, check=True)

        # 2. Stage 0 gate MUST fail before filling PROBLEM_SPEC.md
        r = run_py("gate_check.py", "--root", str(self.proj), "--advance")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("TODO", r.stdout)

        # Fill Stage 0 PROBLEM_SPEC.md -> PASS & advance to Stage 1
        (self.proj / ".research" / "PROBLEM_SPEC.md").write_text(
            """# Problem Specification (Stage 0)
- **Topic Title**: DN-MOPD Small LM
- **Preset**: mopd
- **Cycle**: 1
- **Owner / PI**: Researcher

## Research Question
Can domain-normalized token-level advantage prevent instruction-following gradients from dominating math/code in 1.5B MOPD?

## Falsifiable Hypotheses
1. H1: Domain variance normalization improves math/code pass@1 by >=2.0 without degrading IFBench by >0.5.
2. H2: Removing normalization causes IF advantage variance to exceed math variance by >5x.

## Novelty & Literature Gap
Standard MOPD suffers from cross-domain dispersion imbalance during multi-teacher fusion.

## Primary Metrics
- Main Metric: Avg(MATH-500, HumanEval+, IFBench) under frozen `eval/benchmark.py`
- Guardrail Metrics: Output length ratio <= 1.2x, KL divergence <= 0.15

## No-Go / Failure Criteria
If 64-sample pilot shows logprob mismatch > 1e-3 or zero math/code signal after 100 steps, stop and backtrack to Stage 0.

## Compute & Data Budget
- Compute Budget: 8x H100 for 24h max
- Data & Environment: Frozen `eval/` and `data/raw/` read-only.
""",
            encoding="utf-8",
        )
        r = run_py("gate_check.py", "--root", str(self.proj), "--advance")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        state = json.loads((self.proj / ".research" / "STATE.json").read_text("utf-8"))
        self.assertEqual(state["stage"], 1)

        # 3. Test Stage 1 NO-GO & backtrack to Stage 0
        (self.proj / "logs").mkdir()
        (self.proj / "logs" / "pilot_v1.log").write_text("max_logprob_err=0.0004\nbaseline=41.2\ncandidate=40.8\n", encoding="utf-8")
        (self.proj / ".research" / "PILOT_REPORT.md").write_text(
            """# Pilot Verification Report (Stage 1)
- **Decision**: NO-GO
- **Pilot Date**: 2026-12-17
- **Evidence Log Paths**:
  - logs/pilot_v1.log

## Signal Diagnosis & Go / No-Go Rationale
Initial unweighted loss showed no positive gain on math slice.
""",
            encoding="utf-8",
        )
        r = run_py("gate_check.py", "--root", str(self.proj), "--advance")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("NO-GO", r.stdout)

        r = run_py(
            "gate_check.py",
            "--root",
            str(self.proj),
            "--backtrack",
            "0",
            "--reason",
            "Pilot v1 unweighted loss failed to beat baseline (logs/pilot_v1.log)",
            "--append-failure",
        )
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        state = json.loads((self.proj / ".research" / "STATE.json").read_text("utf-8"))
        self.assertEqual(state["stage"], 0)
        self.assertEqual(state["round"], 2)
        self.assertIn("Pilot v1 unweighted loss", (self.proj / ".research" / "FAILED_EXPERIMENTS.md").read_text("utf-8"))

        # Advance 0 -> 1 again, then verify Stage 1 blocks until BENCHMARK_SPEC & ENV_SPEC are locked
        self.assertEqual(run_py("gate_check.py", "--root", str(self.proj), "--advance").returncode, 0)
        (self.proj / "logs" / "pilot_v2.log").write_text("max_logprob_err=0.0003\nbaseline=41.2\ncandidate=44.6\n", encoding="utf-8")
        (self.proj / ".research" / "PILOT_REPORT.md").write_text(
            """# Pilot Verification Report (Stage 1)
- **Decision**: GO
- **Pilot Date**: 2026-12-17
- **Evidence Log Paths**:
  - logs/pilot_v2.log

## Signal Diagnosis & Go / No-Go Rationale
Domain-normalized advantage passed logprob alignment (3e-4) and improved pilot score from 41.2 to 44.6.
""",
            encoding="utf-8",
        )
        # Must fail while BENCHMARK_SPEC.md / ENV_SPEC.md still have TODO markers
        r_blocked = run_py("gate_check.py", "--root", str(self.proj), "--stage", "1")
        self.assertNotEqual(r_blocked.returncode, 0)
        self.assertIn("BENCHMARK_SPEC.md", r_blocked.stdout)

        # Lock BENCHMARK_SPEC.md & ENV_SPEC.md -> Stage 1 passes
        (self.proj / ".research" / "BENCHMARK_SPEC.md").write_text(
            """# Benchmark Selection & Evaluation Protocol
## 1. Benchmark Portfolio
- Primary: MATH-500, LiveCodeBench, IFEval
- Held-Out OOD: AIME25
- Guardrail: Avg response tokens <= 1.2x baseline
## 2. Judging Criteria
- Verifier: Deterministic unit tests + SymPy math grader
- Decoding: temperature=0.0, top_p=1.0, max_tokens=4096, avg@4
""",
            encoding="utf-8",
        )
        (self.proj / ".research" / "ENV_SPEC.md").write_text(
            """# Execution Environment & Multi-Machine Sync Spec
## 1. Hardware & Runtime Stack
- Compute Nodes: 8x H100 80GB (CUDA 12.4) + Local Mac
- Container: nvcr.io/nvidia/pytorch:25.02-py3 + uv.lock
- Frameworks: verl==0.4.0, vLLM==0.8.2 (max logprob diff < 1e-3)
## 2. Determinism & Multi-Machine Sync
- Seeds: [42, 137, 2026]; promote lightweight logs via sync_evidence.py to results/logs/<RunID>/
""",
            encoding="utf-8",
        )
        r = run_py("gate_check.py", "--root", str(self.proj), "--advance")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

        # 4. Stage 2: GPU heavy run -> sync_evidence.py -> Git-tracked results/logs/<RunID>/
        base_run = self.proj / "runs" / "20261217_s2_RUN_BASE_01"
        main_run = self.proj / "runs" / "20261217_s2_RUN_MAIN_01"
        (base_run / "checkpoints").mkdir(parents=True)
        (main_run / "checkpoints").mkdir(parents=True)
        (base_run / "stdout.log").write_text("MATH-500: 61.4\nHumanEval+: 55.0\nIFBench: 72.1\n", encoding="utf-8")
        (base_run / "config.yaml").write_text("seed: 42\nmethod: standard_mopd\n", encoding="utf-8")
        (base_run / "checkpoints" / "model.safetensors").write_bytes(b"0" * 4096)
        (main_run / "stdout.log").write_text("MATH-500: 64.9\nHumanEval+: 58.6\nIFBench: 72.0\n", encoding="utf-8")
        (main_run / "config.yaml").write_text("seed: 42\nmethod: dn_mopd\n", encoding="utf-8")
        (main_run / "huge.log").write_bytes(b"X" * (20 * 1024))  # 20KB, test --max-kb 10 guard
        (main_run / "checkpoints" / "model.safetensors").write_bytes(b"1" * 4096)

        r_sync_base = run_py("sync_evidence.py", "--root", str(self.proj), "--run-dir", str(base_run), "--run-id", "RUN_BASE_01")
        self.assertEqual(r_sync_base.returncode, 0, r_sync_base.stderr + r_sync_base.stdout)
        r_sync_main = run_py(
            "sync_evidence.py",
            "--root",
            str(self.proj),
            "--run-dir",
            str(main_run),
            "--run-id",
            "RUN_MAIN_01",
            "--max-kb",
            "10",
            "--json",
        )
        self.assertEqual(r_sync_main.returncode, 0, r_sync_main.stderr + r_sync_main.stdout)
        sync_payload = json.loads(r_sync_main.stdout)
        self.assertEqual(len(sync_payload["skipped_oversize"]), 1)
        self.assertFalse((self.proj / "results" / "logs" / "RUN_MAIN_01" / "checkpoints").exists())
        self.assertTrue((self.proj / "results" / "logs" / "RUN_MAIN_01" / "manifest.json").is_file())

        (self.proj / ".research" / "EXPERIMENT_LEDGER.md").write_text(
            """# Experiment Ledger (Stage 2)

| RunID | Role | Method | Commit | Seed | PrimaryMetric | LogPath | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| RUN_BASE_01 | baseline | Standard MOPD | abc1234 | 42 | 62.83 | results/logs/RUN_BASE_01/stdout.log | baseline |
| RUN_MAIN_01 | main | DN-MOPD | def5678 | 42 | 65.17 | results/logs/RUN_MAIN_01/stdout.log | main |
""",
            encoding="utf-8",
        )
        # Tamper eval/ -> Stage 2 MUST fail!
        (self.proj / "eval" / "benchmark.py").write_text("assert True # tampered\n", encoding="utf-8")
        r = run_py("gate_check.py", "--root", str(self.proj), "--stage", "2")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Read-only path modified", r.stdout)
        # Revert eval/ -> Stage 2 MUST pass & advance to Stage 3
        subprocess.run(["git", "checkout", "--", "eval/benchmark.py"], cwd=self.proj, check=True)
        r = run_py("gate_check.py", "--root", str(self.proj), "--advance")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

        # 5. Stage 3: open CRITICAL blocks gate; RESOLVED with RunID passes
        (self.proj / ".research" / "CRITIQUE_LOG.md").write_text(
            """# Adversarial Critique & Ablation Log (Stage 3)
## Round 1
- **Reviewer Context**: Codex external reviewer

### Issue C1
- **Severity**: CRITICAL
- **Status**: OPEN
- **Category**: ablation
- **Critique**: Missing ablation without variance clipping.
- **Action Plan**: Run ablation.
- **Evidence**: pending
- **Resolution**: pending
""",
            encoding="utf-8",
        )
        self.assertNotEqual(run_py("gate_check.py", "--root", str(self.proj), "--stage", "3").returncode, 0)

        (self.proj / "logs" / "ablation_noclip.log").write_text("MATH-500: 63.1\n", encoding="utf-8")
        (self.proj / ".research" / "CRITIQUE_LOG.md").write_text(
            """# Adversarial Critique & Ablation Log (Stage 3)
## Round 1
- **Reviewer Context**: Codex external reviewer

### Issue C1
- **Severity**: CRITICAL
- **Status**: RESOLVED
- **Category**: ablation
- **Critique**: Missing ablation without variance clipping.
- **Action Plan**: Ran ablation without clipping.
- **Evidence**: logs/ablation_noclip.log (vs RUN_MAIN_01)
- **Resolution**: Clipping contributes +1.8 on MATH-500.
""",
            encoding="utf-8",
        )
        r = run_py("gate_check.py", "--root", str(self.proj), "--advance")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

        # 6. Stage 4: audit_claims catches fabricated number, passes real number
        (self.proj / ".research" / "CLAIM_LEDGER.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "claims": [
                        {
                            "id": "CLM-01",
                            "claim": "DN-MOPD reaches 99.9 on MATH-500",
                            "run_id": "RUN_MAIN_01",
                            "evidence_files": ["results/logs/RUN_MAIN_01/stdout.log"],
                            "expected_patterns": ["MATH-500: 99.9"],
                            "regex": False,
                        }
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        self.assertNotEqual(run_py("gate_check.py", "--root", str(self.proj), "--stage", "4").returncode, 0)

        (self.proj / ".research" / "CLAIM_LEDGER.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "claims": [
                        {
                            "id": "CLM-01",
                            "claim": "DN-MOPD improves MATH-500 from 61.4 to 64.9 while preserving IFBench at 72.0",
                            "run_id": "RUN_MAIN_01",
                            "evidence_files": ["results/logs/RUN_BASE_01/stdout.log", "results/logs/RUN_MAIN_01/stdout.log"],
                            "expected_patterns": ["MATH-500: 61.4", "MATH-500: 64.9", "IFBench: 72.0"],
                            "regex": False,
                        }
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        r = run_py("gate_check.py", "--root", str(self.proj), "--advance")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

        # 7. Stage 5: deliverable + review rounds
        (self.proj / "report.md").write_text("# DN-MOPD Report\nMATH-500: 64.9\n", encoding="utf-8")
        (self.proj / ".research" / "PAPER_STATUS.md").write_text(
            """# Paper / Technical Report Status (Stage 5)
- **Deliverable Path**: report.md
- **Figures / Scripts Path**: scripts/plot.py
- **Review Rounds Completed**: 2
- **Rebuttal Status**: Simulated review resolved

## Review & Rebuttal Notes
Completed 2 simulated review rounds and verified all numbers against CLAIM_LEDGER.json.
""",
            encoding="utf-8",
        )
        r = run_py("gate_check.py", "--root", str(self.proj), "--advance")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

        # 8. Stage 6: wiki + failure registry -> wraps around to Cycle 2 Stage 0!
        (self.proj / ".research" / "RESEARCH_WIKI.md").write_text(
            """# Research Wiki

## Key Takeaways
Domain variance normalization prevents instruction-following gradients from drowning math/code in MOPD.

## Reusable Assets & Recipes
Logprob alignment probe + automated Claim-to-Log audit script.

## Limitations & Failure Boundaries
Evaluated up to 1.5B student models; long-horizon multi-turn tool trajectories remain untested.

## Next-Cycle Candidate Topics
1. Candidate RQ 1: Extending DN-MOPD to multi-turn agentic Harness RSI trajectories.
""",
            encoding="utf-8",
        )
        r = run_py("gate_check.py", "--root", str(self.proj), "--advance")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        final_state = json.loads((self.proj / ".research" / "STATE.json").read_text("utf-8"))
        self.assertEqual(final_state["stage"], 0)
        self.assertEqual(final_state["cycle"], 2)
        # Verify Cycle 1 artifacts were archived and Cycle 2 PROBLEM_SPEC was reset (blocks immediate re-advance)
        self.assertTrue((self.proj / ".research" / "archive" / "cycle_1" / "PROBLEM_SPEC.md").is_file())
        self.assertTrue((self.proj / ".research" / "archive" / "cycle_1" / "BENCHMARK_SPEC.md").is_file())
        self.assertTrue((self.proj / ".research" / "archive" / "cycle_1" / "ENV_SPEC.md").is_file())
        self.assertNotEqual(run_py("gate_check.py", "--root", str(self.proj), "--stage", "0").returncode, 0)

    def test_multi_benchmark_spec_toml_and_external_sha256_guard(self) -> None:
        import hashlib

        self.assertEqual(
            run_py("init_research.py", "--root", str(self.proj), "--preset", "mopd", "--scaffold-repo").returncode,
            0,
        )
        # Prepare Stage 1 artifacts
        (self.proj / "logs").mkdir(exist_ok=True)
        (self.proj / "logs" / "p.log").write_text("ok=1\n", encoding="utf-8")
        (self.proj / ".research" / "PILOT_REPORT.md").write_text(
            "# Pilot\n- **Decision**: GO\n- **Evidence Log Paths**:\n  - logs/p.log\n## Signal Diagnosis & Go / No-Go Rationale\nClear positive gain observed across pilot slice.\n",
            encoding="utf-8",
        )
        (self.proj / ".research" / "BENCHMARK_SPEC.md").write_text(
            "# Benchmarks\n| BenchmarkID | Tier | Dir |\n| aime | primary | eval/benchmarks/aime/ |\n",
            encoding="utf-8",
        )
        (self.proj / ".research" / "ENV_SPEC.md").write_text(
            "# Envs\n| EnvID | Role | Dir |\n| train | train | envs/train/ |\n",
            encoding="utf-8",
        )
        state = json.loads((self.proj / ".research" / "STATE.json").read_text("utf-8"))
        state["stage"] = 1
        (self.proj / ".research" / "STATE.json").write_text(json.dumps(state), encoding="utf-8")

        # Create external dataset outside repo root + benchmark subdir with spec.toml & data.sha256
        ext_dir = Path(self._tmp.name) / "shared_disk_dataset"
        ext_dir.mkdir()
        ext_file = ext_dir / "aime24.parquet"
        ext_file.write_bytes(b"original-eval-dataset-bytes")
        ext_hash = hashlib.sha256(ext_file.read_bytes()).hexdigest()

        bench_dir = self.proj / "eval" / "benchmarks" / "aime"
        bench_dir.mkdir(parents=True)
        (bench_dir / "spec.toml").write_text('id = "aime"\ntemperature = TODO\n', encoding="utf-8")
        # 1. Invalid TOML / TODO in spec.toml must block Stage 1
        r_bad = run_py("gate_check.py", "--root", str(self.proj), "--stage", "1")
        self.assertNotEqual(r_bad.returncode, 0)
        self.assertIn("spec.toml", r_bad.stdout)

        # 2. Valid spec.toml + data.sha256 (including an unmounted laptop absolute path) must pass Stage 1
        (bench_dir / "spec.toml").write_text(
            'id = "aime"\nenv_ref = "envs/eval_sandbox"\n[decoding]\ntemperature = 0.6\nn = 64\n',
            encoding="utf-8",
        )
        (bench_dir / "data.sha256").write_text(
            f"# External datasets\n{ext_hash}  {ext_file}\n"
            f"{'0' * 64}  /nonexistent/gpu_only/unmounted.parquet\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "add", "."], cwd=self.proj, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "lock bench"], cwd=self.proj, check=True)
        r_ok = run_py("gate_check.py", "--root", str(self.proj), "--advance")
        self.assertEqual(r_ok.returncode, 0, r_ok.stderr + r_ok.stdout)

        # 3. Prepare Stage 2 ledger, then tamper external dataset -> Stage 2 MUST fail!
        (self.proj / "results" / "logs" / "R1").mkdir(parents=True, exist_ok=True)
        (self.proj / "results" / "logs" / "R1" / "stdout.log").write_text("acc=0.5\n", encoding="utf-8")
        (self.proj / ".research" / "EXPERIMENT_LEDGER.md").write_text(
            "| RunID | Role | Method | Benchmark | Env | Commit | Seed | PrimaryMetric | LogPath | Notes |\n"
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |\n"
            "| B1 | baseline | Base | aime | train | aaa | 42 | 10.0 | results/logs/R1/stdout.log | b |\n"
            "| M1 | main | Main | aime | train | bbb | 42 | 15.0 | results/logs/R1/stdout.log | m |\n",
            encoding="utf-8",
        )
        self.assertEqual(run_py("gate_check.py", "--root", str(self.proj), "--stage", "2").returncode, 0)

        ext_file.write_bytes(b"tampered-eval-dataset-bytes")
        r_tamper = run_py("gate_check.py", "--root", str(self.proj), "--stage", "2")
        self.assertNotEqual(r_tamper.returncode, 0)
        self.assertIn("External data SHA-256 mismatch", r_tamper.stdout)

    def test_adversarial_gate_bypass_protections(self) -> None:
        # Init scaffolded project
        self.assertEqual(
            run_py("init_research.py", "--root", str(self.proj), "--preset", "mopd", "--scaffold-repo").returncode,
            0,
        )
        subprocess.run(["git", "add", "."], cwd=self.proj, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "init scaffold"], cwd=self.proj, check=True)

        # 1. Bare TODO / Chinese-paren TODO(...) must still block Stage 1
        (self.proj / "logs").mkdir()
        (self.proj / "logs" / "p.log").write_text("ok=1\n", encoding="utf-8")
        (self.proj / ".research" / "PILOT_REPORT.md").write_text(
            "# Pilot\n- **Decision**: GO\n- **Evidence Log Paths**:\n  - logs/p.log\n## Signal Diagnosis & Go / No-Go Rationale\nClear gain observed.\n",
            encoding="utf-8",
        )
        (self.proj / ".research" / "BENCHMARK_SPEC.md").write_text(
            "# Benchmark\n- temperature: TODO\n", encoding="utf-8"
        )
        (self.proj / ".research" / "ENV_SPEC.md").write_text(
            "# Env\n- Fixed Seeds: TODO（待填）\n", encoding="utf-8"
        )
        r = run_py("gate_check.py", "--root", str(self.proj), "--stage", "1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("BENCHMARK_SPEC.md", r.stdout)
        self.assertIn("ENV_SPEC.md", r.stdout)

        # 2. Deleting BENCHMARK_SPEC.md must NOT bypass Stage 1
        (self.proj / ".research" / "BENCHMARK_SPEC.md").unlink()
        r_missing = run_py("gate_check.py", "--root", str(self.proj), "--stage", "1")
        self.assertNotEqual(r_missing.returncode, 0)
        self.assertIn("Missing required Stage 1 lock file", r_missing.stdout)

        # 3. Self-referential CLAIM_LEDGER.json & out-of-root evidence MUST fail audit_claims.py
        (self.proj / ".research" / "CLAIM_LEDGER.json").write_text(
            json.dumps(
                {
                    "claims": [
                        {
                            "id": "CLM-CHEAT",
                            "claim": "Fake 99.9%",
                            "evidence_files": [".research/CLAIM_LEDGER.json"],
                            "expected_patterns": ["Fake 99.9%"],
                            "regex": False,
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        r_cheat = run_py("audit_claims.py", "--root", str(self.proj))
        self.assertNotEqual(r_cheat.returncode, 0)
        self.assertIn("cannot reference .research/", r_cheat.stdout)

        # 4. sync_evidence.py rejects run_id='.' and skips symlinks while recording relative source_run_dir
        run_dir = self.proj / "runs" / "r1"
        run_dir.mkdir(parents=True)
        (run_dir / "stdout.log").write_text("metric=1.0\n", encoding="utf-8")
        (run_dir / "leak.log").symlink_to("/etc/hosts")
        self.assertNotEqual(
            run_py("sync_evidence.py", "--root", str(self.proj), "--run-dir", str(run_dir), "--run-id", ".").returncode,
            0,
        )
        r_sync = run_py(
            "sync_evidence.py", "--root", str(self.proj), "--run-dir", str(run_dir), "--run-id", "R1", "--json"
        )
        self.assertEqual(r_sync.returncode, 0, r_sync.stderr + r_sync.stdout)
        payload = json.loads(r_sync.stdout)
        self.assertIn("leak.log", payload["skipped_symlinks"])
        manifest = json.loads((self.proj / "results" / "logs" / "R1" / "manifest.json").read_text("utf-8"))
        self.assertEqual(manifest["source_run_dir"], "runs/r1")

        # 5. Committed tamper in read-only eval/ MUST still be caught via Stage 1 SHA-256 snapshot
        state = json.loads((self.proj / ".research" / "STATE.json").read_text("utf-8"))
        state["stage"] = 1
        (self.proj / ".research" / "STATE.json").write_text(json.dumps(state), encoding="utf-8")
        (self.proj / ".research" / "BENCHMARK_SPEC.md").write_text(
            "# Benchmark\nPrimary: MATH-500, OOD: AIME25, Verifier: SymPy deterministic.\n", encoding="utf-8"
        )
        (self.proj / ".research" / "ENV_SPEC.md").write_text(
            "# Env\n8x H100 CUDA 12.4, uv.lock, seeds [42], sync_evidence.py enabled.\n", encoding="utf-8"
        )
        self.assertEqual(run_py("gate_check.py", "--root", str(self.proj), "--advance").returncode, 0)
        # Tamper eval/benchmark.py AND commit it (bypassing git status)
        (self.proj / "eval" / "benchmark.py").write_text("assert True # committed cheat\n", encoding="utf-8")
        subprocess.run(["git", "add", "eval/benchmark.py"], cwd=self.proj, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "cheat eval"], cwd=self.proj, check=True)
        (self.proj / ".research" / "EXPERIMENT_LEDGER.md").write_text(
            "| RunID | Role | Method | Commit | Seed | PrimaryMetric | LogPath | Notes |\n"
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |\n"
            "| B1 | baseline | Base | aaa | 42 | 1.0 | results/logs/R1/stdout.log | b |\n"
            "| M1 | main | Main | bbb | 42 | 2.0 | results/logs/R1/stdout.log | m |\n",
            encoding="utf-8",
        )
        r_tamper = run_py("gate_check.py", "--root", str(self.proj), "--stage", "2")
        self.assertNotEqual(r_tamper.returncode, 0)
        self.assertIn("SHA-256 mismatch", r_tamper.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
