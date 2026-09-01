from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "generate_bundle.py"
VALIDATOR = ROOT / "validate_bundle.py"
TEMPLATES = ROOT / "templates"


def _archetypes() -> list[str]:
    return sorted(
        path.name
        for path in TEMPLATES.iterdir()
        if path.is_dir() and (path / "archetype.toml").is_file()
    )


class GeneratorContractTests(unittest.TestCase):
    def generate(
        self,
        output: Path,
        name: str,
        *flags: str,
        archetype: str = "format-recovery",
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

    def test_authors_default_to_empty_list(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = self.generate(Path(tmp), "authors-empty")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = tomllib.loads(
                (Path(tmp) / "authors-empty" / "task.toml").read_text(encoding="utf-8")
            )
            self.assertEqual(data["task"]["authors"], [])

    def test_single_author_email_is_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = self.generate(
                Path(tmp),
                "authors-single",
                "--author",
                "alice@example.com",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            data = tomllib.loads(
                (Path(tmp) / "authors-single" / "task.toml").read_text(encoding="utf-8")
            )
            self.assertEqual(
                data["task"]["authors"],
                [{"name": "alice@example.com", "email": "alice@example.com"}],
            )

    def test_multiple_authors_with_role_notes_are_recorded_in_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = self.generate(
                Path(tmp),
                "authors-multiple",
                "--author",
                "alice@example.com (IB Created)",
                "--author",
                "bob@example.com (Rubric Author)",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            data = tomllib.loads(
                (Path(tmp) / "authors-multiple" / "task.toml").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(
                data["task"]["authors"],
                [
                    {"name": "IB Created", "email": "alice@example.com"},
                    {"name": "Rubric Author", "email": "bob@example.com"},
                ],
            )

    def test_emitted_authors_validate_against_harbor(self) -> None:
        from harbor.models.task.config import PackageInfo

        with tempfile.TemporaryDirectory() as tmp:
            result = self.generate(
                Path(tmp),
                "authors-harbor",
                "--author",
                "alice@example.com (IB Created)",
                "--author",
                "bob@example.com",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            data = tomllib.loads(
                (Path(tmp) / "authors-harbor" / "task.toml").read_text(encoding="utf-8")
            )
            package = PackageInfo(**data["task"])
            self.assertEqual(
                [(a.name, a.email) for a in package.authors],
                [
                    ("IB Created", "alice@example.com"),
                    ("bob@example.com", "bob@example.com"),
                ],
            )

    def test_duplicate_author_emails_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = self.generate(
                Path(tmp),
                "authors-duplicate",
                "--author",
                "alice@example.com",
                "--author",
                "alice@example.com (Second Time)",
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("author", result.stderr.lower())

    def test_malformed_author_entry_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = self.generate(
                Path(tmp),
                "authors-malformed",
                "--author",
                "not-an-email",
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("author", result.stderr.lower())

    def test_every_template_rubric_has_at_least_three_instruction_following(
        self,
    ) -> None:
        for archetype in _archetypes():
            with self.subTest(archetype=archetype):
                rubric_path = TEMPLATES / archetype / "tests" / "rubric.json"
                entries = json.loads(rubric_path.read_text(encoding="utf-8"))
                instruction_following = [
                    entry
                    for entry in entries
                    if entry.get("type") == "instruction following"
                ]
                self.assertGreaterEqual(
                    len(instruction_following),
                    3,
                    f"{archetype} rubric.json has only "
                    f"{len(instruction_following)} 'instruction following' entries",
                )

    def test_generator_rejects_rubric_with_too_few_instruction_following(self) -> None:
        archetype_dir = TEMPLATES / "format-recovery"
        rubric_path = archetype_dir / "tests" / "rubric.json"
        original_rubric = rubric_path.read_text(encoding="utf-8")
        try:
            entries = json.loads(original_rubric)
            for entry in entries:
                if entry["type"] == "instruction following":
                    entry["type"] = "agent behavior"
            rubric_path.write_text(json.dumps(entries, indent=2), encoding="utf-8")
            with tempfile.TemporaryDirectory() as tmp:
                result = self.generate(Path(tmp), "rubric-too-few-if")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("instruction following", result.stderr)
        finally:
            rubric_path.write_text(original_rubric, encoding="utf-8")

    def test_generator_rejects_rubric_missing_a_required_key(self) -> None:
        archetype_dir = TEMPLATES / "format-recovery"
        rubric_path = archetype_dir / "tests" / "rubric.json"
        original_rubric = rubric_path.read_text(encoding="utf-8")
        try:
            entries = json.loads(original_rubric)
            entries[0].pop("score")
            rubric_path.write_text(json.dumps(entries, indent=2), encoding="utf-8")
            with tempfile.TemporaryDirectory() as tmp:
                result = self.generate(Path(tmp), "rubric-missing-key")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("rubric", result.stderr.lower())
        finally:
            rubric_path.write_text(original_rubric, encoding="utf-8")

    def test_emitted_rubric_uses_the_exact_seven_key_shape(self) -> None:
        required_keys = {
            "number",
            "criterion",
            "is_positive",
            "type",
            "evaluation_target",
            "importance",
            "score",
        }
        with tempfile.TemporaryDirectory() as tmp:
            result = self.generate(Path(tmp), "rubric-shape-check")
            self.assertEqual(result.returncode, 0, result.stderr)
            entries = json.loads(
                (Path(tmp) / "rubric-shape-check" / "tests" / "rubric.json").read_text(
                    encoding="utf-8"
                )
            )
            for index, entry in enumerate(entries):
                with self.subTest(index=index, number=entry.get("number")):
                    self.assertEqual(set(entry), required_keys)

    def test_no_template_rubric_uses_state_change_evaluation_target(self) -> None:
        for archetype_dir in sorted(TEMPLATES.iterdir()):
            if not archetype_dir.is_dir():
                continue
            rubric_path = archetype_dir / "tests" / "rubric.json"
            if not rubric_path.exists():
                continue
            entries = json.loads(rubric_path.read_text(encoding="utf-8"))
            offenders = [
                entry["number"]
                for entry in entries
                if entry["evaluation_target"] == "state_change"
            ]
            with self.subTest(archetype=archetype_dir.name):
                self.assertEqual(
                    offenders,
                    [],
                    f"{archetype_dir.name}/tests/rubric.json has state_change "
                    f"rubrics {offenders}; those overlap with test_output.py -- "
                    "use trajectory, final_answer, or user_facing_message",
                )

    def test_generator_rejects_rubric_with_state_change_evaluation_target(
        self,
    ) -> None:
        archetype_dir = TEMPLATES / "format-recovery"
        rubric_path = archetype_dir / "tests" / "rubric.json"
        original_rubric = rubric_path.read_text(encoding="utf-8")
        try:
            entries = json.loads(original_rubric)
            entries[0]["evaluation_target"] = "state_change"
            rubric_path.write_text(json.dumps(entries, indent=2), encoding="utf-8")
            with tempfile.TemporaryDirectory() as tmp:
                result = self.generate(Path(tmp), "rubric-state-change")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("state_change", result.stderr)
            self.assertIn("test_output.py", result.stderr)
        finally:
            rubric_path.write_text(original_rubric, encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
