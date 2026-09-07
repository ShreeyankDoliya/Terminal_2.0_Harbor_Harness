#!/usr/bin/env python3
"""Refuse to start a run whose usage will not reach Odoo.

A trajectory costs real subscription quota and takes tens of minutes. If the
usage wiring is wrong the run still succeeds, the record is still written to
``trajectory_usage.json``, and nothing ever says the spend went unbooked --
``ANUBIS_USAGE_API_URL`` being unset is a silent no-op, and a wrong
``ANUBIS_PROJECT_ID`` books the spend against the wrong project just as
silently. Both are only discoverable by someone going to look in Odoo.

This checks, before the run starts, that:

  1. every field the usage record needs is present;
  2. the selection fields hold values Odoo will accept, using the same
     validators ``build_trajectory_usage.py`` will apply after the run, so a
     value that passes here cannot fail there;
  3. the endpoint actually answers.

Exits 0 when a run's usage will be booked, and non-zero with the specific
failure otherwise. Configuration resolves exactly as the submitter resolves it
-- environment first, then ~/.anubis/subscription.env -- so this cannot pass on
a value the submitter would not see.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))


def _load_project_module():
    """Load claude_oauth/project.py without importing the package.

    ``claude_oauth/__init__.py`` pulls in credentials.py, which imports httpx.
    On a fresh clone the bridge venv does not exist yet, so a plain
    ``from claude_oauth.project import ...`` dies with a ModuleNotFoundError
    traceback -- the least useful thing to show someone whose only mistake is
    not having run setup yet.

    project.py is pure stdlib, so loading it by path sidesteps that entirely
    and lets the configuration check work on a bare clone. The endpoint probe
    still needs httpx and reports so itself.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "_anubis_project", _HERE / "claude_oauth" / "project.py")
    if spec is None or spec.loader is None:  # pragma: no cover - packaging bug
        raise Failure(
            "scripts/claude_oauth/project.py is missing",
            "The usage wiring cannot be verified from this checkout.")
    module = importlib.util.module_from_spec(spec)
    # Register before executing: @dataclass resolves annotations through
    # sys.modules[cls.__module__], which is absent for a module loaded by path.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class Failure(Exception):
    """A specific, actionable reason the run must not start."""

    def __init__(self, summary: str, *detail: str) -> None:
        super().__init__(summary)
        self.summary = summary
        self.detail = detail


_project = _load_project_module()
BUDGET_TYPE_ENV = _project.BUDGET_TYPE_ENV
PROJECT_ID_ENV = _project.PROJECT_ID_ENV
PROJECT_TYPE_ENV = _project.PROJECT_TYPE_ENV
RFP_SUB_TYPE_ENV = _project.RFP_SUB_TYPE_ENV
TEAM_TYPE_ENV = _project.TEAM_TYPE_ENV
BudgetContext = _project.BudgetContext
ProjectContext = _project.ProjectContext
_env = _project._env

USAGE_API_URL_ENV = "ANUBIS_USAGE_API_URL"
USAGE_AUTH_HEADER_ENV = "ANUBIS_USAGE_AUTH_HEADER"
USAGE_AUTH_VALUE_ENV = "ANUBIS_USAGE_AUTH_VALUE"
CONF = Path.home() / ".anubis" / "subscription.env"
SETUP_HINT = "see SETUP.md section 2 (config) and section 6 (Odoo)"

#: Probe timeout. Short: this runs before every trajectory, and a slow endpoint
#: is itself worth knowing about before committing to a long run.
PROBE_TIMEOUT_S = 8.0


def _require(name: str) -> str:
    value = _env(name)
    if not value or not value.strip():
        raise Failure(
            f"{name} is not set",
            f"Set it in {CONF}, or export it before the run.",
            SETUP_HINT,
        )
    return value.strip()


def check_config() -> dict[str, str]:
    """Every field the usage record needs, validated as Odoo will see it."""
    url = _require(USAGE_API_URL_ENV)
    if not url.startswith(("http://", "https://")):
        raise Failure(f"{USAGE_API_URL_ENV} is not a URL: {url!r}",
                      "Expected an https:// endpoint.", SETUP_HINT)

    fields = {
        PROJECT_ID_ENV: _require(PROJECT_ID_ENV),
        PROJECT_TYPE_ENV: _require(PROJECT_TYPE_ENV),
        TEAM_TYPE_ENV: _require(TEAM_TYPE_ENV),
        BUDGET_TYPE_ENV: _require(BUDGET_TYPE_ENV),
        RFP_SUB_TYPE_ENV: _require(RFP_SUB_TYPE_ENV),
    }

    # Reuse the submitter's own rule checks rather than restating the allowed
    # values here, so the two can never disagree about what Odoo accepts. Both
    # read the same environment this function just validated as present.
    issues = ProjectContext.from_env().problems() + BudgetContext.from_env().problems()
    if issues:
        raise Failure("configuration holds values Odoo will reject",
                      *(f"  {i}" for i in issues), SETUP_HINT)

    fields[USAGE_API_URL_ENV] = url
    return fields


def probe(url: str) -> str:
    """Confirm the endpoint answers. Returns a one-line status."""
    try:
        import httpx
    except ModuleNotFoundError as exc:
        raise Failure(
            "httpx is not importable, so the endpoint cannot be probed",
            "Run: scripts/anubis-auth setup   (it builds the bridge venv)",
        ) from exc

    header = _env(USAGE_AUTH_HEADER_ENV) or "Authorization"
    value = _env(USAGE_AUTH_VALUE_ENV)
    headers = {header: value} if value else {}

    try:
        # A GET on the create endpoint is not a write. Any HTTP answer proves
        # the host resolves, TLS completes and something is listening; the
        # status code itself is not meaningful for a POST-only route.
        resp = httpx.get(url, headers=headers, timeout=PROBE_TIMEOUT_S,
                         follow_redirects=True)
    except Exception as exc:  # noqa: BLE001 - any transport failure is fatal here
        raise Failure(
            f"the usage endpoint did not answer: {type(exc).__name__}",
            f"  {url}",
            "Check the URL, your network, and whether the service is up.",
            SETUP_HINT,
        ) from exc

    if resp.status_code in (401, 403):
        raise Failure(
            f"the usage endpoint rejected the credential (HTTP {resp.status_code})",
            f"Check {USAGE_AUTH_VALUE_ENV} in {CONF}.",
            SETUP_HINT,
        )
    return f"HTTP {resp.status_code}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-probe", action="store_true",
                    help="validate configuration without contacting the endpoint")
    ap.add_argument("--json", action="store_true", help="machine-readable result")
    a = ap.parse_args(argv)

    try:
        fields = check_config()
        status = "not probed" if a.no_probe else probe(fields[USAGE_API_URL_ENV])
    except Failure as f:
        if a.json:
            print(json.dumps({"ok": False, "summary": f.summary,
                              "detail": list(f.detail)}, indent=2))
        else:
            print("[preflight] usage wiring: FAILED", file=sys.stderr)
            print(f"  {f.summary}", file=sys.stderr)
            for line in f.detail:
                print(f"  {line}", file=sys.stderr)
            print("  no trajectory was run.", file=sys.stderr)
        return 1

    if a.json:
        print(json.dumps({"ok": True, "endpoint": status,
                          "project_id": fields[PROJECT_ID_ENV]}, indent=2))
    else:
        print("[preflight] usage wiring")
        print(f"  {PROJECT_ID_ENV:<24} {fields[PROJECT_ID_ENV]}")
        print(f"  attribution fields       5/5 valid")
        print(f"  endpoint                 {status}")
        print("  OK - usage will be booked to Odoo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
