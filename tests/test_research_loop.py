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
        # 1. Init with mopd preset
        r = run_py("init_research.py", "--root", str(self.proj), "--title", "DN-MOPD Small LM", "--preset", "mopd")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue((self.proj / ".research" / "STATE.json").is_file())
        self.assertIn("Tokenizer & Logprob Alignment", (self.proj / ".research" / "PRESET_RULES.md").read_text("utf-8"))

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

        # Advance 0 -> 1 again, then pass Stage 1 with GO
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
        r = run_py("gate_check.py", "--root", str(self.proj), "--advance")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

        # 4. Stage 2: real logs + read-only eval tampering detection
        (self.proj / "logs" / "base_full.log").write_text("MATH-500: 61.4\nHumanEval+: 55.0\nIFBench: 72.1\n", encoding="utf-8")
        (self.proj / "logs" / "main_full.log").write_text("MATH-500: 64.9\nHumanEval+: 58.6\nIFBench: 72.0\n", encoding="utf-8")
        (self.proj / ".research" / "EXPERIMENT_LEDGER.md").write_text(
            """# Experiment Ledger (Stage 2)

| RunID | Role | Method | Commit | Seed | PrimaryMetric | LogPath | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| RUN_BASE_01 | baseline | Standard MOPD | abc1234 | 42 | 62.83 | logs/base_full.log | baseline |
| RUN_MAIN_01 | main | DN-MOPD | def5678 | 42 | 65.17 | logs/main_full.log | main |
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
                            "evidence_files": ["logs/main_full.log"],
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
                            "evidence_files": ["logs/base_full.log", "logs/main_full.log"],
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
