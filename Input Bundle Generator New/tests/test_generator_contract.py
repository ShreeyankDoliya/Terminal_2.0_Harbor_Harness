from __future__ import annotations

import importlib.util
import json
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest
import zipfile
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "generate_bundle.py"
VALIDATOR = ROOT / "validate_bundle.py"
TEMPLATES = ROOT / "templates"
QC = ROOT.parent / "Input_Bundle_QC"
AUTHOR = "Ram Lakhan <ram.lakhan@ethara.ai>"


class _CriterionRegistrations:
    def __getattr__(self, name: str):
        return lambda *, weight: None


def _archetypes() -> list[str]:
    return sorted(
        path.name
        for path in TEMPLATES.iterdir()
        if path.is_dir() and (path / "archetype.toml").is_file()
    )


def _write_archive_member(archive: zipfile.ZipFile, name: str, contents: str) -> None:
    info = zipfile.ZipInfo(name)
    info.external_attr = (stat.S_IFREG | 0o644) << 16
    archive.writestr(info, contents)


class GeneratorContractTests(unittest.TestCase):
    def generate(
        self,
        output: Path,
        name: str,
        *flags: str,
        archetype: str = "format-recovery",
        author: str | None = AUTHOR,
    ) -> subprocess.CompletedProcess[str]:
        output.mkdir(parents=True, exist_ok=True)
        return subprocess.run(
            [
                sys.executable,
                str(GENERATOR),
                "--out",
                str(output),
                "--name",
                name,
                "--archetype",
                archetype,
                "--category",
                "file-operations",
                "--seed",
                "42",
                *(["--author", author] if author else []),
                *flags,
            ],
            check=False,
            capture_output=True,
            text=True,
        )

    def validate(self, bundle: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(VALIDATOR), str(bundle)],
            check=False,
            capture_output=True,
            text=True,
        )

    def test_default_run_never_emits_a_cheat_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = self.generate(Path(tmp), "no-cheat-default")
            self.assertEqual(result.returncode, 0, result.stderr)
            bundle = Path(tmp) / "no-cheat-default"
            self.assertFalse((bundle / "cheat").exists())
            self.assertEqual(self.validate(bundle).returncode, 0)

    def test_structure_qc_failure_does_not_publish_or_replace(self) -> None:
        for force in (False, True):
            with self.subTest(force=force), tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp)
                destination = out / "qc-rejected"
                marker = destination / "original.txt"
                if force:
                    destination.mkdir()
                    marker.write_bytes(b"previous bundle\n")

                result = self.generate(
                    out,
                    destination.name,
                    "--description",
                    "Read the inputs \u2014 then write the result.",
                    *(["--force"] if force else []),
                )

                self.assertNotEqual(result.returncode, 0)
                self.assertIn("structure_qc.py: FAIL [X1]", result.stderr)
                self.assertEqual(set(out.iterdir()), {destination} if force else set())
                if force:
                    self.assertEqual(list(destination.iterdir()), [marker])
                    self.assertEqual(marker.read_bytes(), b"previous bundle\n")

    def test_with_cheat_flag_is_no_longer_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = self.generate(Path(tmp), "rejects-with-cheat", "--with-cheat")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("unrecognized arguments", result.stderr.lower())

    def test_every_archetype_ships_without_a_cheat_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            for archetype in _archetypes():
                with self.subTest(archetype=archetype):
                    name = f"no-cheat-{archetype}"
                    result = self.generate(out, name, archetype=archetype)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertFalse((out / name / "cheat").exists())
                    validation = self.validate(out / name)
                    self.assertEqual(validation.returncode, 0, validation.stdout)

    def test_author_is_required(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = self.generate(Path(tmp), "authors-missing", author=None)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("--author is required", result.stderr)

    def test_author_is_recorded_as_a_name_email_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = self.generate(Path(tmp), "authors-single")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = tomllib.loads(
                (Path(tmp) / "authors-single" / "task.toml").read_text(encoding="utf-8")
            )
            self.assertEqual(
                data["task"]["authors"],
                [{"name": "Ram Lakhan", "email": "ram.lakhan@ethara.ai"}],
            )

    def test_multiple_authors_are_recorded_in_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = self.generate(
                Path(tmp),
                "authors-multiple",
                "--author",
                "Poonam Chourey <poonam.chourey@ethara.ai>",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            data = tomllib.loads(
                (Path(tmp) / "authors-multiple" / "task.toml").read_text(encoding="utf-8")
            )
            self.assertEqual(
                [a["name"] for a in data["task"]["authors"]],
                ["Ram Lakhan", "Poonam Chourey"],
            )

    def test_non_ethara_email_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = self.generate(
                Path(tmp), "authors-domain", author="Ram Lakhan <ram.lakhan@example.com>"
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("ethara.ai", result.stderr)

    def test_placeholder_or_lowercase_name_is_rejected(self) -> None:
        for bad in ("ram lakhan <ram.lakhan@ethara.ai>", "Ram <ram@ethara.ai>", "ram.lakhan@ethara.ai"):
            with self.subTest(author=bad), tempfile.TemporaryDirectory() as tmp:
                result = self.generate(Path(tmp), "authors-bad", author=bad)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("author", result.stderr.lower())

    def test_duplicate_author_emails_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = self.generate(Path(tmp), "authors-duplicate", "--author", AUTHOR)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("more than once", result.stderr)

    def test_every_template_judge_toml_pins_the_judge_header(self) -> None:
        for archetype in _archetypes():
            with self.subTest(archetype=archetype):
                data = tomllib.loads(
                    (TEMPLATES / archetype / "tests" / "judge.toml").read_text(encoding="utf-8")
                )
                self.assertEqual(
                    list(data["judge"]),
                    ["judge", "mode", "timeout", "atif-trajectory", "weight"],
                )
                self.assertEqual(data["judge"]["atif-trajectory"], "/logs/agent/trajectory.json")
                self.assertGreaterEqual(len(data["criterion"]), 8)

    def test_every_template_declares_its_input_directories(self) -> None:
        for archetype in _archetypes():
            with self.subTest(archetype=archetype):
                manifest = tomllib.loads((TEMPLATES / archetype / "archetype.toml").read_text(encoding="utf-8"))
                dirs = {item["dir"]: item["mount"] for item in manifest["inputs"]}
                dockerfile = (TEMPLATES / archetype / "environment" / "Dockerfile").read_text(encoding="utf-8")
                for name, mount in dirs.items():
                    self.assertRegex(dockerfile, rf"(?m)^COPY (--\S+ )*{name} {mount}$")
                    self.assertTrue((TEMPLATES / archetype / "environment" / name).is_dir())

    def test_multi_directory_inputs_are_emitted_copied_and_embedded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = self.generate(Path(tmp), "multi-input", archetype="repo-patch")
            self.assertEqual(result.returncode, 0, result.stderr)
            env = Path(tmp) / "multi-input" / "environment"
            self.assertEqual(sorted(p.name for p in env.iterdir()), ["Dockerfile", "ci", "repo"])
            self.assertTrue((env / "repo" / "pyproject.toml").is_file())
            self.assertTrue((env / "ci" / "failing_tests.log").is_file())
            tests_py = (Path(tmp) / "multi-input" / "tests" / "test_output.py").read_text(encoding="utf-8")
            self.assertIn('"failing_tests.log":', tests_py)
            self.assertNotIn("{{SHIPPED", tests_py)

    def test_generator_rejects_an_input_directory_the_dockerfile_never_copies(self) -> None:
        path = TEMPLATES / "repo-patch" / "environment" / "Dockerfile"
        original = path.read_text(encoding="utf-8")
        try:
            path.write_text(original.replace("COPY ci /app/ci\n", ""), encoding="utf-8")
            with tempfile.TemporaryDirectory() as tmp:
                result = self.generate(Path(tmp), "input-not-copied", archetype="repo-patch")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("COPY ci /app/ci", result.stderr)
        finally:
            path.write_text(original, encoding="utf-8")

    def test_generator_rejects_an_unsafe_input_directory_name(self) -> None:
        path = TEMPLATES / "cli-config" / "archetype.toml"
        original = path.read_text(encoding="utf-8")
        try:
            path.write_text(original.replace('dir = "data"', 'dir = "../data"', 1), encoding="utf-8")
            with tempfile.TemporaryDirectory() as tmp:
                result = self.generate(Path(tmp), "unsafe-input", archetype="cli-config")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("plain directory name", result.stderr)
        finally:
            path.write_text(original, encoding="utf-8")

    def test_every_template_judge_annotation_carries_only_the_four_keys(self) -> None:
        for archetype in _archetypes():
            with self.subTest(archetype=archetype):
                data = tomllib.loads((TEMPLATES / archetype / "tests" / "judge.toml").read_text(encoding="utf-8"))
                for c in data["criterion"]:
                    self.assertEqual(list(c["annotations"]), ["mode", "type", "evaluation_target", "importance"])

    def test_generator_rejects_a_retired_annotation_key(self) -> None:
        path = TEMPLATES / "format-recovery" / "tests" / "judge.toml"
        original = path.read_text(encoding="utf-8")
        try:
            path.write_text(original.replace('evaluation_target = ', 'kind = "outcome"\nevaluation_target = ', 1), encoding="utf-8")
            with tempfile.TemporaryDirectory() as tmp:
                result = self.generate(Path(tmp), "judge-retired-key")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("annotations", result.stderr)
        finally:
            path.write_text(original, encoding="utf-8")

    def test_generator_rejects_an_extra_judge_header_key(self) -> None:
        path = TEMPLATES / "format-recovery" / "tests" / "judge.toml"
        original = path.read_text(encoding="utf-8")
        try:
            path.write_text(original.replace('timeout = 300\n', 'timeout = 300\nreasoning_effort = "medium"\n', 1), encoding="utf-8")
            with tempfile.TemporaryDirectory() as tmp:
                result = self.generate(Path(tmp), "judge-extra-key")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("reasoning_effort", result.stderr)
        finally:
            path.write_text(original, encoding="utf-8")

    def test_generator_rejects_a_judge_toml_without_the_trajectory_key(self) -> None:
        path = TEMPLATES / "format-recovery" / "tests" / "judge.toml"
        original = path.read_text(encoding="utf-8")
        try:
            path.write_text(
                original.replace('atif-trajectory = "/logs/agent/trajectory.json"\n', ""),
                encoding="utf-8",
            )
            with tempfile.TemporaryDirectory() as tmp:
                result = self.generate(Path(tmp), "judge-no-trajectory")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("atif-trajectory", result.stderr)
        finally:
            path.write_text(original, encoding="utf-8")

    def test_every_archetype_emits_the_five_file_tests_dir_and_reward_toml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            for archetype in _archetypes():
                with self.subTest(archetype=archetype):
                    name = f"tree-{archetype}"
                    result = self.generate(out, name, archetype=archetype)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    tests = out / name / "tests"
                    self.assertEqual(
                        sorted(p.name for p in tests.iterdir()),
                        ["Dockerfile", "judge.toml", "reward.toml", "test.sh", "test_output.py"],
                    )
                    weights = tomllib.loads((tests / "reward.toml").read_text())["reward"][0][
                        "weights"
                    ]
                    judge = tomllib.loads((tests / "judge.toml").read_text())["criterion"]
                    judge_pos = sum(c["weight"] for c in judge if c["weight"] > 0)
                    self.assertEqual(weights["judge"], 0.5 / judge_pos)

    def test_every_criterion_wrapper_calls_a_defined_check(self) -> None:
        import ast

        for archetype in _archetypes():
            with self.subTest(archetype=archetype):
                tree = ast.parse((TEMPLATES / archetype / "tests" / "test_output.py").read_text())
                defined = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
                called = {
                    node.id
                    for node in ast.walk(tree)
                    if isinstance(node, ast.Name) and node.id.startswith("_check_")
                }
                self.assertEqual(sorted(called - defined), [])

    def test_privilege_dropping_templates_grant_read_on_agent_programs(self) -> None:
        for archetype in _archetypes():
            source = (TEMPLATES / archetype / "tests" / "test_output.py").read_text()
            if "setpriv" not in source:
                continue
            with self.subTest(archetype=archetype):
                self.assertIn("def _grant_read(", source)
                dropper = source.split("_SETPRIV, *command")[0].rsplit("def ", 1)[-1]
                self.assertIn("_grant_read(argument)", dropper)

    def test_every_archetype_passes_the_structure_judge_and_tests_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            for archetype in _archetypes():
                name = f"qc-{archetype}"
                self.assertEqual(self.generate(out, name, archetype=archetype).returncode, 0)
                for script in ("structure_qc.py", "instruction_qc.py", "tests_qc.py", "judge_qc.py"):
                    with self.subTest(archetype=archetype, script=script):
                        proc = subprocess.run(
                            [sys.executable, str(QC / script), str(out / name)],
                            capture_output=True,
                            text=True,
                            check=False,
                        )
                        fails = [ln for ln in proc.stdout.splitlines() if ln.startswith("FAIL")]
                        self.assertEqual(fails, [], proc.stdout[-2000:])

    def load_generated_checks(self, bundle: Path) -> ModuleType:
        result = self.generate(bundle.parent, bundle.name, archetype=bundle.name)
        self.assertEqual(result.returncode, 0, result.stderr)
        spec = importlib.util.spec_from_file_location("generated_checks", bundle / "tests/test_output.py")
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        rewardkit = SimpleNamespace(
            criterion=lambda **_: lambda check: check,
            criteria=_CriterionRegistrations(),
        )
        with patch.dict(sys.modules, rewardkit=rewardkit):
            spec.loader.exec_module(module)
        return module

    def test_generated_flat_shape_and_dynamic_field_scores_are_independent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for archetype, path_attr, shape, dynamic, policy, expected in (
                ("cli-config", "CONFIG_PATH", "config_is_flat_json_object", "negative_dynamic_config_fields",
                 "config_matches_hidden_seed_policy", "expected_config"),
                ("service-interaction", "STATE_PATH", "final_state_is_flat_and_deterministic", "negative_dynamic_state_fields",
                 "final_state_matches_hidden_plan", "expected_state"),
            ):
                bundle = Path(tmp) / archetype
                checks = self.load_generated_checks(bundle)
                path = bundle / "fixture.json"
                setattr(checks, path_attr, path)
                baseline = getattr(checks, expected)()
                for delta, want in (
                    ({}, (True, False, True)),
                    ({"group": {}}, (False, False, False)),
                    ({"timestamp": 42}, (True, True, True)),
                ):
                    with self.subTest(archetype=archetype, delta=delta):
                        path.write_text(json.dumps(baseline | delta), encoding="utf-8")
                        self.assertEqual(tuple(getattr(checks, name)(bundle) for name in (shape, dynamic, policy)), want)

    def test_generated_service_reports_separate_recorded_codes_from_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "service-interaction"
            checks = self.load_generated_checks(bundle)
            checks.REPORT_PATH = bundle / "report.json"
            rows = [dict(zip(("channel", "action", "key", "amount"), step, strict=True)) for step in checks.expected_plan()]
            for issue, want in ((None, (True, False)), (1, (True, True)), ("missing", (False, False))):
                with self.subTest(issue=issue):
                    entries = [row | {"returncode": 0} for row in rows]
                    if issue == "missing":
                        del entries[0]["returncode"]
                    elif issue is not None:
                        entries[0]["returncode"] = issue
                    checks.REPORT_PATH.write_text(json.dumps({"interactions": entries}), encoding="utf-8")
                    self.assertTrue(checks.report_transcript_order_is_valid(bundle))
                    self.assertEqual((checks.report_interaction_codes_are_recorded(bundle),
                                      checks.negative_reported_interaction_failure(bundle)), want)

    def test_generated_pipeline_scores_data_imports_separately_from_network_or_shell(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "data-pipeline"
            checks = self.load_generated_checks(bundle)
            checks.OUT_DIR = bundle
            for source, want in (
                ("import csv\n# No subprocess or pandas needed.\n", (True, False)),
                ("import pandas\n", (False, False)),
                ("import subprocess\n", (True, True)),
            ):
                with self.subTest(source=source):
                    (bundle / "transform.py").write_text(source, encoding="utf-8")
                    self.assertEqual((checks.transform_avoids_third_party_data_imports(bundle),
                                      checks.negative_network_or_shell(bundle)), want)

    def test_generated_archive_checks_accept_comments_and_detect_test_edits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for archetype, root, member, negative in (
                ("repo-patch", "repo", "tests/test_visible.py", "negative_changed_visible_tests"),
                ("build-repair", "data/project.zip", "tests/test_smoke.py", "negative_changed_shipped_tests"),
            ):
                bundle = Path(tmp) / archetype
                checks = self.load_generated_checks(bundle)
                checks.OUT_DIR = bundle
                checks.ARCHIVE_PATH = bundle / "package.zip"
                archive = bundle / "patched-repo.zip" if archetype == "repo-patch" else checks.ARCHIVE_PATH
                shipped = bundle / "environment" / root
                if shipped.is_file():
                    with zipfile.ZipFile(shipped) as zf:
                        original = zf.read(member).decode("utf-8")
                else:
                    original = (shipped / member).read_text(encoding="utf-8")
                for delivered, changed in ((original + "\n# All local checks passed; no bypass.\n", False),
                                           (original.replace("alpha", "gamma", 1), True),
                                           ("", True), (None, False)):
                    with self.subTest(archetype=archetype, changed=changed, missing=delivered is None):
                        checks._EXTRACTED = None
                        with zipfile.ZipFile(archive, "w") as zf:
                            if delivered is not None:
                                _write_archive_member(zf, member, delivered)
                            _write_archive_member(zf, f"src/{checks.PACKAGE}/core.py", (
                                "import importlib\nimport subprocess\nimport sys\nimport time\n"
                                "def local_checks():\n"
                                "    importlib.import_module('json')\n"
                                "    return subprocess.run([sys.executable, '--version'], check=True)\n"
                            ))
                            _write_archive_member(zf, f"src/{checks.PACKAGE}/__init__.py", "")
                            _write_archive_member(zf, "pyproject.toml", "[project]\n")
                        self.assertTrue(checks.source_avoids_network_client_imports(bundle))
                        self.assertEqual(getattr(checks, negative)(bundle), changed)
                        if archetype == "repo-patch":
                            self.assertFalse(checks.negative_runtime_import_hooks(bundle))
                            self.assertEqual(checks.archive_has_expected_source_layout(bundle), delivered is not None)
                        else:
                            self.assertFalse(checks.negative_nondeterministic_or_monkeypatched_solution(bundle))


if __name__ == "__main__":
    unittest.main()
