import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
SYNC_EVIDENCE = (
    REPO / "plugins/research-loop-suite/skills/research-loop/scripts/sync_evidence.py"
)


class EvidenceSyncTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.run_dir = self.root / "run"
        self.run_dir.mkdir()
        self.dest = self.root / "results/logs/test"

    def write_source(self, name, content="evidence"):
        path = self.run_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def sync(self, *args):
        return subprocess.run(
            [sys.executable, str(SYNC_EVIDENCE), "--root", str(self.root),
             "--run-dir", "run", "--run-id", "test", *args],
            capture_output=True, text=True, check=False,
        )

    def sync_json(self, *args):
        result = self.sync("--json", *args)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_extra_include_extends_defaults_or_explicit_include(self):
        for name in ("stdout.log", "extra.txt", "custom.csv", "unused.txt"):
            self.write_source(name)

        result = self.sync_json("--extra-include", " extra.txt,*.log,extra.txt ")
        self.assertEqual(
            [entry["file"] for entry in result["files"]], ["extra.txt", "stdout.log"]
        )
        result = self.sync_json("--include", "*.csv", "--extra-include", "extra.txt")
        self.assertEqual(
            [entry["file"] for entry in result["files"]], ["custom.csv", "extra.txt"]
        )

    def test_config_toml_is_included_by_default(self):
        self.write_source("config.toml", "epochs = 3\n")
        self.sync_json()
        self.assertEqual((self.dest / "config.toml").read_text(), "epochs = 3\n")

    def test_root_manifest_is_preserved_and_rename_reported(self):
        self.write_source("manifest.json", '{"from_run": true}')
        self.write_source("nested/manifest.json", '{"nested": true}')
        result = self.sync_json("--extra-include", "manifest.json")
        manifest = json.loads((self.dest / "manifest.json").read_text())
        self.assertEqual(manifest["run_id"], "test")
        original = json.loads((self.dest / "source_manifest.json").read_text())
        self.assertEqual(original, {"from_run": True})
        self.assertTrue((self.dest / "nested/manifest.json").is_file())
        rename = {"file": "manifest.json", "dest_rel": "results/logs/test/source_manifest.json"}
        self.assertEqual(result["renamed_collisions"], [rename])
        self.assertEqual(manifest["renamed_collisions"], [rename])
        self.assertEqual(
            {key: manifest["files"][0][key] for key in rename}, rename
        )

    def test_numbered_manifest_rename_avoids_source_and_destination_names(self):
        self.write_source("manifest.json", "original manifest")
        self.write_source("source_manifest.json", "other evidence")
        self.dest.mkdir(parents=True)
        (self.dest / "source_1_manifest.json").write_text("existing evidence")
        result = self.sync("--extra-include", "*manifest.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Renamed", result.stdout)
        self.assertIn("source_2_manifest.json", result.stdout)
        self.assertEqual((self.dest / "source_manifest.json").read_text(), "other evidence")
        self.assertEqual((self.dest / "source_1_manifest.json").read_text(), "existing evidence")
        self.assertEqual((self.dest / "source_2_manifest.json").read_text(), "original manifest")

    def test_custom_manifest_name_and_directory_exclusions(self):
        self.write_source("checkpoints/metrics.json")
        self.write_source("omit/metrics.json")
        self.write_source("nested/omit/stdout.log")
        self.write_source("inventory.json", "original inventory")
        result = self.sync_json(
            "--manifest-name", "inventory.json", "--exclude-dirs", " omit, unused ",
            "--extra-include", "inventory.json",
        )
        self.assertEqual(result["manifest"], "results/logs/test/inventory.json")
        self.assertEqual(
            [entry["file"] for entry in result["files"]],
            ["inventory.json", "checkpoints/metrics.json"],
        )
        self.assertEqual((self.dest / "source_inventory.json").read_text(), "original inventory")
        self.assertFalse((self.dest / "manifest.json").exists())

    def test_manifest_name_must_be_a_plain_filename(self):
        self.write_source("stdout.log")
        for name in ("../outside.json", "nested/output.json", "nested\\output.json", ".", "..", ""):
            with self.subTest(name=name):
                result = self.sync("--manifest-name", name)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("plain filename", result.stderr)
                self.assertFalse(self.dest.exists())

    def test_dest_symlink_escape_and_dir_collision_and_idempotent_rerun(self):
        outside = self.root.parent / f"outside_secret_{self.root.name}.log"
        outside.write_text("original-secret", encoding="utf-8")
        self.addCleanup(lambda: outside.unlink(missing_ok=True))
        self.dest.mkdir(parents=True)
        (self.dest / "stdout.log").symlink_to(outside)

        self.write_source("stdout.log", "pwned")
        self.write_source("manifest.json", '{"a":1}')
        proc = self.sync()
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(outside.read_text(encoding="utf-8"), "original-secret")
        (self.dest / "stdout.log").unlink()

        # Destination existing directory with same name as source file must fail cleanly without dirty writes
        (self.dest / "stdout.log").mkdir()
        proc2 = self.sync()
        self.assertNotEqual(proc2.returncode, 0)
        self.assertFalse((self.dest / "stdout.log" / "stdout.log").exists())
        (self.dest / "stdout.log").rmdir()

        # Idempotent rerun of root manifest collision reuses source_manifest.json instead of piling up
        r1 = self.sync_json("--extra-include", "manifest.json")
        r2 = self.sync_json("--extra-include", "manifest.json")
        self.assertEqual(r1["renamed_collisions"][0]["dest_rel"], "results/logs/test/source_manifest.json")
        self.assertEqual(r2["renamed_collisions"][0]["dest_rel"], "results/logs/test/source_manifest.json")
        self.assertFalse((self.dest / "source_1_manifest.json").exists())

        # Empty --exclude-dirs is refused
        proc3 = self.sync("--exclude-dirs", "")
        self.assertNotEqual(proc3.returncode, 0)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.agy = self.root / "agy"
        self.codex = self.root / "codex"
        self.links = self.root / "codex links"
        self.env = {
            **os.environ,
            "HOME": str(self.root / "home"),
            "AGY_PLUGINS_DIR": str(self.agy),
            "AGY_SKILLS_DIR": str(self.root / "agy-skills"),
            "CODEX_SKILLS_DIR": str(self.codex),
            "CODEX_SYMLINK_DIR": "",
        }

    def install(self, *args):
        return subprocess.run(
            ["bash", str(REPO / "install.sh"), "--skip-upstream", *args],
            cwd=self.root, env=self.env, capture_output=True, text=True, check=False,
        )

    def test_plugin_selection_filters_bundled_plugins(self):
        result = self.install("--plugin", "research-loop-suite")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual({entry.name for entry in self.agy.iterdir()}, {"research-loop-suite"})
        self.assertTrue((self.codex / "research-loop/SKILL.md").is_file())
        other_skills = REPO / "plugins/doc-writing-suite/skills"
        for skill in other_skills.iterdir():
            if skill.is_dir():
                self.assertFalse((self.codex / skill.name).exists())

    def test_plugin_option_can_be_repeated(self):
        result = self.install("--plugin", "research-loop-suite", "--plugin", "doc-writing-suite")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            {entry.name for entry in self.agy.iterdir()}, {"research-loop-suite", "doc-writing-suite"}
        )

    def test_unknown_plugin_fails_before_installing_anything(self):
        for name in ("unknown-plugin", "../tests"):
            with self.subTest(name=name):
                result = self.install("--plugin", "research-loop-suite", "--plugin", name)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"Unknown plugin '{name}'", result.stderr)
                self.assertFalse(self.agy.exists())
                self.assertFalse(self.codex.exists())

    def test_existing_skill_symlink_is_preserved_on_sync_and_dry_run(self):
        target = self.root / "persistent skills" / "research-loop"
        target.mkdir(parents=True)
        (target / "SKILL.md").write_text("---\nname: research-loop\n---\n")
        stale = target / ".stale"
        stale.write_text("old")
        self.codex.mkdir()
        link = self.codex / "research-loop"
        link.symlink_to(target, target_is_directory=True)
        original_inode = link.lstat().st_ino

        result = self.install("--codex", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(stale.is_file())
        self.assertIn(str(target), result.stdout)

        result = self.install("--codex")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.lstat().st_ino, original_inode)
        self.assertFalse(stale.exists())
        self.assertTrue((target / "SKILL.md").is_file())

    def test_non_skill_symlink_target_is_refused_without_data_loss(self):
        unrelated = self.root / "important_experiment"
        unrelated.mkdir(parents=True)
        precious = unrelated / "checkpoint.pt"
        precious.write_text("do-not-delete")
        self.codex.mkdir()
        link = self.codex / "research-loop"
        link.symlink_to(unrelated, target_is_directory=True)

        result = self.install("--codex", "--plugin", "research-loop-suite")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("non-skill symlink target", result.stderr)
        self.assertTrue(precious.is_file())
        self.assertEqual(precious.read_text(), "do-not-delete")

    def test_plugin_selection_skips_unrelated_upstream_without_skip_flag(self):
        proc = subprocess.run(
            ["bash", str(REPO / "install.sh"), "--agy", "--plugin", "training-ops-suite", "--dry-run"],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("doc-writing-suite not selected", proc.stdout)
        self.assertNotIn("Would fetch 5 upstream skills", proc.stdout)

    def test_dangling_relative_skill_symlink_is_preserved(self):
        self.codex.mkdir()
        link = self.codex / "research-loop"
        relative_target = Path("../missing parent/research-loop")
        link.symlink_to(relative_target, target_is_directory=True)
        result = self.install("--codex", "--plugin", "research-loop-suite")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(link.readlink(), relative_target)
        self.assertTrue((link / "SKILL.md").is_file())

    def test_codex_symlink_dir_creates_and_updates_links(self):
        self.env["CODEX_SKILLS_DIR"] = "codex"
        self.env["CODEX_SYMLINK_DIR"] = str(self.root / "env-links")
        args = ("--codex", "--plugin", "research-loop-suite")
        result = self.install(*args, "--codex-symlink-dir", str(self.links), "--dry-run")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.codex.exists())
        self.assertFalse(self.links.exists())

        result = self.install(*args)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        env_link = self.root / "env-links/research-loop"
        self.assertEqual(env_link.readlink(), self.codex / "research-loop")

        self.links.mkdir()
        link = self.links / "research-loop"
        link.symlink_to("outdated")
        result = self.install(*args, "--codex-symlink-dir", str(self.links))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for skill in (REPO / "plugins/research-loop-suite/skills").iterdir():
            if skill.is_dir():
                self.assertEqual((self.links / skill.name).readlink(), self.codex / skill.name)
        self.assertTrue((link / "SKILL.md").is_file())
