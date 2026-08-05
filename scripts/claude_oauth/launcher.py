"""Host-side launcher for the Claude Code OAuth bridge.

The bridge (``claude_oauth.bridge``) is an Anthropic-compatible FastAPI proxy
that swaps an inbound stub API key for this host's Claude Code *subscription*
OAuth token (macOS Keychain / ``~/.claude/.credentials.json``) before forwarding
to ``api.anthropic.com``. That is what lets an Anubis pilot bill trajectory
generation against a Max/Pro plan instead of a metered API key.

Anubis runs agents inside hermetic Docker containers via Harbor, so the bridge
listens on the host and must be reachable from those containers. This module:

  * starts ``python -m claude_oauth`` as a subprocess on a free port,
  * blocks until ``/healthz`` answers (or the process dies on a creds error),
  * exposes ``container_base_url`` — what the in-container Claude Code CLI
    points ``ANTHROPIC_BASE_URL`` at,
  * tears the subprocess down on exit, including on SIGINT/SIGTERM.

Two ways to use it. As a context manager::

    with ClaudeOAuthBridge() as bridge:
        os.environ["ANTHROPIC_BASE_URL"] = bridge.container_base_url
        os.environ["ANTHROPIC_API_KEY"] = bridge.stub_api_key
        ...  # harbor run --agent claude-code ...

Or as a command wrapper, which is what ``scripts/run-with-subscription.sh``
uses so there is exactly one lifecycle implementation::

    python -m claude_oauth.launcher -- harbor run --agent claude-code ...
"""

from __future__ import annotations

import argparse
import contextlib
import logging
import os
import platform
import secrets
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Sequence
from urllib.error import URLError
from urllib.request import urlopen

logger = logging.getLogger(__name__)

# Hostname a Docker Desktop container uses to reach a service on the host
# loopback. On Docker Desktop (macOS/Windows) this resolves out of the box.
DESKTOP_HOST_ALIAS = "host.docker.internal"

# Env vars the bridge subprocess and its clients agree on.
ENV_SECRET = "ANUBIS_CC_BRIDGE_SECRET"
ENV_BIND = "ANUBIS_CC_BRIDGE_BIND"
ENV_PORT = "ANUBIS_CC_BRIDGE_PORT"
ENV_HOST_ALIAS = "ANUBIS_CC_BRIDGE_HOST_ALIAS"


class BridgeStartupError(RuntimeError):
    """The bridge could not be started or did not become healthy."""


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _package_parent() -> Path:
    """Directory to run the subprocess from so ``-m claude_oauth`` imports.

    This file is ``<repo>/scripts/claude_oauth/launcher.py``; the parent of the
    package (``<repo>/scripts``) is what must be on ``sys.path``.
    """
    return Path(__file__).resolve().parents[1]


def _docker_bridge_gateway() -> str | None:
    """Gateway IP of Docker's default bridge network, or None.

    On native Linux ``host.docker.internal`` is not populated unless the
    container was created with ``--add-host=host.docker.internal:host-gateway``,
    which Harbor's compose files do not do. The gateway address of the default
    bridge (typically ``172.17.0.1``) is an address *on the host*, so a
    container can reach a host service bound to ``0.0.0.0`` through it.
    """
    try:
        result = subprocess.run(
            [
                "docker",
                "network",
                "inspect",
                "bridge",
                "-f",
                "{{range .IPAM.Config}}{{.Gateway}}{{end}}",
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    gateway = result.stdout.strip().split()
    return gateway[0] if gateway else None


def default_container_host() -> str:
    """Best hostname for reaching the host bridge from inside a container.

    Explicit ``ANUBIS_CC_BRIDGE_HOST_ALIAS`` always wins. Docker Desktop
    (macOS/Windows) gets ``host.docker.internal``. Native Linux falls back to
    the default-bridge gateway IP; if that cannot be determined we still return
    the Desktop alias so the failure surfaces as a clear DNS error rather than
    a silent misroute.
    """
    override = os.environ.get(ENV_HOST_ALIAS, "").strip()
    if override:
        return override
    if platform.system() == "Linux":
        gateway = _docker_bridge_gateway()
        if gateway:
            return gateway
        logger.warning(
            "Could not determine the Docker bridge gateway on this Linux host; "
            "falling back to %s. If the agent container cannot resolve it, set "
            "%s to the host IP reachable from the container.",
            DESKTOP_HOST_ALIAS,
            ENV_HOST_ALIAS,
        )
    return DESKTOP_HOST_ALIAS


def default_bind_host() -> str:
    """Address the bridge binds on.

    Loopback everywhere Docker Desktop proxies ``host.docker.internal`` to the
    host loopback. Native Linux containers arrive over the docker gateway, so
    loopback-only would refuse them — bind all interfaces there. The shared
    secret (not the bind address) is what keeps the subscription private.
    """
    override = os.environ.get(ENV_BIND, "").strip()
    if override:
        return override
    return "0.0.0.0" if platform.system() == "Linux" else "127.0.0.1"


class ClaudeOAuthBridge:
    """Owns a bridge subprocess for the lifetime of a pilot run."""

    def __init__(
        self,
        *,
        port: int | None = None,
        host: str | None = None,
        container_host: str | None = None,
        startup_timeout: float = 45.0,
        log_level: str = "info",
        bridge_secret: str | None = None,
    ) -> None:
        self.host = host or default_bind_host()
        env_port = os.environ.get(ENV_PORT, "").strip()
        self.port = port or (int(env_port) if env_port else _find_free_port())
        self.container_host = container_host or default_container_host()
        self.startup_timeout = startup_timeout
        self.log_level = log_level
        # The shared secret is the only thing standing between a co-tenant
        # process and this subscription. Generated per run unless pinned.
        self.bridge_secret = (
            bridge_secret or os.environ.get(ENV_SECRET, "").strip() or secrets.token_urlsafe(24)
        )
        self._proc: subprocess.Popen[str] | None = None

    @property
    def stub_api_key(self) -> str:
        """What a client presents as ``ANTHROPIC_API_KEY``.

        Equal to the bridge secret: the bridge authenticates the caller with it,
        strips it, and forwards the real OAuth bearer upstream.
        """
        return self.bridge_secret

    @property
    def base_url(self) -> str:
        """Host-side URL, for preflight and host-run clients."""
        loopback = "127.0.0.1" if self.host in ("0.0.0.0", "::") else self.host
        return f"http://{loopback}:{self.port}"

    @property
    def container_base_url(self) -> str:
        """URL an in-container process uses to reach the bridge."""
        return f"http://{self.container_host}:{self.port}"

    def client_env(self) -> dict[str, str]:
        """Env vars to hand a Harbor-run ``claude-code`` agent."""
        return {
            "ANTHROPIC_BASE_URL": self.container_base_url,
            "ANTHROPIC_API_KEY": self.stub_api_key,
        }

    def _subprocess_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env.setdefault("PYTHONUNBUFFERED", "1")
        env[ENV_SECRET] = self.bridge_secret
        parent = str(_package_parent())
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{parent}{os.pathsep}{existing}" if existing else parent
        return env

    def preflight(self) -> None:
        """Load (and if needed refresh) the OAuth token before starting.

        Fails fast with the subprocess output rather than letting every trial
        die against a dead upstream.
        """
        result = subprocess.run(
            [sys.executable, "-m", "claude_oauth", "--check"],
            cwd=str(_package_parent()),
            capture_output=True,
            text=True,
            timeout=60,
            env=self._subprocess_env(),
        )
        if result.returncode != 0:
            detail = (result.stderr.strip() or result.stdout.strip()) or "(no output)"
            raise BridgeStartupError(
                "Claude Code subscription credentials could not be loaded. Log in "
                "with the `claude` CLI on this host first, or run "
                "`scripts/anubis-auth setup`.\n"
                f"bridge --check said:\n{detail}"
            )
        logger.info("Credentials preflight OK: %s", result.stdout.strip())

    def start(self) -> "ClaudeOAuthBridge":
        self.preflight()
        logger.info(
            "Starting Claude Code OAuth bridge on %s (containers reach it at %s)",
            self.base_url,
            self.container_base_url,
        )
        self._proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "claude_oauth",
                "--host",
                self.host,
                "--port",
                str(self.port),
                "--log-level",
                self.log_level,
            ],
            cwd=str(_package_parent()),
            env=self._subprocess_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        self._await_ready()
        return self

    def _await_ready(self) -> None:
        deadline = time.monotonic() + self.startup_timeout
        health_url = f"{self.base_url}/healthz"
        last_err: Exception | None = None
        while time.monotonic() < deadline:
            proc = self._proc
            if proc is not None and proc.poll() is not None:
                out = proc.stdout.read() if proc.stdout else ""
                raise BridgeStartupError(
                    f"Bridge exited during startup (code {proc.returncode}):\n{out}"
                )
            try:
                with urlopen(health_url, timeout=2.0) as response:  # noqa: S310 — fixed loopback URL
                    if response.status == 200:
                        logger.info("Bridge ready at %s", self.base_url)
                        return
            except (URLError, OSError, ValueError) as exc:
                last_err = exc  # connection refused while booting
            time.sleep(0.4)
        self.stop()
        raise BridgeStartupError(
            f"Bridge did not become healthy within {self.startup_timeout}s "
            f"(last error: {last_err})"
        )

    def stop(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            with contextlib.suppress(Exception):
                proc.wait(timeout=5)
        logger.info("Bridge stopped")

    def __enter__(self) -> "ClaudeOAuthBridge":
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()


def run_with_bridge(command: Sequence[str], **bridge_kwargs: object) -> int:
    """Run ``command`` with the bridge up and its env injected.

    Returns the child's exit code. The bridge is stopped on every exit path,
    including SIGINT/SIGTERM, so a killed pilot never orphans a process holding
    the subscription token.
    """
    if not command:
        raise ValueError("run_with_bridge requires a command to run")

    bridge = ClaudeOAuthBridge(**bridge_kwargs)  # type: ignore[arg-type]
    child: subprocess.Popen[bytes] | None = None

    def _forward(signum: int, _frame: object) -> None:
        if child is not None and child.poll() is None:
            with contextlib.suppress(Exception):
                child.send_signal(signum)

    previous = {
        sig: signal.signal(sig, _forward) for sig in (signal.SIGINT, signal.SIGTERM)
    }
    try:
        bridge.start()
        env = dict(os.environ)
        env.update(bridge.client_env())
        logger.info("ANTHROPIC_BASE_URL=%s", env["ANTHROPIC_BASE_URL"])
        child = subprocess.Popen(list(command), env=env)
        return child.wait()
    finally:
        for sig, handler in previous.items():
            with contextlib.suppress(Exception):
                signal.signal(sig, handler)
        bridge.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m claude_oauth.launcher",
        description=(
            "Start the Claude Code OAuth bridge, run a command with "
            "ANTHROPIC_BASE_URL/ANTHROPIC_API_KEY pointed at it, then tear it down."
        ),
    )
    parser.add_argument("--port", type=int, default=None, help="Bridge port (default: free port)")
    parser.add_argument("--bind", default=None, help="Bind address (default: platform-dependent)")
    parser.add_argument(
        "--container-host",
        default=None,
        help="Hostname containers use to reach the bridge (default: auto-detected)",
    )
    parser.add_argument("--log-level", default="info")
    parser.add_argument(
        "--print-env",
        action="store_true",
        help="Start the bridge, print shell exports, and keep running until interrupted.",
    )
    parser.add_argument(
        "command",
        nargs=argparse.REMAINDER,
        help="Command to run (prefix with --), e.g. -- harbor run --agent claude-code ...",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    command = [a for a in args.command if a != "--"]

    kwargs: dict[str, object] = {
        "port": args.port,
        "host": args.bind,
        "container_host": args.container_host,
        "log_level": args.log_level,
    }

    if args.print_env:
        bridge = ClaudeOAuthBridge(**kwargs)  # type: ignore[arg-type]
        try:
            bridge.start()
            for key, value in bridge.client_env().items():
                print(f"export {key}={value}")
            sys.stdout.flush()
            signal.pause()
        except KeyboardInterrupt:
            return 0
        finally:
            bridge.stop()
        return 0

    if not command:
        parser.error("no command given; pass one after -- (or use --print-env)")

    try:
        return run_with_bridge(command, **kwargs)
    except BridgeStartupError as exc:
        print(f"[bridge] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
