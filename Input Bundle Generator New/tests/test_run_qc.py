from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT.parent)]
from Input_Bundle_QC import run_qc
from validate_bundle import run_semantic


class SharedQCTests(unittest.TestCase):
    def test_runner_collects_all_checks_and_separates_expected_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zip_warning = "WARN [X1] 1 file(s) named like text but read as binary, re-check by hand: source.zip"
            mixed_warning = "WARN [X1] 2 file(s) named like text but read as binary, re-check by hand: source.zip, raw.dat"
            truncated_warning = "WARN [X1] 11 file(s) named like text but read as binary, re-check by hand: source.zip"
            (root / "structure_qc.py").write_text(
                f"print({zip_warning!r}); print({mixed_warning!r}); print({truncated_warning!r})\n",
                encoding="utf-8",
            )
            (root / "instruction_qc.py").write_text("print('FAIL [I1] bad instruction')\n", encoding="utf-8")
            (root / "tests_qc.py").write_text("raise SystemExit(7)\n", encoding="utf-8")
            (root / "traceability_qc.py").write_text(f"print({zip_warning!r})\n", encoding="utf-8")

            with patch.object(run_qc, "QC_ROOT", root):
                results = {result.script: result for result in run_qc.run_qc(root)}

        self.assertEqual(results["structure_qc.py"].expected_warnings, (zip_warning,))
        self.assertEqual(results["structure_qc.py"].warnings, (mixed_warning, truncated_warning))
        self.assertEqual(results["instruction_qc.py"].failures, ("FAIL [I1] bad instruction",))
        self.assertEqual(results["tests_qc.py"].failures, ("exit 7",))
        self.assertIn("checker not found", results["judge_qc.py"].failures[0])
        self.assertEqual(results["traceability_qc.py"].warnings, (zip_warning,))

    def test_semantic_diagnostic_requires_exact_finite_numeric_rewards(self) -> None:
        for nop, post, expected in (
            ("0", "1.0", True),
            ("0.25", "1", False),
            ("-1", "1", False),
            ("1e-999", "1", False),
            ("0", "0.999999999999999999", False),
            ("false", "1", False),
            ("0", "true", False),
            ('"0"', "1", False),
            ("NaN", "1", False),
            ("0", "Infinity", False),
        ):
            with self.subTest(nop=nop, post=post), tempfile.TemporaryDirectory() as tmp:
                bundle = Path(tmp)
                (bundle / "task.toml").write_text("artifacts = []\n", encoding="utf-8")
                rewards = iter((nop, post))

                def simulated_docker(args: list[str], *, capture: bool = False) -> str:
                    return '{"reward": ' + next(rewards) + "}" if capture else ""

                with (
                    patch("validate_bundle.shutil.which", return_value="unused"),
                    patch("validate_bundle._docker_run", side_effect=simulated_docker),
                    patch("validate_bundle.subprocess.run", return_value=subprocess.CompletedProcess([], 0)),
                    patch("sys.stdout"),
                    patch("sys.stderr"),
                ):
                    self.assertIs(run_semantic(bundle), expected)
