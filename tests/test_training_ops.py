import builtins
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

SCRIPTS = (Path(__file__).resolve().parents[1] /
           "plugins/training-ops-suite/skills/training-ops/scripts")
sys.path.insert(0, str(SCRIPTS))


class TrainingOpsTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write(self, name, content):
        path = self.root / name
        path.write_text(content, encoding="utf-8")
        return path

    def config(self, name, config):
        return self.write(name, json.dumps(config))

    def cli(self, script, *args, passes=True):
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / f"{script}.py"), *map(str, args), "--json"],
            cwd=self.root, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode == 0, passes, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def test_config_formats_and_precedence(self):
        from config_loader import deep_merge, load_config, load_merged_config

        base = self.write("base.toml", "[values]\nbase = 1\npriority = 0\n")
        explicit = self.config("profile.json", {"values": {"priority": 1, "order": [1]}})
        self.config("local.settings", {"values": {"priority": 2, "order": [2]}})
        card = self.write("experiment", '[meta]\nprofile_paths = ["local.settings"]\n'
                          '[values]\npriority = 3\n')
        merged = load_merged_config(card, [explicit], base)
        self.assertEqual(merged["values"], {"base": 1, "priority": 3, "order": [2]})
        output = self.cli("config_loader", "--card", card, "--profile", explicit)
        self.assertEqual(output["values"], {"priority": 3, "order": [2]})
        original = {"values": {"order": [1]}}
        result = deep_merge(original, {"values": {"priority": 3}})
        result["values"]["order"].append(2)
        self.assertEqual(original["values"]["order"], [1])
        with self.assertRaises(ValueError):
            load_config(self.write("array.json", "[]"))
        invalid = self.write("invalid.json", "{broken")
        report = self.cli("config_loader", "--card", invalid, passes=False)
        self.assertIn(str(invalid), report["blockers"][0]["message"])

    def test_missing_optional_yaml_and_parquet_dependencies(self):
        from audit_data_eval import read_rows
        from config_loader import load_config

        original_import = builtins.__import__

        def guarded_import(name, *args, **kwargs):
            if name == "yaml" or name.startswith("pyarrow"):
                raise ModuleNotFoundError(name)
            return original_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=guarded_import):
            with self.assertRaisesRegex(RuntimeError, r"PyYAML.*venv.*toml.*json"):
                load_config(self.write("profile.yml", "mode: strict"))
            with self.assertRaisesRegex(RuntimeError, r"pyarrow.*venv"):
                list(read_rows(self.write("data.parquet", "")))

    def test_state_stages_and_strict_waivers(self):
        state = self.root / "custom.state"
        common = ("--state-file", state)
        self.cli("ops_state", "init", *common, "--run-id", "run-a", "--mode", "strict")
        self.cli("ops_state", "record", *common, "--stage", "audit", "--status", "warn",
                 "--summary", "reviewed", "--evidence", "arbitrary.evidence")
        approval = ("--reason", "accept this finding", "--approved-by", "reviewer")
        self.cli("ops_state", "waive", *common, "--check", "no_fabricated_logs",
                 *approval, passes=False)
        self.cli("ops_state", "waive", *common, "--check", " no_fabricated_logs ",
                 *approval, passes=False)
        self.cli("ops_state", "waive", *common, "--check", "custom", *approval,
                 "--non-waivable", "other, custom", passes=False)
        self.cli("ops_state", "waive", *common, "--check", "ordinary", *approval)
        output = self.cli("ops_state", "status", *common)
        self.assertEqual(output["stages"]["audit"]["evidence"], ["arbitrary.evidence"])
        self.assertEqual(set(output["waivers"]), {"ordinary"})
        self.assertEqual(output["waivers"]["ordinary"]["scope"], "single_run")
        self.assertTrue(output["waivers"]["ordinary"]["timestamp"].endswith("Z"))
        self.cli("ops_state", "record", *common, "--stage", "audit", "--status", "fail",
                 passes=False)
        self.cli("ops_state", "status", *common, passes=False)
        self.assertFalse((self.root / "manifest.json").exists())

    def test_state_configured_non_waivable(self):
        config = self.config("policy", {"modes": {"strict": {"non_waivable_checks": ["custom"]}}})
        common = ("--state-file", self.root / "state")
        self.cli("ops_state", "init", *common, "--run-id", "r", "--mode", "strict", "--card", config)
        self.cli("ops_state", "waive", *common, "--check", "custom", "--reason", "r",
                 "--approved-by", "a", passes=False)

    def test_card_topology_approval_and_budget(self):
        card = {
            "meta": {"run_id": "run", "mode": "standard"},
            "objective": {"hypothesis": "test", "success_criteria": "improve", "stop_criteria": "stall"},
            "controls": {"baseline": "reference"},
            "paths": {"heavy_root": str(self.root / "heavy"), "heavy_root_approved": 1},
            "model": {"init_model": "snapshot", "precision": "custom",
                      "domain_teachers": ["one", "two"], "teachers_param_offload": [False, True]},
            "training": {"global_batch_size": 10, "mini_batch_size": 10, "dp_size": 4,
                         "n_responses": 1, "ppo_epochs": 1, "total_steps": 20,
                         "save_contents": ["weights"]},
            "data": {"domains": ["first", "second"]},
            "budget": {"estimated_checkpoint_gb": 2},
            "eval": {"benchmarks": ["custom"], "estimated_eval_disk_gb": 0},
        }
        profile = SCRIPTS.parent / "templates/profiles/mopd.toml"
        path = self.config("contract.any", card)
        output = self.cli("validate_card", "--card", path, "--profile", profile, passes=False)
        self.assertEqual({issue["check"] for issue in output["blockers"]}, {
            "heavy_root_approved", "require_dp_divisibility", "require_off_policy_inner_updates",
            "require_explicit_domain_teacher_map", "require_all_teachers_param_offload",
        })
        self.assertFalse((self.root / "heavy").exists())
        self.assertEqual(output["estimated_total_disk_gb"], 2)
        self.assertTrue(output["advisories"])
        card["paths"]["heavy_root_approved"] = True
        self.assertTrue(self.cli("validate_card", "--card", self.config("contract.any", card))["passed"])
        card["training"].update(global_batch_size=16, mini_batch_size=8)
        card["model"].update(domain_teachers={"first": "one", "second": "two"},
                             teachers_param_offload=[True, True])
        self.cli("validate_card", "--card", self.config("contract.any", card), "--profile", profile)

    def test_lite_card_mode_override_and_positive_integers(self):
        card = {"meta": {"run_id": "run"}, "objective": {"hypothesis": "test"},
                "model": {"init_model": "model"},
                "training": {"global_batch_size": 1, "total_steps": 2}}
        self.cli("validate_card", "--card", self.config("card", card), "--mode", "lite")
        card["training"]["total_steps"] = True
        output = self.cli("validate_card", "--card", self.config("card", card), "--mode", "lite",
                          passes=False)
        self.assertEqual(output["blockers"][0]["check"], "training.total_steps")

    def test_data_profile_and_overlap(self):
        data = self.write("rows.jsonl", '\n'.join(json.dumps(row) for row in [
            {"text": "hello", "group": "a"}, {"text": "hello", "group": "a"},
            {"text": "  HELLO ", "group": "b"}, {"text": None, "group": "b"},
        ]))
        profile = self.config("profile", {"thresholds": {"max_null_rate": 0.2}})
        output = self.cli("audit_data_eval", "profile", "--input", data, "--text-field", "text",
                          "--domain-field", "group", "--max-chars", 5, "--profile", profile,
                          passes=False)
        self.assertEqual(output["total_rows"], 4)
        self.assertEqual(output["domains"]["a"], {"count": 2, "share": 0.5})
        self.assertEqual(output["null_rate"], 0.25)
        self.assertEqual(output["exact_duplicate_count"], 1)
        self.assertEqual(output["normalized_duplicate_count"], 2)
        self.assertEqual(output["length_chars"]["max"], 8)
        self.assertEqual(output["over_limit_rate"], 0.25)
        self.assertEqual(output["sha256"], hashlib.sha256(data.read_bytes()).hexdigest())
        evaluation = self.write("held-out.csv", "text\nHello\nunseen\n")
        clean = self.config("clean.json", [{"text": "different"}])
        output = self.cli("audit_data_eval", "overlap", "--train", data, "--eval", evaluation,
                          clean, "--text-field", "text", passes=False)
        self.assertEqual(output["evaluations"][0]["exact_overlap_count"], 0)
        self.assertEqual(output["evaluations"][0]["normalized_overlap_rate"], 0.5)
        self.cli("audit_data_eval", "overlap", "--train", data, "--eval", clean,
                 "--text-field", "text")

    def test_gold_and_eval_parity(self):
        data = self.config("gold.json", [{"answer": "42"}, {"answer": "no"}])
        output = self.cli("audit_data_eval", "gold-check", "--input", data, "--text-field", "answer",
                          "--required-fields", "answer", "--regex", r"\d+", passes=False)
        self.assertEqual(output["ceiling"], 0.5)
        validator = shlex.join([sys.executable, "-c", "import json,sys; sys.exit(not json.load(sys.stdin)['answer'].isdigit())"])
        output = self.cli("audit_data_eval", "gold-check", "--input", data, "--validator-cmd",
                          validator, "--min-ceiling", 0.5)
        self.assertEqual(output["ceiling"], 0.5)
        spec = self.config("spec", {"parameters": {"temperature": 0.0, "n": 2}})
        effective = self.write("effective.toml", "temperature = 0.0\nn = 1\n")
        output = self.cli("audit_data_eval", "eval-parity", "--spec", spec, "--effective",
                          effective, "--keys", "temperature,n", passes=False)
        self.assertEqual([item["key"] for item in output["mismatches"]], ["n"])
        self.cli("audit_data_eval", "eval-parity", "--spec", spec, "--cmd-json",
                 '["runner","--temperature=0","--n","2"]')
        self.cli("audit_data_eval", "eval-parity", "--spec", spec, "--cmd-json",
                 '{"temperature":false,"n":2}', passes=False)
        output = self.cli("audit_data_eval", "eval-parity", "--spec", spec, "--cmd-json",
                          '{"temperature":0}', passes=False)
        self.assertTrue(output["mismatches"][0]["effective_missing"])

    def test_audits_reject_missing_evidence(self):
        data = self.config("gold.json", [{"prompt": "one"}])
        empty = self.config("empty.json", [])
        for train, evaluation, check in ((empty, data, "empty_train_text"),
                                         (data, empty, "empty_eval_text")):
            with self.subTest(check=check):
                output = self.cli("audit_data_eval", "overlap", "--train", train, "--eval",
                                  evaluation, passes=False)
                self.assertEqual(output["blockers"][0]["check"], check)
        output = self.cli("audit_data_eval", "gold-check", "--input", data, passes=False)
        self.assertIn("--validator-cmd", output["blockers"][0]["message"])
        spec = self.config("empty-spec", {})
        output = self.cli("audit_data_eval", "eval-parity", "--spec", spec, "--effective",
                          spec, passes=False)
        self.assertIn("parity keys", output["blockers"][0]["message"])

    def test_patch_requires_real_worktree_changes_and_hash(self):
        def git(*args):
            return subprocess.run(["git", "-C", str(self.root), *args], check=True,
                                  capture_output=True, text=True).stdout

        git("init", "-q")
        self.write("text", "first\n")
        git("add", "text")
        self.write("text", "second\n")
        delta = self.write("arbitrary.delta", git("diff"))
        self.write("text", "first\n")
        args = ("patch", "--repo", self.root, "--patch", delta)
        digest = hashlib.sha256(delta.read_bytes()).hexdigest()
        self.cli("check_cluster_smoke", *args, "--expected-sha256", digest, passes=False)
        git("apply", str(delta))
        self.assertTrue(self.cli("check_cluster_smoke", *args, "--expected-sha256", digest)["applied"])
        self.cli("check_cluster_smoke", *args, "--expected-sha256", "0" * 64, passes=False)

    def test_disk_nearest_ancestor_and_probe(self):
        destination = self.root / "not-created" / "nested"
        result = self.cli("check_cluster_smoke", "disk", "--path", destination, "--min-free-gb", 0)
        disk = result["paths"][0]
        self.assertEqual(Path(disk["existing_path"]), self.root)
        status = os.statvfs(self.root)
        self.assertAlmostEqual(disk["free_gb"], status.f_bavail * status.f_frsize / 1e9, delta=0.1)
        profile = self.config("disk-policy", {"thresholds": {"disk_free_min_gb": 1e12}})
        self.cli("check_cluster_smoke", "disk", "--path", destination, "--profile", profile, passes=False)
        budget = self.config("disk-policy", {"thresholds": {"disk_free_min_gb": 0,
                                                             "disk_safety_margin_ratio": 1.25},
                                             "budget": {"estimated_total_disk_gb": 1e12}})
        output = self.cli("check_cluster_smoke", "disk", "--path", destination, "--profile", budget,
                          passes=False)
        self.assertEqual(output["min_free_gb"], 1.25e12)
        command = shlex.join([sys.executable, "-c", "print('tested')"])
        self.assertIn("tested", self.cli("check_cluster_smoke", "probe", "--cmd", command)["stdout"])
        command = shlex.join([sys.executable, "-c", "import time; time.sleep(3)"])
        self.assertTrue(self.cli("check_cluster_smoke", "probe", "--cmd", command, "--timeout", "0.1",
                                 passes=False)["timed_out"])

    def test_metric_transforms_guardrails_and_watchdog(self):
        profile = self.config("monitoring", {
            "thresholds": {"max_step_stall_minutes": 5, "power_stall_watts": 80},
            "monitoring": {
                "metric_transforms": {"actor/pg_clipfrac": {"alias": "scaled", "scale": 0.0625}},
                "guardrails": [{"metric": "scaled", "op": "<=", "value": 0.5, "severity": "blocker"}],
            },
        })
        log = self.write("metrics", "INFO step:1 actor/pg_clipfrac=8 loss=0.3\n")
        args = ("--log", log, "--profile", profile)
        self.assertEqual(self.cli("parse_metrics", *args)["steps"][0]["scaled"], 0.5)
        self.write("metrics", "step=1 actor/pg_clipfrac=16 loss=nan\nstep=2 loss=-Inf\n")
        result = self.cli("parse_metrics", *args, "--last-step-age-min", 9, "--gpu-power-w", 65,
                          passes=False)
        self.assertEqual({item["check"] for item in result["blockers"]},
                         {"non_finite_metrics", "step_stall", "guardrail"})
        self.assertIsNone(result["steps"][0]["loss"])

    def test_non_finite_values_cannot_be_hidden_by_other_log_lines(self):
        log = self.write("metrics", "step=1 loss=nan loss=0.1\nloss=-Inf\nstep=2 loss=0.2\n")
        result = self.cli("parse_metrics", "--log", log, passes=False)
        self.assertEqual([(item["step"], item["value"]) for item in result["non_finite"]],
                         [(1, "nan"), (None, "-inf")])

    def test_smoke_log_assertions_and_excludes_warmup(self):
        log = self.write("smoke", '{"step":1,"seconds":90,"enabled":1}\n'
                         '{"step":2,"seconds":6,"enabled":1}\n{"step":3,"seconds":12,"enabled":1}\n')
        profile = self.config("smoke-policy", {"monitoring": {
            "log_format": "jsonl", "step_time_metric": "seconds",
            "required_assertions": ["enabled == 1.0"],
        }})
        args = ("smoke-log", "--log", log, "--profile", profile, "--target-steps", 400)
        result = self.cli("check_cluster_smoke", *args)
        self.assertEqual(result["completed_steps"], 3)
        self.assertEqual(result["estimated_total_hours"], 1)
        self.cli("check_cluster_smoke", *args, "--min-steps", 4, passes=False)
        self.cli("check_cluster_smoke", *args, "--assertion", "enabled >= 2", passes=False)
        self.write("smoke", '{"step":3,"seconds":Infinity,"enabled":1}\n')
        self.cli("check_cluster_smoke", *args, "--min-steps", 1, passes=False)
        self.write("smoke", '{"step":0,"seconds":90,"enabled":1}\n'
                   '{"step":1,"seconds":9,"enabled":1}\n')
        self.assertEqual(self.cli("check_cluster_smoke", *args)["estimated_total_hours"], 1)

    def test_guardrail_advisories_and_invalid_profile(self):
        log = self.write("training.log", "iteration:1 score:2e-2\n")
        rule = {"metric": "score", "op": ">=", "value": 0.05, "severity": "advisory"}
        config = {"step_key": "iteration", "guardrails": [rule]}
        profile = self.config("rules", config)
        result = self.cli("parse_metrics", "--log", log, "--profile", profile)
        self.assertEqual(result["advisories"][0]["metric"], "score")
        self.assertEqual(result["advisories"][0]["first_failure"], 0.02)
        rule["op"] = ["invalid"]
        output = self.cli("parse_metrics", "--log", log, "--profile", self.config("rules", config),
                          passes=False)
        self.assertEqual(output["blockers"][0]["check"], "input_error")
        self.assertFalse(output["passed"])

    def test_p0_strict_policy_bypasses_and_symlink_state(self):
        card_empty = self.config("empty_pol", {
            "meta": {"run_id": "r-strict", "mode": "strict"},
            "modes": {"strict": {"non_waivable_checks": []}},
        })
        real_state = self.root / "persistent_state.json"
        link_state = self.root / "link_state.json"
        self.cli("ops_state", "init", "--state-file", real_state, "--run-id", "r-strict",
                 "--mode", "strict", "--card", card_empty)
        link_state.symlink_to(real_state)
        self.cli("ops_state", "waive", "--state-file", link_state, "--check", "no_fabricated_logs",
                 "--reason", "try bypass", "--approved-by", "x", "--non-waivable", "", passes=False)
        self.cli("ops_state", "record", "--state-file", link_state, "--stage", "s1", "--status", "pass")
        self.assertTrue(link_state.is_symlink())
        self.assertIn("s1", json.loads(real_state.read_text(encoding="utf-8"))["stages"])
        tampered = json.loads(real_state.read_text(encoding="utf-8"))
        tampered["stages"]["bad"] = {"status": "failed"}
        real_state.write_text(json.dumps(tampered), encoding="utf-8")
        self.cli("ops_state", "status", "--state-file", link_state, passes=False)

        prof = self.config("prof_app", {
            "paths": {"heavy_root": str(self.root / "dirA"), "heavy_root_approved": True},
            "checks": {"require_dp_divisibility": True},
        })
        card = {
            "meta": {"run_id": "r-strict", "mode": "strict"},
            "objective": {"hypothesis": "h", "success_criteria": "s", "stop_criteria": "x"},
            "controls": {"baseline": "b"},
            "paths": {"heavy_root": str(self.root / "dirB")},
            "model": {"init_model": "m", "precision": "bf16"},
            "training": {"global_batch_size": 10, "mini_batch_size": 10, "dp_size": 4,
                         "total_steps": 10, "save_contents": ["hf_model"]},
            "checks": {"require_dp_divisibility": False},
        }
        cpath = self.config("strict_card", card)
        out = self.cli("validate_card", "--card", cpath, "--profile", prof, passes=False)
        checks = {b["check"] for b in out["blockers"]}
        self.assertIn("profile_check_disabled", checks)
        self.assertIn("heavy_root_approved", checks)
        out_down = self.cli("validate_card", "--card", cpath, "--mode", "lite", passes=False)
        self.assertIn("mode_downgrade", {b["check"] for b in out_down["blockers"]})

        card["paths"]["heavy_root_approved"] = True
        card["paths"]["approved_heavy_root"] = str(self.root / "dirB")
        card["checks"] = {"require_dp_divisibility": True, "require_off_policy_inner_updates": True}
        card["training"].update(global_batch_size=64, mini_batch_size=64, dp_size=8, n_responses=8, batch_unit="prompt")
        out_unit = self.cli("validate_card", "--card", self.config("unit_card", card), passes=False)
        self.assertIn("require_off_policy_inner_updates", {b["check"] for b in out_unit["blockers"]})
        card["training"]["batch_unit"] = "rollout"
        self.cli("validate_card", "--card", self.config("unit_card2", card))

    def test_p0_p1_parse_metrics_and_smoke_hardening(self):
        log = self.write("train.log", (
            "12:34:56 INFO step=1 tag=inf-loop mode=nan-test date=2026-12-22 loss=0.5\n"
            "{'step': 2, 'loss': 0.4, 'actor/pg_clipfrac': 8}\n"
        ))
        prof_base = self.config("p1", {"thresholds": {"max_step_stall_minutes": 10}})
        prof_mopd = SCRIPTS.parent / "templates/profiles/mopd.toml"
        res = self.cli("parse_metrics", "--log", log, "--profile", prof_base, "--profile", prof_mopd)
        self.assertEqual(res["completed_steps"], 2)
        self.assertNotIn("12", res["steps"][0])
        self.assertEqual(res["steps"][1]["actor/pg_clipfrac_true"], 0.5)

        res_age = self.cli("parse_metrics", "--log", log, "--profile", prof_base, "--last-step-age-min", 15, passes=False)
        self.assertIn("step_stall", {b["check"] for b in res_age["blockers"]})
        res_hp = self.cli("parse_metrics", "--log", log, "--profile", prof_base,
                          "--last-step-age-min", 15, "--gpu-power-w", 350, passes=False)
        self.assertIn("step_stall_high_power", {b["check"] for b in res_hp["blockers"]})

        bad_log = self.write("bad.log", "step=2 loss=0.5\nstep=1 loss=0.4\nRuntimeError: CUDA out of memory\n")
        res_bad = self.cli("parse_metrics", "--log", bad_log, passes=False)
        bad_checks = {b["check"] for b in res_bad["blockers"]}
        self.assertIn("step_regression", bad_checks)
        self.assertIn("fatal_log_error", bad_checks)

        arr_nan = self.write("arr.jsonl", '{"step": 1, "losses": [0.1, NaN]}\n')
        res_arr = self.cli("parse_metrics", "--log", arr_nan, "--format", "jsonl", passes=False)
        self.assertIn("non_finite_metrics", {b["check"] for b in res_arr["blockers"]})

        smoke_log = self.write("smoke_t.jsonl", '{"step":1,"loss":0.5}\n{"step":2,"step_time":90}\n{"step":3,"step_time":10}\n')
        res_sm = self.cli("check_cluster_smoke", "smoke-log", "--log", smoke_log, "--format", "jsonl", "--total-steps", 360)
        self.assertEqual(res_sm["mean_step_seconds"], 10.0)

        card_d = self.config("disk_card", {"budget": {"estimated_checkpoint_gb": 1e12}, "eval": {"estimated_eval_disk_gb": 0}})
        prof_d = self.config("disk_prof", {"thresholds": {"disk_free_min_gb": 0, "disk_safety_margin_ratio": 1.25}})
        out_d = self.cli("check_cluster_smoke", "disk", "--path", self.root, "--card", card_d, "--profile", prof_d, passes=False)
        self.assertEqual(out_d["required_gb"], 1.25e12)
        file_anc = self.write("not_a_dir", "x")
        out_f = self.cli("check_cluster_smoke", "disk", "--path", file_anc / "sub", "--min-free-gb", 0, passes=False)
        self.assertEqual(out_f["blockers"][0]["check"], "invalid_destination")

    def test_p1_audit_data_eval_hardening(self):
        all_empty = self.config("empty.json", {"meta": {"v": 1}, "data": [{"prompt": ""}, {"prompt": None}]})
        out_e = self.cli("audit_data_eval", "profile", "--input", all_empty, passes=False)
        self.assertEqual(out_e["total_rows"], 2)
        self.assertIn("all_empty_text", {b["check"] for b in out_e["blockers"]})

        tr = self.config("tr.json", [{"prompt": [{"role": "system", "content": "sysA"}, {"role": "user", "content": "Q1"}]}])
        ev = self.config("ev.json", [{"prompt": [{"role": "system", "content": "sysB"}, {"role": "user", "content": "Q1"}]}])
        out_ov = self.cli("audit_data_eval", "overlap", "--train", tr, "--eval", ev, "--mode", "strict",
                          "--max-train-eval-overlap", "1.0", passes=False)
        self.assertIn("strict_decontamination_override", {b["check"] for b in out_ov["blockers"]})
        self.assertEqual(out_ov["evaluations"][0]["exact_overlap_count"], 1)

        spec = self.config("eval_spec.json", {"parameters": {"temperature": 0.6, "stop_token_ids": [151645, 151643]}})
        self.cli("audit_data_eval", "eval-parity", "--spec", spec, "--keys", "temperature",
                 "--cmd-json", '["runner","--note","temperature=0.6"]', passes=False)
        self.cli("audit_data_eval", "eval-parity", "--spec", spec,
                 "--cmd-json", '["ray","job","submit","--","python","eval.py","--temperature","0.6","--stop-token-ids","151645","151643"]')

        g = self.config("g.json", [{"tags": [], "ans": "ok"}])
        self.cli("audit_data_eval", "gold-check", "--input", g, "--required-fields", "tags", passes=False)
        crash_cmd = shlex.join([sys.executable, "/nonexistent_validator_script_xyz.py"])
        out_c = self.cli("audit_data_eval", "gold-check", "--input", g, "--validator-cmd", crash_cmd, passes=False)
        self.assertEqual(out_c["blockers"][0]["check"], "input_error")
        self.assertFalse(out_c["passed"])


if __name__ == "__main__":
    unittest.main()
