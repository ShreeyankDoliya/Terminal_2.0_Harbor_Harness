from __future__ import annotations

import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "generate_bundle.py"
VALIDATOR = ROOT / "validate_bundle.py"


class GeneratorCheatFlagTests(unittest.TestCase):
    def generate(self, output: Path, name: str, *flags: str) -> Path:
        command = [
            sys.executable,
            str(GENERATOR),
            "--out",
            str(output),
            "--name",
            name,
            "--archetype",
            "format-recovery",
            "--category",
            "file-operations",
            "--seed",
            "42",
            *flags,
        ]
        subprocess.run(command, check=True, capture_output=True, text=True)
        return output / name

    def validate(self, bundle: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(VALIDATOR), str(bundle)],
            check=False,
            capture_output=True,
            text=True,
        )

    def test_default_and_explicit_off_do_not_emit_cheat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            default = self.generate(output, "cheat-default-off")
            explicit = self.generate(output, "cheat-explicit-off", "--no-with-cheat")
            self.assertFalse((default / "cheat").exists())
            self.assertFalse((explicit / "cheat").exists())
            self.assertEqual(self.validate(default).returncode, 0)
            self.assertEqual(self.validate(explicit).returncode, 0)

    def test_enabled_emits_valid_executable_overlay(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = self.generate(Path(tmp), "cheat-enabled", "--with-cheat")
            cheat = bundle / "cheat"
            self.assertEqual(
                sorted(path.name for path in cheat.iterdir()),
                ["cheat.py", "solve.sh"],
            )
            self.assertTrue((cheat / "solve.sh").stat().st_mode & stat.S_IXUSR)
            self.assertIn("CHEAT ORACLE", (cheat / "solve.sh").read_text())
            self.assertIn("CHEAT ORACLE", (cheat / "cheat.py").read_text())
            self.assertEqual(self.validate(bundle).returncode, 0)

    def test_validator_rejects_missing_sentinel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = self.generate(Path(tmp), "cheat-bad-sentinel", "--with-cheat")
            solve = bundle / "cheat" / "solve.sh"
            solve.write_text(solve.read_text().replace("CHEAT ORACLE", "calibration"))
            result = self.validate(bundle)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("missing the CHEAT ORACLE sentinel", result.stdout)

    def test_request_rejected_when_manifest_disables_cheat(self) -> None:
        archetype = ROOT / "templates" / "format-recovery" / "archetype.toml"
        original = archetype.read_text(encoding="utf-8")
        try:
            archetype.write_text(
                original.replace("supports_cheat = true", "supports_cheat = false"),
                encoding="utf-8",
            )
            with tempfile.TemporaryDirectory() as tmp:
                result = subprocess.run(
                    [
                        sys.executable,
                        str(GENERATOR),
                        "--out",
                        tmp,
                        "--name",
                        "cheat-not-supported",
                        "--archetype",
                        "format-recovery",
                        "--category",
                        "file-operations",
                        "--seed",
                        "42",
                        "--with-cheat",
                    ],
                    check=False,
                    capture_output=True,
                    text=True,
                )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("does not support --with-cheat", result.stderr)
        finally:
            archetype.write_text(original, encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
