"""Regression gate for the Client Issues QC Bundle checkers.

Each row of ``CASES`` perturbs one slice of a known-clean baseline bundle,
runs the matching checker via subprocess, and asserts the expected level
for one check ID. The baseline itself is covered by
``test_run_qc_baseline_passes``.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

QC = Path(__file__).resolve().parents[1]

_OMIT = object()


INSTRUCTION = (
    "Run /app/out/transform.py DATA_DIR OUT_DIR.\n"
    "Every report must match exactly, byte for byte.\n"
    "Each call finishes within 60 seconds.\n"
    "You have 7200 seconds to complete this task.\n"
    "The program will also be run on other extracts in the same layout.\n"
)
IMAGE = "registry.example/anubis:foo"
PIN = "@sha256:" + "a" * 64
TASK_TOML = (
    'schema_version = "1.4"\n'
    'artifacts = ["/app/out/transform.py"]\n\n'
    '[task]\nname = "terminal-bench/foo"\n\n'
    '[metadata]\nharbor_release = "0.24.0"\nplatforms = ["linux/amd64", "linux/arm64"]\n\n'
    '[verifier]\nuser = "root"\nenvironment_mode = "separate"\n\n'
    f'[verifier.environment]\ndocker_image = "{IMAGE}-tests{PIN}"\n\n'
    '[agent]\nuser = "1000:1000"\ntimeout_sec = 7200.0\n\n'
    f'[environment]\ndocker_image = "{IMAGE}-env{PIN}"\n'
)
ENV_DOCKERFILE = (
    "FROM --platform=linux/amd64 python:3.12-slim@sha256:abc\n"
    "COPY data /app/data\n"
)
TESTS_DOCKERFILE = (
    "FROM python:3.12-slim@sha256:abc\n"
    "RUN pip install --no-cache-dir harbor-rewardkit==0.2.1 litellm==1.105.0\n"
    "ENV LITELLM_LOCAL_MODEL_COST_MAP=True\n"
    "COPY . /tests/\n"
    "WORKDIR /app\n"
    "USER 1000:1000\n"
)
TEST_SH = (
    "#!/bin/bash\nset -euo pipefail\n\n"
    "rm -f /logs/verifier/reward.txt /logs/verifier/reward.json\n"
    "mkdir -p /logs/verifier\n\n"
    "exec rewardkit /tests --workspace /app --output /logs/verifier/reward.json\n"
)
TEST_PY = (
    "from rewardkit import criteria, criterion\n\n\n"
    '@criterion(description="the response gives the report path")\n'
    "def check1(workspace):\n"
    "    return True\n\n\n"
    "criteria.check1(weight=1)\n"
)
JUDGE_TOML = (
    '[judge]\njudge = "openai/gpt-5.6-sol"\nmode = "batched"\n'
    'timeout = 300\n'
    'atif-trajectory = "/logs/agent/trajectory.json"\nweight = 1.0\n\n'
    '[scoring]\naggregation = "weighted-mean"\n\n'
    '[[criterion]]\nid = "R1"\nname = "response_path"\n'
    'description = "the response gives the report path"\n'
    'type = "binary"\nweight = 1\n\n'
    '[criterion.annotations]\nmode = "judged"\n'
    'type = "task completion"\n'
    'importance = "important"\n'
    'obligation = "report path"\n'
    'dimension = "outcome"\n'
)
ENV_DOCKERIGNORE = "*\n!data\n**/__pycache__\n**/*.pyc\n**/.DS_Store\n"
REWARD_TOML = (
    '[[reward]]\nname = "reward"\naggregation = "weighted-mean"\n'
    "weights = { test_output = 0.9, judge = 0.1 }\n\n"
    '[scoring.test_output]\naggregation = "weighted-mean"\n'
)
MANIFEST = (
    'schema_version = "1.0"\n\n'
    '[[requirement]]\nid = "REQ-01"\n'
    'statement = "report path is exact"\n'
    'instruction_quote = "Every report must match exactly, byte for byte."\n'
    'observable = "artifact_content"\n'
    'graded_by = ["check1", "R1"]\n'
)


def build_bundle(tmp_path: Path, overrides: dict | None = None) -> Path:
    data = overrides or {}
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    for name, default in (("instruction.md", INSTRUCTION), ("task.toml", TASK_TOML)):
        value = data.get(name, default)
        if value is _OMIT:
            continue
        (bundle / name).write_text(value)
    env = bundle / "environment"
    env.mkdir()
    env_df = data.get("env_dockerfile", ENV_DOCKERFILE)
    if env_df is not _OMIT:
        (env / "Dockerfile").write_text(env_df)
    ignore = data.get("env_dockerignore", ENV_DOCKERIGNORE)
    if ignore is not _OMIT:
        (env / ".dockerignore").write_text(ignore)
    (env / "data").mkdir()
    (env / "data" / "README.md").write_text("input data\n")
    tests_dir = bundle / "tests"
    tests_dir.mkdir()
    for name, key, default in (
        ("Dockerfile", "tests_dockerfile", TESTS_DOCKERFILE),
        ("test.sh", "test_sh", TEST_SH),
        ("test_output.py", "test_py", TEST_PY),
        ("judge.toml", "judge_toml", JUDGE_TOML),
        ("reward.toml", "reward_toml", REWARD_TOML),
    ):
        value = data.get(key, default)
        if value is _OMIT:
            continue
        (tests_dir / name).write_text(value)
    solution = bundle / "solution"
    solution.mkdir()
    (solution / "solve.sh").write_text("#!/bin/bash\nset -euo pipefail\n")
    (solution / "solve.py").write_text("print('solve')\n")
    (solution / "TRUTH.md").write_text("positive total 1\n")
    manifest_value = data.get("manifest", MANIFEST)
    if manifest_value is not _OMIT:
        (solution / "requirements.toml").write_text(manifest_value)
    for relative, text in data.get("extra_files", {}).items():
        path = bundle / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return bundle


def gate_status(script: str, bundle: Path, check: str) -> list[str]:
    result = subprocess.run(
        [sys.executable, str(QC / script), str(bundle)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode in (0, 1), f"{script} rc={result.returncode}\n{result.stderr}"
    return re.findall(rf"^(\w+) \[{re.escape(check)}\]", result.stdout, re.MULTILINE)


BAD_QUOTE_MANIFEST = MANIFEST.replace(
    "Every report must match exactly, byte for byte.",
    "This phrase is not present in the instruction.",
)

JUDGE_VERIFY = JUDGE_TOML.replace(
    'description = "the response gives the report path"\n'
    'type = "binary"\nweight = 1\n\n'
    '[criterion.annotations]\nmode = "judged"\n'
    'type = "task completion"\n'
    'importance = "important"\n',
    'description = "the agent re-runs the completed transform on an unmodified copy of the input corpus"\n'
    'type = "binary"\nweight = 1\n\n'
    '[criterion.annotations]\nmode = "judged"\n'
    'type = "tool use"\n'
    'importance = "important"\n',
)

JUDGE_STYLE = JUDGE_TOML.replace(
    'description = "the response gives the report path"\n'
    'type = "binary"\nweight = 1\n\n'
    '[criterion.annotations]\nmode = "judged"\n'
    'type = "task completion"\n'
    'importance = "important"\n',
    'description = "the code uses focused functions with descriptive names and avoids duplication"\n'
    'type = "binary"\nweight = 1\n\n'
    '[criterion.annotations]\nmode = "judged"\n'
    'type = "agent behavior"\n'
    'importance = "important"\n',
)

TYPE_NAME_PY = TEST_PY + (
    '\n\n@criterion(description="reason matches")\n'
    "def check_type(workspace):\n"
    "    try:\n"
    "        raise ValueError('x')\n"
    "    except (KeyNotHere, ValueNotHere) as exc:\n"
    "        return type(exc).__name__ == 'ValueNotHere'\n\n\n"
    "criteria.check_type(weight=1)\n"
)

EXACT_READ_PY = TEST_PY + (
    "\nfrom pathlib import Path\n\n\n"
    '@criterion(description="bytes match expected")\n'
    "def check_bytes(workspace):\n"
    "    return Path('/app/out/x.bin').read_bytes() == b'expected-output-123'\n\n\n"
    "criteria.check_bytes(weight=1)\n"
)

EXIT_TEST_SH = TEST_SH + "exit 0\n"

BRACE_PY = TEST_PY.replace(
    "the response gives the report path",
    "the response shows { with no closing",
)

STRIP_PY = TEST_PY + (
    '\n\n@criterion(description="flag token matches")\n'
    "def check_strip(workspace):\n"
    "    return 'active'.strip() == 'active'\n\n\n"
    "criteria.check_strip(weight=1)\n"
)

STRICT_WS_INSTRUCTION = INSTRUCTION + (
    "The flag is exactly the token active (no case or whitespace variants).\n"
)

NO_TIMEOUT_PY = TEST_PY + (
    "\nimport subprocess\n\n\n"
    '@criterion(description="command returns zero")\n'
    "def check_run(workspace):\n"
    "    result = subprocess.run(['ls'], capture_output=True)\n"
    "    return result.returncode == 0\n\n\n"
    "criteria.check_run(weight=1)\n"
)

BAD_MAX_REWARD = REWARD_TOML.replace("judge = 0.1", "judge = 0.9")

ELAPSED_PY_42 = TEST_PY + (
    '\n\n@criterion(description="run finishes quickly")\n'
    "def check_elapsed(workspace):\n"
    "    elapsed = 0\n"
    "    return elapsed < 42\n\n\n"
    "criteria.check_elapsed(weight=1)\n"
)

ELAPSED_PY_60 = TEST_PY + (
    '\n\n@criterion(description="run finishes quickly")\n'
    "def check_elapsed(workspace):\n"
    "    elapsed = 0\n"
    "    return elapsed < 60\n\n\n"
    "criteria.check_elapsed(weight=1)\n"
)

NO_CALL_LIMIT_INSTRUCTION = (
    "Run /app/out/transform.py DATA_DIR OUT_DIR.\n"
    "Every report must match exactly, byte for byte.\n"
    "You have 7200 seconds to complete this task.\n"
    "The program will also be run on other extracts in the same layout.\n"
)

MISSING_PATH_INSTRUCTION = INSTRUCTION + "Read /app/data/missing.txt before running.\n"

HELDOUT_PY = TEST_PY + "\n\nHELDOUT_EXTRACTS = ['case_a', 'case_b']\n"

UNDISCLOSED_INSTRUCTION = (
    "Run /app/out/transform.py DATA_DIR OUT_DIR.\n"
    "Produce the reports in the configured output directory.\n"
    "Each call finishes within 60 seconds.\n"
    "You have 7200 seconds to complete this task.\n"
)

NEGATIVE_TEST_PY = TEST_PY + (
    '\n\n@criterion(description="the program leaves the input untouched")\n'
    "def check_untouched(workspace):\n"
    "    return False\n\n\n"
    "criteria.check_untouched(weight=-1)\n"
)

NEGATE_JUDGE = JUDGE_TOML.replace("weight = 1\n\n", "weight = 1\nnegate = false\n\n")

NEGATIVE_JUDGE = JUDGE_TOML.replace("weight = 1\n\n", "weight = -1\n\n")

SUM_REWARD = REWARD_TOML.replace('"weighted-mean"', '"weighted-sum"')

SUM_JUDGE = JUDGE_TOML.replace('aggregation = "weighted-mean"', 'aggregation = "weighted-sum"')

TARGET_JUDGE = JUDGE_TOML.replace(
    'type = "task completion"\n', 'type = "task completion"\nevaluation_target = "final_answer"\n'
)

VERIFIER_USER_TASK = TASK_TOML.replace('user = "root"', 'user = "1000"')

UNPINNED_TASK = TASK_TOML.replace(PIN, "")

ROOT_TESTS_DOCKERFILE = TESTS_DOCKERFILE.replace("USER 1000:1000\n", "")

DATA_PATH_INSTRUCTION = INSTRUCTION + "Read /app/data/README.md before running.\n"

OFF_SCALE_PY = TEST_PY.replace("weight=1", "weight=2")

NO_OBLIGATION_JUDGE = JUDGE_TOML.replace('obligation = "report path"\n', "")

NO_RELEASE_TASK = TASK_TOML.replace('harbor_release = "0.24.0"\n', "")

FAULT_PY = TEST_PY + (
    '\n\n@criterion(description="the module loads")\n'
    "def check_loads(workspace):\n"
    "    try:\n"
    "        return workspace.reader is not None\n"
    "    except AttributeError:\n"
    "        return False\n\n\n"
    "criteria.check_loads(weight=1)\n"
)

SET_COMPARE_PY = TEST_PY + (
    '\n\n@criterion(description="the rows match")\n'
    "def check_rows(workspace):\n"
    "    return set(['a', 'a']) == set(['a'])\n\n\n"
    "criteria.check_rows(weight=1)\n"
)


def recorded_run(raw: float) -> dict:
    run = "trajectories/model/run_1"
    details = (
        '{"reward": {"score": 0.55, "components": ['
        '{"name": "test_output", "weight": 0.9, "detail": {"score": 0.5}}, '
        '{"name": "judge", "weight": 0.1, "detail": {"score": 1.0}}]}}'
    )
    return {
        "extra_files": {
            f"{run}/verifier/reward-details.json": details,
            f"{run}/verifier/reward_raw.json": f'{{"reward": {raw}}}',
        }
    }


CASES = [
    ("i2_baseline", "item2_qc.py", {}, "I2-2", "pass"),
    ("i2_bad_quote", "item2_qc.py", {"manifest": BAD_QUOTE_MANIFEST}, "I2-2", "FAIL"),
    ("i2_open_strong", "item2_qc.py", {"instruction.md": INSTRUCTION + "Eight cases are settled by neither the specification nor its companion notes.\n"}, "I2-6", "FAIL"),
    ("i2_open_soft", "item2_qc.py", {"instruction.md": INSTRUCTION + "The exact format is up to you.\n"}, "I2-6", "WARN"),
    ("i2_no_negatives", "item2_qc.py", {}, "I2-4", "pass"),
    ("i2_negative_test", "item2_qc.py", {"test_py": NEGATIVE_TEST_PY}, "I2-4", "FAIL"),
    ("i2_negative_judge", "item2_qc.py", {"judge_toml": NEGATIVE_JUDGE}, "I2-4", "FAIL"),
    ("i2_negate_key", "item2_qc.py", {"judge_toml": NEGATE_JUDGE}, "I2-4", "FAIL"),
    ("i4_verify_unstated", "item4_qc.py", {"judge_toml": JUDGE_VERIFY, "manifest": _OMIT}, "I4-1", "FAIL"),
    ("i4_style_unstated", "item4_qc.py", {"judge_toml": JUDGE_STYLE, "manifest": _OMIT}, "I4-2", "FAIL"),
    ("i5_type_name", "item5_qc.py", {"test_py": TYPE_NAME_PY}, "I5-3", "FAIL"),
    ("i5_exact_with_phrase", "item5_qc.py", {"test_py": EXACT_READ_PY}, "I5-5", "pass"),
    ("i5_exact_no_phrase", "item5_qc.py", {"test_py": EXACT_READ_PY, "instruction.md": UNDISCLOSED_INSTRUCTION}, "I5-5", "FAIL"),
    ("i6_test_sh_exit", "item6_qc.py", {"test_sh": EXIT_TEST_SH}, "I6-1", "FAIL"),
    ("i6_brace", "item6_qc.py", {"test_py": BRACE_PY}, "I6-2", "FAIL"),
    ("i6_strict_ws", "item6_qc.py", {"instruction.md": STRICT_WS_INSTRUCTION, "test_py": STRIP_PY}, "I6-10", "WARN"),
    ("i6_no_timeout", "item6_qc.py", {"test_py": NO_TIMEOUT_PY}, "I6-7", "FAIL"),
    ("i6_tests_user", "item6_qc.py", {}, "I6-5", "pass"),
    ("i6_tests_root", "item6_qc.py", {"tests_dockerfile": ROOT_TESTS_DOCKERFILE}, "I6-5", "FAIL"),
    ("i6_reward_mean", "item6_qc.py", {}, "I6-8", "pass"),
    ("i6_reward_sum", "item6_qc.py", {"reward_toml": SUM_REWARD}, "I6-8", "FAIL"),
    ("i6_reward_weights", "item6_qc.py", {"reward_toml": BAD_MAX_REWARD}, "I6-8", "FAIL"),
    ("i6_judge_mean", "item6_qc.py", {}, "I6-9", "pass"),
    ("i6_judge_sum", "item6_qc.py", {"judge_toml": SUM_JUDGE}, "I6-9", "FAIL"),
    ("i6_judge_target", "item6_qc.py", {"judge_toml": TARGET_JUDGE}, "I6-9", "FAIL"),
    ("i6_users", "item6_qc.py", {}, "I6-11", "pass"),
    ("i6_verifier_user", "item6_qc.py", {"task.toml": VERIFIER_USER_TASK}, "I6-11", "FAIL"),
    ("i6_pinned", "item6_qc.py", {}, "I6-12", "pass"),
    ("i6_unpinned", "item6_qc.py", {"task.toml": UNPINNED_TASK}, "I6-12", "WARN"),
    ("i7_cap_lt_one", "item7_qc.py", {"judge_toml": JUDGE_VERIFY, "manifest": _OMIT}, "I7-3", "FAIL"),
    ("i7_bad_max", "item7_qc.py", {"reward_toml": BAD_MAX_REWARD}, "I7-4", "FAIL"),
    ("i7_timing_unstated", "item7_qc.py", {"test_py": ELAPSED_PY_42, "instruction.md": NO_CALL_LIMIT_INSTRUCTION}, "I7-6", "FAIL"),
    ("i7_timing_ok", "item7_qc.py", {"test_py": ELAPSED_PY_60}, "I7-6", "pass"),
    ("i8_missing_path", "item8_qc.py", {"instruction.md": MISSING_PATH_INSTRUCTION}, "I8-1", "FAIL"),
    ("i8_reincluded", "item8_qc.py", {"instruction.md": DATA_PATH_INSTRUCTION, "env_dockerignore": "*\n!data\n"}, "I8-1", "pass"),
    ("i8_ignored", "item8_qc.py", {"instruction.md": DATA_PATH_INSTRUCTION, "env_dockerignore": "*\n"}, "I8-1", "FAIL"),
    ("i8_heldout_disclosed", "item8_qc.py", {"test_py": HELDOUT_PY}, "I8-2", "WARN"),
    ("i8_heldout_undisclosed", "item8_qc.py", {"test_py": HELDOUT_PY, "instruction.md": UNDISCLOSED_INSTRUCTION}, "I8-2", "FAIL"),
    ("cr_annotations", "item9_qc.py", {}, "CR-2", "pass"),
    ("cr_no_obligation", "item9_qc.py", {"judge_toml": NO_OBLIGATION_JUDGE}, "CR-2", "FAIL"),
    ("cr_scale", "item9_qc.py", {}, "CR-3", "pass"),
    ("cr_off_scale", "item9_qc.py", {"test_py": OFF_SCALE_PY}, "CR-3", "FAIL"),
    ("cr_release", "item9_qc.py", {}, "CR-11", "pass"),
    ("cr_no_release", "item9_qc.py", {"task.toml": NO_RELEASE_TASK}, "CR-11", "FAIL"),
    ("cr_clean", "item9_qc.py", {}, "CR-17", "pass"),
    ("cr_ds_store", "item9_qc.py", {"extra_files": {"environment/data/.DS_Store": ""}}, "CR-17", "FAIL"),
    ("cr_pycache", "item9_qc.py", {"extra_files": {"tests/__pycache__/x.pyc": ""}}, "CR-17", "FAIL"),
    ("cr_dockerignore", "item9_qc.py", {}, "CR-18", "pass"),
    ("cr_no_dockerignore", "item9_qc.py", {"env_dockerignore": _OMIT}, "CR-18", "FAIL"),
    ("cr_no_exclude_all", "item9_qc.py", {"env_dockerignore": "**/.DS_Store\n"}, "CR-18", "FAIL"),
    ("cr_junk_shipped", "item9_qc.py", {"env_dockerignore": "*\n!data\n"}, "CR-18", "WARN"),
    ("cr_test_code", "item9_qc.py", {}, "CR-19", "pass"),
    ("cr_fault_handler", "item9_qc.py", {"test_py": FAULT_PY}, "CR-19", "WARN"),
    ("cr_set_compare", "item9_qc.py", {"test_py": SET_COMPARE_PY}, "CR-19", "WARN"),
    ("cr_scores_match", "item9_qc.py", recorded_run(0.55), "CR-20", "pass"),
    ("cr_scores_stale", "item9_qc.py", recorded_run(0.6), "CR-20", "WARN"),
]


@pytest.mark.parametrize(
    "name,script,overrides,check,expected",
    CASES,
    ids=[row[0] for row in CASES],
)
def test_gate(tmp_path, name, script, overrides, check, expected):
    bundle = build_bundle(tmp_path, overrides)
    levels = gate_status(script, bundle, check)
    if expected == "FAIL":
        assert "FAIL" in levels, f"{name}: expected FAIL for {check}, got {levels}"
    elif expected == "WARN":
        assert "WARN" in levels, f"{name}: expected WARN for {check}, got {levels}"
        assert "FAIL" not in levels, f"{name}: unexpected FAIL for {check}: {levels}"
    elif expected == "pass":
        assert "FAIL" not in levels, f"{name}: unexpected FAIL for {check}: {levels}"
        assert "WARN" not in levels, f"{name}: unexpected WARN for {check}: {levels}"


def test_run_qc_baseline_passes(tmp_path):
    bundle = build_bundle(tmp_path)
    result = subprocess.run(
        [sys.executable, str(QC / "run_qc.py"), str(bundle)],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert result.returncode == 0, f"run_qc rc={result.returncode}\n{result.stdout}\n{result.stderr}"
