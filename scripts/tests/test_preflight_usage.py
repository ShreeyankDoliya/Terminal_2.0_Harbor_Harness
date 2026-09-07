"""The usage gate must refuse a run whose cost cannot be booked.

The failure this guards against is silent: with the wiring wrong a run still
succeeds, the usage record is still written locally, and nothing says the spend
went unbooked. So the gate's own failure would be silent too -- which is why it
is tested rather than trusted.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent
PREFLIGHT = SCRIPTS / "preflight_usage.py"
WRAPPER = SCRIPTS / "run-with-subscription.sh"

#: A fully-wired configuration, supplied explicitly so the test never depends
#: on whatever ~/.anubis/subscription.env happens to hold on this machine.
WIRED = {
    "ANUBIS_USAGE_API_URL": "https://example.invalid/usage",
    "ANUBIS_PROJECT_ID": "ANUBIS",
    "ANUBIS_PROJECT_TYPE": "technical",
    "ANUBIS_TEAM_TYPE": "projects",
    "ANUBIS_BUDGET_TYPE": "rfp",
    "ANUBIS_RFP_SUB_TYPE": "testing",
}


def _run(args, env_overrides, tmp_home):
    env = dict(os.environ)
    # Isolate HOME so subscription.env cannot supply a value the test removed.
    env["HOME"] = str(tmp_home)
    env.update(WIRED)
    for k, v in env_overrides.items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v
    return subprocess.run(args, capture_output=True, text=True, env=env, timeout=120)


@pytest.fixture()
def home(tmp_path):
    (tmp_path / ".anubis").mkdir()
    return tmp_path


class TestPreflight:
    def test_accepts_a_fully_wired_configuration(self, home):
        out = _run([sys.executable, str(PREFLIGHT), "--no-probe"], {}, home)
        assert out.returncode == 0, out.stderr

    @pytest.mark.parametrize("missing", sorted(WIRED))
    def test_refuses_when_any_required_field_is_absent(self, home, missing):
        out = _run([sys.executable, str(PREFLIGHT), "--no-probe"], {missing: None}, home)
        assert out.returncode == 1
        assert missing in out.stderr

    @pytest.mark.parametrize("var,bad", [
        ("ANUBIS_TEAM_TYPE", "bogus"),
        ("ANUBIS_PROJECT_TYPE", "bogus"),
        ("ANUBIS_BUDGET_TYPE", "bogus"),
    ])
    def test_refuses_a_value_odoo_would_reject(self, home, var, bad):
        out = _run([sys.executable, str(PREFLIGHT), "--no-probe"], {var: bad}, home)
        assert out.returncode == 1
        assert var in out.stderr

    def test_refuses_a_url_that_is_not_a_url(self, home):
        out = _run([sys.executable, str(PREFLIGHT), "--no-probe"],
                   {"ANUBIS_USAGE_API_URL": "notaurl"}, home)
        assert out.returncode == 1

    def test_refuses_an_endpoint_that_does_not_answer(self, home):
        # example.invalid never resolves, so this exercises the probe path.
        out = _run([sys.executable, str(PREFLIGHT)], {}, home)
        assert out.returncode == 1
        assert "did not answer" in out.stderr

    def test_failure_names_the_field_and_says_nothing_ran(self, home):
        out = _run([sys.executable, str(PREFLIGHT), "--no-probe"],
                   {"ANUBIS_PROJECT_ID": None}, home)
        assert "ANUBIS_PROJECT_ID" in out.stderr
        assert "no trajectory was run" in out.stderr


@pytest.mark.skipif(not (Path.home() / ".anubis" / "oauth_pool").is_dir(),
                    reason="wrapper reaches the usage gate only once credentials exist")
class TestWrapperGate:
    """The gate is only worth anything if the wrapper actually honours it.

    These use the real HOME: the wrapper checks subscription credentials before
    anything else, so an isolated HOME stops at that earlier gate and never
    reaches this one. The environment still overrides subscription.env, so the
    broken value under test is the one the gate sees.
    """

    def test_real_run_is_refused_when_wiring_is_broken(self):
        out = _run(["bash", str(WRAPPER), "-p", "some-task"],
                   {"ANUBIS_TEAM_TYPE": "bogus"}, Path.home())
        assert out.returncode == 5, out.stdout + out.stderr
        combined = out.stdout + out.stderr
        assert "harbor run" not in combined, "the run must not reach harbor"

    def test_dry_run_reports_but_does_not_block(self):
        # A dry run spends nothing, so gating it would protect nothing; it is
        # also how someone inspects the wiring without committing to a trial.
        out = _run(["bash", str(WRAPPER), "-p", "some-task", "--dry-run"],
                   {"ANUBIS_TEAM_TYPE": "bogus"}, Path.home())
        assert out.returncode != 5

    def test_wrapper_refuses_if_the_preflight_itself_is_missing(self):
        # A gate that silently disappears is worse than no gate, so its absence
        # must fail closed rather than let the run through.
        assert 'exit 5' in WRAPPER.read_text().split(
            "preflight_usage.py is missing")[1][:200]
