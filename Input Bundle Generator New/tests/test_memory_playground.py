from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "generate_bundle.py"
PLAYGROUND = ROOT / "playground.py"
MEMORY = ROOT / "task_memory.py"
AUTHOR = "Ram Lakhan <ram.lakhan@ethara.ai>"
ARCHETYPES = sorted(p.parent.name for p in (ROOT / "templates").glob("*/archetype.toml"))


def _run(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, *args], capture_output=True, text=True, env=env, check=False)


class MemoryLedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = {**os.environ, "IBG_MEMORY": "on", "IBG_MEMORY_PATH": str(self.tmp / "ideas.jsonl")}

    def generate(self, name: str, seed: int, *extra: str) -> subprocess.CompletedProcess[str]:
        return _run([str(GENERATOR), "--out", str(self.tmp), "--name", name, "--archetype", "domain-calculation",
                     "--category", "data-processing", "--seed", str(seed), "--author", AUTHOR, *extra], self.env)

    def rows(self) -> list[dict]:
        return [json.loads(line) for line in (self.tmp / "ideas.jsonl").read_text().splitlines()]

    def test_generation_records_the_idea_without_answers(self) -> None:
        self.assertEqual(self.generate("mem-first", 5).returncode, 0)
        (row,) = self.rows()
        self.assertEqual((row["name"], row["archetype"], row["seed"], row["status"]), ("mem-first", "domain-calculation", 5, "generated"))
        self.assertTrue(row["ideas"]["test_checks"] and row["ideas"]["judge_criteria"])
        self.assertIn("transactions.csv", row["dependency_graph"])
        self.assertGreater(row["input_files"]["data/transactions.csv"]["lines"], 2000)
        self.assertNotIn("expected", json.dumps(row["input_files"]))

    def test_same_archetype_and_seed_is_refused_and_bundle_not_written(self) -> None:
        self.assertEqual(self.generate("mem-first", 5).returncode, 0)
        result = self.generate("mem-second", 5)
        self.assertEqual(result.returncode, 1)
        self.assertIn("same archetype and seed", result.stderr + result.stdout)
        self.assertFalse((self.tmp / "mem-second").exists())
        self.assertEqual(self.generate("mem-second", 5, "--allow-duplicate").returncode, 0)

    def test_force_regeneration_replaces_its_own_row(self) -> None:
        self.assertEqual(self.generate("mem-first", 5).returncode, 0)
        self.assertEqual(self.generate("mem-first", 5, "--force").returncode, 0)
        self.assertEqual([r["name"] for r in self.rows()], ["mem-first"])

    def test_near_duplicate_premise_is_refused(self) -> None:
        premise = "Reconcile the clinic billing extract into exact regional and segment rollups for audit"
        self.assertEqual(self.generate("mem-first", 5, "--description", premise).returncode, 0)
        result = self.generate("mem-second", 6, "--description", premise + ".")
        self.assertEqual(result.returncode, 1)
        self.assertIn("near-duplicate", result.stderr + result.stdout)

    def test_cli_status_and_step10(self) -> None:
        self.assertEqual(self.generate("mem-first", 5).returncode, 0)
        self.assertEqual(_run([str(MEMORY), "set-status", "mem-first", "delivered", "--note", "batch"], self.env).returncode, 0)
        self.assertEqual(_run([str(MEMORY), "record-step10", "mem-first", "--oracle", "1,1,1,1,1", "--nop", "0", "--stub", "0.05"], self.env).returncode, 0)
        (row,) = self.rows()
        self.assertEqual(row["status"], "delivered")
        self.assertTrue(row["step10"]["passed"])
        listing = _run([str(MEMORY), "list"], self.env)
        self.assertIn("mem-first", listing.stdout)


class PlaygroundStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp())
        cls.env = {**os.environ, "IBG_MEMORY": "off"}

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def bundle(self, archetype: str) -> Path:
        name = f"pg-{archetype}"
        target = self.tmp / name
        if not target.exists():
            result = _run([str(GENERATOR), "--out", str(self.tmp), "--name", name, "--archetype", archetype,
                           "--category", "software-engineering", "--seed", "23", "--author", AUTHOR], self.env)
            self.assertEqual(result.returncode, 0, result.stderr)
        return target

    def static(self, bundle: Path) -> dict:
        out = bundle.parent / f"{bundle.name}.json"
        _run([str(PLAYGROUND), str(bundle), "--skip-docker", "--json", str(out)], self.env)
        return json.loads(out.read_text())

    def test_every_archetype_passes_the_static_layer(self) -> None:
        for archetype in ARCHETYPES:
            with self.subTest(archetype=archetype):
                report = self.static(self.bundle(archetype))
                failing = [r for r in report["results"] if r["status"] == "FAIL"]
                self.assertEqual(failing, [])

    def test_ablation_plan_modes(self) -> None:
        sys.path.insert(0, str(ROOT))
        import playground
        bundle = self.bundle("data-pipeline")
        full, total, _ = playground.ablation_plan(bundle, "full")
        sample, total_s, _ = playground.ablation_plan(bundle, "sample")
        off, _, reason = playground.ablation_plan(bundle, "off")
        self.assertEqual(len(full), total)
        self.assertEqual(total_s, total)
        self.assertLessEqual(len(sample), len(playground.input_mounts(bundle)) + playground.SAMPLE_EXTRA)
        self.assertLess(len(sample), total)
        self.assertEqual(sample, playground.ablation_plan(bundle, "sample")[0])
        self.assertEqual(off, [])
        self.assertIn("disabled", reason or "")

    def test_archetype_is_detected_without_truth_md_provenance(self) -> None:
        sys.path.insert(0, str(ROOT))
        import validate_bundle
        for archetype in ARCHETYPES:
            with self.subTest(archetype=archetype):
                bundle = self.bundle(archetype)
                self.assertNotIn("archetype:", (bundle / "solution" / "TRUTH.md").read_text(encoding="utf-8"))
                self.assertEqual(validate_bundle.detect_archetype(bundle), archetype)

    def test_small_inputs_fail_the_size_check(self) -> None:
        bundle = self.bundle("data-pipeline")
        sales = bundle / "environment" / "data" / "sales.csv"
        original = sales.read_text()
        try:
            sales.write_text("\n".join(original.splitlines()[:50]) + "\n")
            report = self.static(bundle)
            size = next(r for r in report["results"] if r["check"] == "A5-input-size")
            self.assertEqual(size["status"], "FAIL")
            self.assertIn("sales.csv", size["detail"])
        finally:
            sales.write_text(original)

    def test_unreferenced_data_file_fails(self) -> None:
        bundle = self.bundle("data-pipeline")
        stray = bundle / "environment" / "data" / "orphan_extract.csv"
        try:
            stray.write_text("a,b\n1,2\n")
            report = self.static(bundle)
            check = next(r for r in report["results"] if r["check"] == "A4-inputs-referenced")
            self.assertEqual(check["status"], "FAIL")
            self.assertIn("orphan_extract.csv", check["detail"])
        finally:
            stray.unlink()


if __name__ == "__main__":
    unittest.main()
