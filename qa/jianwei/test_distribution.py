"""Offline release and runtime verification, deliberately outside the product."""
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from build_jianwei import build, relative_file, target_path
import build_jianwei


SKILLS = ["expectations", "tape", "selection", "valuation", "timing", "trade", "setup"]


class Distribution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="jianwei release ")
        cls.base = Path(cls.temp.name).resolve()
        cls.bundle = cls.base / "installed plugin"
        build(cls.bundle)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.work = Path(tempfile.mkdtemp(dir=self.base, prefix="task "))
        self.home = self.work / "user data"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("TANYUAN_", "JIANWEI_"))}
        self.env.update(JIANWEI_HOME=str(self.home), PYTHONDONTWRITEBYTECODE="1")

    def run_cli(self, args, *, cwd=None, env=None):
        return subprocess.run([sys.executable, str(self.bundle / "tools/tanyuan/bin/ty"), *args],
                              env=env or self.env, cwd=cwd or self.work, capture_output=True, text=True)

    def prepare_runtime(self, *args):
        return subprocess.run([sys.executable, str(self.bundle / "tools/tanyuan/bin/ty"), "env",
                               "--python", sys.executable, *args], cwd=self.work,
                              env=self.env, capture_output=True, text=True)

    def test_component_and_jianwei_skills_are_unchanged(self):
        manifest = json.loads((self.bundle / "manifest.json").read_text())
        for relative, digest in manifest["files"].items():
            self.assertEqual(hashlib.sha256((self.bundle / relative).read_bytes()).hexdigest(), digest)
        for relative, digest in manifest["components"]["tanyuan"]["source_files"].items():
            self.assertTrue(relative.startswith("skills/tanyuan/"))
            suffix = relative.removeprefix("skills/tanyuan/")
            target = {"SKILL.md": "GUIDE.md", "bin/ty": "bin/ty-upstream"}.get(suffix, suffix)
            path = self.bundle / "tools/tanyuan" / target
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)
        for name in SKILLS:
            self.assertEqual((self.bundle / f"skills/{name}/SKILL.md").read_bytes(),
                             (ROOT / f"jianwei/skills/{name}/SKILL.md").read_bytes())
        for guide in (ROOT / "jianwei/references").glob("*.md"):
            self.assertEqual((self.bundle / "references" / guide.name).read_bytes(), guide.read_bytes())

    def test_source_layers_and_adapter_inventory_are_explicit(self):
        source = ROOT / "jianwei"
        distribution = json.loads((source / "distribution.json").read_text(encoding="utf-8"))
        self.assertEqual(set(distribution["adapters"]), {"claude", "codex", "dsh"})
        declared = set()
        for adapter in distribution["adapters"].values():
            declared.update(adapter["templates"])
            declared.update(adapter["files"])
        actual = {path.relative_to(source).as_posix()
                  for path in (source / "adapters").rglob("*") if path.is_file()}
        self.assertEqual(actual, declared)
        self.assertFalse(any(path.name == "SKILL.md" for path in (source / "adapters").rglob("*")))
        self.assertEqual(set(distribution["runtime_files"]), {
            "runtime/runtime.py", "runtime/ty-launcher", "runtime/rebalance.py",
            "runtime/setup.py", "runtime/holdings.py"
        })

    def test_dsh_files_are_derived_from_the_complete_payload(self):
        package = json.loads((self.bundle / "package.json").read_text(encoding="utf-8"))
        manifest = json.loads((self.bundle / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(package["files"], sorted({*manifest["files"], "manifest.json"}))

    def test_new_declared_resources_reach_dsh_without_adapter_edits(self):
        source = self.work / "source"
        shutil.copytree(ROOT / "jianwei", source)
        config = source / "distribution.json"
        distribution = json.loads(config.read_text(encoding="utf-8"))
        for relative in ("GUIDE.md", "references/new-topic.txt"):
            path = source / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("new shared resource\n", encoding="utf-8")
            distribution["common_files"][relative] = relative
        (source / "unlisted.txt").write_text("not a product input\n", encoding="utf-8")
        config.write_text(json.dumps(distribution), encoding="utf-8")
        bundle = self.work / "extended bundle"
        with patch.object(build_jianwei, "SOURCE", source), patch.object(build_jianwei, "CONFIG", config):
            build(bundle)
        package = json.loads((bundle / "package.json").read_text(encoding="utf-8"))
        for relative in ("GUIDE.md", "references/new-topic.txt"):
            self.assertIn(relative, package["files"])
            self.assertEqual((bundle / relative).read_bytes(), (source / relative).read_bytes())
        self.assertNotIn("unlisted.txt", package["files"])
        self.assertFalse((bundle / "unlisted.txt").exists())

    def test_six_investment_entries_setup_and_shared_references(self):
        for root in (ROOT / "jianwei", self.bundle):
            entries = {root / "skills" / name / "SKILL.md" for name in SKILLS}
            self.assertEqual(set(root.rglob("SKILL.md")), entries)
            for retired in ("WORKSPACE.md", "skills/portfolio", "skills/report"):
                self.assertFalse((root / retired).exists(), retired)
            self.assertTrue((root / "references/portfolio-snapshot.md").is_file())
            self.assertIn("更新我的持仓", (root / "skills/trade/SKILL.md").read_text(encoding="utf-8").splitlines()[2])
            docs = {*entries, *root.glob("references/*.md"), root / "README.md",
                    root / "INSTALL.md"}
            for path in docs:
                targets = set()
                for link in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
                    if link.startswith("https://"):
                        continue
                    target = (path.parent / link.split("#")[0]).resolve()
                    self.assertTrue(target.is_relative_to(root) and target.is_file(), (path, link))
                    targets.add(target)
                if path in entries and path.parent.name != "setup":
                    self.assertIn(root / "references/principles.md", targets, path)

    def test_undeclared_discovery_and_component_overwrite_fail(self):
        source = self.work / "owned"
        shutil.copytree(ROOT / "jianwei", source)
        config = source / "distribution.json"
        distribution = json.loads(config.read_text(encoding="utf-8"))
        for target in ("other/SKILL.md", "tools/tanyuan/GUIDE.md", "./tools/tanyuan/GUIDE.md"):
            with self.subTest(target=target):
                distribution["common_files"]["PHILOSOPHY.md"] = target
                config.write_text(json.dumps(distribution), encoding="utf-8")
                with patch.object(build_jianwei, "SOURCE", source), patch.object(build_jianwei, "CONFIG", config):
                    with self.assertRaises(ValueError):
                        build(self.work / "invalid")

    def test_distribution_paths_reject_escape_and_links(self):
        with self.assertRaises(ValueError):
            target_path(self.bundle, "../outside")
        with self.assertRaises(ValueError):
            target_path(self.bundle, "/absolute")
        source = self.work / "declared source"
        source.mkdir()
        outside = self.work / "outside"
        outside.write_text("fixture", encoding="utf-8")
        (source / "linked").symlink_to(outside)
        with self.assertRaises(ValueError):
            relative_file(source, "linked")

    def test_host_manifests_share_identity_and_skill_catalog(self):
        distribution = json.loads((ROOT / "jianwei/distribution.json").read_text(encoding="utf-8"))
        portable = json.loads((self.bundle / "plugin.json").read_text(encoding="utf-8"))
        claude = json.loads((self.bundle / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        codex = json.loads((self.bundle / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
        dsh = json.loads((self.bundle / "package.json").read_text(encoding="utf-8"))
        identity_fields = ("name", "version", "description", "author")
        for manifest in (claude, codex, dsh):
            self.assertEqual({key: manifest[key] for key in identity_fields},
                             {key: portable[key] for key in identity_fields})
        catalog = json.loads((self.bundle / "host/catalog.json").read_text(encoding="utf-8"))
        self.assertEqual(distribution["skills"], SKILLS)
        self.assertEqual(codex["skills"], "./skills/")
        self.assertEqual([entry["name"] for entry in catalog], distribution["skills"])
        self.assertEqual(sorted(path.name for path in (self.bundle / "skills").iterdir()),
                         sorted(distribution["skills"]))
        for source_only in ("AGENTS.md", "ARCHITECTURE.md", "distribution.json", "adapters", "runtime"):
            self.assertFalse((self.bundle / source_only).exists(), source_only)

    def test_payload_has_no_development_material_or_local_paths(self):
        forbidden = {"qa", "tests", "evals", "experiments", "reports", "__pycache__", ".venv", ".env"}
        for path in self.bundle.rglob("*"):
            self.assertFalse(forbidden.intersection(path.relative_to(self.bundle).parts), path)
            if path.is_file():
                self.assertNotIn(str(ROOT).encode(), path.read_bytes(), path)
        for item in ("scripts/runtime.py", "scripts/rebalance.py", "scripts/holdings.py",
                     "scripts/setup.py", "tools/tanyuan/GUIDE.md",
                     "tools/tanyuan/bin/ty", "tools/tanyuan/bin/ty-upstream"):
            self.assertTrue((self.bundle / item).is_file(), item)

    def test_prepared_interpreter_needs_no_install_or_investment_context(self):
        env = {"PATH": os.defpath, "HOME": str(self.work), "JIANWEI_HOME": str(self.home)}
        baseline = None
        for name in ("empty", "bull", "bear"):
            task = self.work / name
            task.mkdir()
            if name != "empty":
                (task / "WORKSPACE.md").write_text(name, encoding="utf-8")
                (task / f"{name}-old-recommendation.md").write_text(name, encoding="utf-8")
                (task / ".env").write_text(f"TUSHARE_TOKEN=fixture-{name}\n", encoding="utf-8")
            before = {p.name: p.read_bytes() for p in task.iterdir()}
            outputs = []
            for args in (["env"], ["--version"], ["capabilities", "--offline"]):
                result = self.run_cli(args, cwd=task, env=env)
                self.assertEqual(result.returncode, 0, result.stderr)
                payload = json.loads(result.stdout)
                if args == ["env"]:
                    self.assertEqual(payload["python"], "ready")
                    self.assertFalse(payload["runtime_exists"])
                    outputs.append(payload)
                elif args == ["--version"]:
                    outputs.append(payload)
                else:
                    self.assertFalse(any(payload["data"]["credentials"].values()))
                    outputs.append(payload["data"]["credentials"])
            if baseline is None:
                baseline = outputs
            self.assertEqual(outputs, baseline)
            self.assertEqual(before, {p.name: p.read_bytes() for p in task.iterdir()})
        self.assertFalse(self.home.exists())

    def test_unavailable_dependencies_never_trigger_install_or_fallback(self):
        probe = self.work / "unavailable"
        shutil.copytree(self.bundle, probe)
        (probe / "tools/tanyuan/requirements.txt").write_text("requests==0.0.0\n", encoding="utf-8")
        with self.assertRaises(subprocess.CalledProcessError) as failure:
            subprocess.run([sys.executable, str(probe / "tools/tanyuan/bin/ty"), "--version"],
                           cwd=self.work, env=self.env, text=True, capture_output=True,
                           timeout=30, shell=False, check=True)
        self.assertIn("ty env", failure.exception.stderr)
        for args in (["env", "--env-file", "data"], ["env", "--python", ""],
                     ["env", "--install", "--python", sys.executable], ["env", "--inst"]):
            self.assertNotEqual(self.run_cli(args).returncode, 0)
        invalid = dict(self.env, TANYUAN_PYTHON=str(self.work / "missing"))
        self.assertNotEqual(self.run_cli(["--version"], env=invalid).returncode, 0)
        self.assertFalse(self.home.exists())

    def invoke_setup(self, *options, env=None, root=None):
        return subprocess.run([sys.executable, "-I", "-B", str((root or self.bundle) / "scripts/setup.py"),
                               *options], env=env or {"PATH": os.defpath, "HOME": str(self.work),
                                                      "JIANWEI_HOME": str(self.home)},
                              cwd=self.work, text=True, capture_output=True,
                              check=True, shell=False, timeout=30)

    def test_upgrade_checks_effective_configuration_without_exposing_values(self):
        config = self.work / "external.env"
        config.write_text("TUSHARE_TOKEN=private-marker\nTAVILY_API_KEY=private-marker\n"
                          "SEC_CONTACT='  '\nBILI_SOURCE_STATE=private-marker\n", encoding="utf-8")
        before = config.read_bytes()
        (self.work / ".env").write_text("SEC_CONTACT=private-marker\n", encoding="utf-8")
        (self.work / "WORKSPACE.md").write_text("private-marker", encoding="utf-8")
        self.assertFalse(any(json.loads(self.invoke_setup().stdout)["credentials"].values()))
        self.assertFalse(self.home.exists())
        for _ in range(2):
            setup = self.invoke_setup("--python", sys.executable, "--env-file", str(config))
            self.assertTrue(json.loads(setup.stdout)["offline_ready"])
            self.assertNotIn("private-marker", setup.stdout + setup.stderr)
        upgraded = self.work / "new version"
        shutil.copytree(self.bundle, upgraded)
        env = {"PATH": os.defpath, "HOME": str(self.work), "JIANWEI_HOME": str(self.home),
               "TAVILY_API_KEY": "", "DEEPSEEK_API_KEY": "private-marker"}
        result = self.invoke_setup("--status", env=env, root=upgraded)
        self.assertNotIn("private-marker", result.stdout + result.stderr)
        self.assertNotIn(str(self.work), result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report["credentials"], {"TUSHARE_TOKEN": True, "TAVILY_API_KEY": False,
                                                  "DEEPSEEK_API_KEY": True, "SEC_CONTACT": False})
        self.assertTrue(report["optional"]["BILI_SOURCE_STATE"])
        self.assertTrue(report["overrides"]["JIANWEI_HOME"])
        self.assertIn("TAVILY_API_KEY", report["environment_credentials"])
        self.assertEqual(report["jianwei"], (ROOT / "jianwei/VERSION").read_text().strip())
        self.assertEqual(report["credentials"], json.loads(
            self.run_cli(["capabilities", "--offline"], env=env).stdout)["data"]["credentials"])
        self.assertEqual(before, config.read_bytes())
        self.assertFalse((self.work / "holdings").exists())
        self.assertFalse((upgraded / ".runtime").exists())
        self.assertFalse(list(self.home.rglob("*.md")))

    def test_setup_missing_selection_invalid_overrides_and_error_redaction(self):
        env = {"PATH": os.defpath, "HOME": str(self.work), "JIANWEI_HOME": str(self.home)}
        for key, value, field, expected in (
            ("TANYUAN_ENV_FILE", str(self.work / "private-marker"), "config", "missing"),
            ("TANYUAN_CACHE", "private-marker", "cache", "invalid"),
            ("TANYUAN_PYTHON", str(self.work / "private-marker"), "python", "invalid"),
        ):
            result = self.invoke_setup("--status", env={**env, key: value})
            self.assertNotIn("private-marker", result.stdout + result.stderr)
            report = json.loads(result.stdout)
            self.assertTrue(report["overrides"][key])
            self.assertEqual(report[field], expected)
            self.assertFalse(report["offline_ready"])
        for args in (["--env-file", "relative/private-marker"], ["--status", "--install"],
                     ["--status", "--env-file", "private-marker"], ["--key", "private-marker"],
                     ["--python", ""], ["--inst"]):
            with self.assertRaises(subprocess.CalledProcessError) as failure:
                self.invoke_setup(*args)
            self.assertNotIn("private-marker", failure.exception.stderr)
        self.assertFalse(self.home.exists())

    def test_default_runtime_is_scoped_to_installed_skill_bundle(self):
        env = {k: v for k, v in self.env.items() if k != "JIANWEI_HOME"}
        code = (
            "import sys; "
            f"sys.path.insert(0, {str(self.bundle / 'scripts')!r}); "
            "from runtime import state_home; print(state_home())"
        )
        result = subprocess.run([sys.executable, "-c", code], env=env,
                                capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), str(self.bundle / ".runtime"))

    def test_default_runtime_setup_and_status_are_bundle_local_and_redacted(self):
        with tempfile.TemporaryDirectory(prefix="default runtime ", dir=self.base) as tmp:
            root = Path(tmp)
            bundle = root / "plugin"
            task = root / "task"
            shutil.copytree(self.bundle, bundle)
            task.mkdir()
            env = {k: v for k, v in self.env.items() if k != "JIANWEI_HOME"}
            setup = [sys.executable, str(bundle / "tools/tanyuan/bin/ty"), "env",
                     "--python", sys.executable]
            result = subprocess.run(setup, cwd=task, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            runtime = bundle / ".runtime"
            self.assertTrue(runtime.is_dir())
            config = runtime / "config.env"
            self.assertEqual(config.stat().st_mode & 0o777, 0o600)
            config.write_text("TUSHARE_TOKEN=redaction-fixture\n", encoding="utf-8")
            result = subprocess.run([sys.executable, str(bundle / "tools/tanyuan/bin/ty"), "env"],
                                    cwd=task, env=env, capture_output=True, text=True, check=True)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["python"], "ready")
            self.assertTrue(payload["credentials"]["TUSHARE_TOKEN"])
            self.assertFalse(payload["credentials"]["TAVILY_API_KEY"])
            self.assertNotIn("redaction-fixture", result.stdout + result.stderr)
            self.assertEqual(list(task.iterdir()), [])

    def test_status_matches_env_precedence_and_last_dotenv_value(self):
        self.assertEqual(self.prepare_runtime().returncode, 0)
        config = self.home / "config.env"
        config.write_text(
            "TUSHARE_TOKEN=first-fixture\n"
            "TUSHARE_TOKEN=\n"
            "TAVILY_API_KEY=file-fixture\n"
            "DEEPSEEK_API_KEY=\n"
            "DEEPSEEK_API_KEY=last-fixture\n"
            "SEC_CONTACT=contact-fixture\n", encoding="utf-8")
        env = dict(self.env, TAVILY_API_KEY="")
        result = subprocess.run([sys.executable, str(self.bundle / "tools/tanyuan/bin/ty"), "env"],
                                cwd=self.work, env=env, capture_output=True, text=True, check=True)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["credentials"], {
            "TUSHARE_TOKEN": False,
            "TAVILY_API_KEY": False,
            "DEEPSEEK_API_KEY": True,
            "SEC_CONTACT": True,
        })
        for secret in ("first-fixture", "file-fixture", "last-fixture", "contact-fixture"):
            self.assertNotIn(secret, result.stdout + result.stderr)

    def test_runtime_reuse_across_directories_and_config_preservation(self):
        result = self.prepare_runtime()
        self.assertEqual(result.returncode, 0, result.stderr)
        config = self.home / "config.env"
        self.assertEqual(config.stat().st_mode & 0o777, 0o600)
        config.write_text("TUSHARE_TOKEN=fixture-not-a-real-secret\n", encoding="utf-8")
        before = config.read_bytes()
        self.assertEqual(self.prepare_runtime().returncode, 0)
        self.assertEqual(config.read_bytes(), before)
        other = self.work / "another directory"
        other.mkdir()
        manifest = json.loads((self.bundle / "manifest.json").read_text(encoding="utf-8"))
        version = manifest["components"]["tanyuan"]["version"]
        for cwd in [self.work, other]:
            result = self.run_cli(["--version"], cwd=cwd)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), {"ok": True, "version": version})
        result = self.run_cli(["tools"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(list(self.bundle.rglob("__pycache__")))
        self.assertFalse(list(self.bundle.rglob(".venv")))

    def test_existing_config_selection_stores_only_path(self):
        config = self.work / "existing.env"
        config.write_text("TUSHARE_TOKEN=fixture-not-a-real-secret\n", encoding="utf-8")
        result = self.prepare_runtime("--env-file", str(config))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("fixture-not-a-real-secret", result.stdout + result.stderr)
        self.assertEqual((self.home / "env-file").read_text().strip(), str(config))
        self.assertFalse((self.home / "config.env").exists())

    def test_explicit_env_and_cwd_reach_unmodified_config_module(self):
        self.assertEqual(self.prepare_runtime().returncode, 0)
        probe = self.work / "probe bundle"
        shutil.copytree(self.bundle, probe)
        # This test-only entry inspects the real upstream config module.
        (probe / "tools/tanyuan/bin/ty-upstream").write_text(
            "import json,sys,os\nfrom pathlib import Path\n"
            "sys.path.insert(0,str(Path(__file__).resolve().parents[1]))\n"
            "from tanyuan.config import secret,CACHE_DIR\n"
            "print(json.dumps({'selected':secret('TUSHARE_TOKEN')=='override-fixture',"
            "'cache':str(CACHE_DIR),'cwd':os.getcwd()}))\n", encoding="utf-8")
        config = self.work / "override.env"
        config.write_text("TUSHARE_TOKEN=override-fixture\n", encoding="utf-8")
        cache = self.work / "selected cache"
        env = dict(self.env, TANYUAN_ENV_FILE=str(config), TANYUAN_CACHE=str(cache))
        result = subprocess.run([sys.executable, str(probe / "tools/tanyuan/bin/ty")],
                                cwd=self.work, env=env, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), {"selected": True, "cache": str(cache), "cwd": str(self.work)})

    def test_launcher_defaults_cache_to_selected_runtime(self):
        self.assertEqual(self.prepare_runtime().returncode, 0)
        probe = self.work / "cache probe bundle"
        shutil.copytree(self.bundle, probe)
        (probe / "tools/tanyuan/bin/ty-upstream").write_text(
            "import json,sys\nfrom pathlib import Path\n"
            "sys.path.insert(0,str(Path(__file__).resolve().parents[1]))\n"
            "from tanyuan.config import CACHE_DIR\n"
            "print(json.dumps({'cache':str(CACHE_DIR)}))\n", encoding="utf-8")
        result = subprocess.run([sys.executable, str(probe / "tools/tanyuan/bin/ty")],
                                cwd=self.work, env=self.env, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), {"cache": str(self.home / "cache")})

    def test_linked_home_is_rejected(self):
        target = self.work / "unrelated"
        target.mkdir()
        self.home.symlink_to(target, target_is_directory=True)
        result = self.prepare_runtime()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(target.iterdir()), [])

    def test_home_with_linked_parent_is_rejected(self):
        target = self.work / "unrelated parent"
        target.mkdir()
        linked = self.work / "linked parent"
        linked.symlink_to(target, target_is_directory=True)
        env = dict(self.env, JIANWEI_HOME=str(linked / "child"))
        result = subprocess.run([sys.executable, str(self.bundle / "tools/tanyuan/bin/ty"), "env",
                                 "--python", sys.executable], cwd=self.work,
                                env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("不能包含符号链接", result.stderr)
        self.assertEqual(list(target.iterdir()), [])

    def test_status_rejects_linked_internal_pointer_directory(self):
        self.home.mkdir()
        outside = self.work / "outside pointers"
        outside.mkdir()
        dependency = hashlib.sha256(
            (self.bundle / "tools/tanyuan/requirements.txt").read_bytes()
        ).hexdigest()[:16]
        (outside / f"{dependency}.python").write_text(str(sys.executable) + "\n", encoding="utf-8")
        (self.home / "runtimes").symlink_to(outside, target_is_directory=True)
        result = subprocess.run([sys.executable, str(self.bundle / "tools/tanyuan/bin/ty"), "env"],
                                cwd=self.work, env=self.env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("不能包含符号链接", result.stderr)

    def test_missing_config_does_not_fall_back_to_task_credentials(self):
        self.assertEqual(self.prepare_runtime().returncode, 0)
        (self.home / "config.env").unlink()
        (self.work / ".env").write_text("TUSHARE_TOKEN=wrong-context\n", encoding="utf-8")
        result = self.run_cli(["--version"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("凭据文件不存在", result.stderr)

    def test_interpreter_only_does_not_import_a_task_env(self):
        task = self.work / "task"
        task.mkdir()
        (task / ".env").write_text("TUSHARE_TOKEN=offline-fixture\n", encoding="utf-8")
        env = {"PATH": os.defpath, "HOME": str(self.work), "JIANWEI_HOME": str(self.home),
               "TANYUAN_PYTHON": sys.executable}
        status = subprocess.run([sys.executable, str(self.bundle / "tools/tanyuan/bin/ty"), "env"],
                                env=env, cwd=task, text=True, capture_output=True, check=True,
                                shell=False, timeout=30)
        expected = json.loads(status.stdout)["credentials"]
        self.assertFalse(any(expected.values()))
        actual = self.run_cli(["capabilities", "--offline"], cwd=task, env=env)
        self.assertEqual(actual.returncode, 0, actual.stderr)
        self.assertEqual(json.loads(actual.stdout)["data"]["credentials"], expected)
        self.assertNotIn("offline-fixture", status.stdout + actual.stdout + actual.stderr)
        self.assertFalse(self.home.exists())

    def test_task_relative_runtime_overrides_are_rejected(self):
        for key in ("TANYUAN_ENV_FILE", "TANYUAN_CACHE"):
            with self.subTest(key=key):
                env = {"PATH": os.defpath, "HOME": str(self.work), "JIANWEI_HOME": str(self.home),
                       "TANYUAN_PYTHON": sys.executable, key: "relative/path"}
                result = self.run_cli(["capabilities", "--offline"], env=env)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("绝对路径", result.stderr)
                self.assertEqual(list(self.work.iterdir()), [])

    def test_runtime_diagnostics_do_not_initialize_or_inherit_an_investment_workspace(self):
        task = self.work / "archive"
        for relative in ("WORKSPACE.md", "2024-01-01/case-001/case.md", "2024-01-01/decision.md",
                         "2024-01-01/portfolio.md", "2024-01-01/case-001/report.html"):
            path = task / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("synthetic-past-opinion", encoding="utf-8")

        def inventory():
            return {p.relative_to(task): p.read_bytes() if p.is_file() else None
                    for p in task.rglob("*")}

        before = inventory()
        env = {"PATH": os.defpath, "HOME": str(self.work), "JIANWEI_HOME": str(self.home)}
        for options in ([], ["--python", sys.executable], []):
            command = [sys.executable, str(self.bundle / "tools/tanyuan/bin/ty"), "env", *options]
            result = subprocess.run(command, cwd=task, env=env, text=True, capture_output=True,
                                    check=True, shell=False, timeout=30)
            self.assertNotIn("synthetic-past-opinion", result.stdout + result.stderr)
        for options in (["help", "config"], ["tools"], ["capabilities", "--offline"]):
            result = self.run_cli(options, cwd=task, env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("synthetic-past-opinion", result.stdout + result.stderr)
            if options == ["help", "config"]:
                data = json.loads(result.stdout)["data"]
                self.assertNotIn(str(task), result.stdout)
                self.assertIsNone(data["default_env_file"])
                self.assertIsNone(data["workspace"])
                self.assertEqual(data["cache_dir"], str(self.home / "cache"))
                self.assertNotIn("报告按当前", data["files"])
        self.assertEqual(inventory(), before)
        self.assertFalse(list(self.home.rglob("*.md")))
        self.assertNotIn("selected workspace", (self.home / "config.env").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
