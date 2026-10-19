"""Kiro OAuth bridge launcher.

Starts the kiro_oauth bridge as a subprocess, waits for it to be healthy, then
execs the user's command with the bridge URL + secret injected as environment.
When the user's command exits, tears the bridge down.

Mirrors scripts/claude_oauth/launcher.py so run-with-kiro-subscription.sh can
drive it the same way run-with-subscription.sh drives the Claude launcher.
"""

from __future__ import annotations

import argparse
import logging
import os
import secrets
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import urllib.error
from typing import Optional

logger = logging.getLogger(__name__)


def find_free_port() -> int:
    """Find an available port on localhost."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("", 0))
        s.listen(1)
        return s.getsockname()[1]


def default_container_host() -> str:
    """Return the hostname a container should use to reach the host.

    - On Docker Desktop (macOS / Windows), `host.docker.internal` is wired by
      the Docker VM. Linux Docker since 20.10 supports it via
      `--add-host=host.docker.internal:host-gateway`, which Harbor sets.
    - On a plain Linux host without that, callers can override via
      ANUBIS_KIRO_BRIDGE_HOST.
    """
    override = os.environ.get("ANUBIS_KIRO_BRIDGE_HOST", "").strip()
    if override:
        return override
    return "host.docker.internal"


def wait_for_health(base_url: str, timeout: int = 30) -> bool:
    """Poll /healthz until healthy or timeout. Uses urllib (stdlib only)."""
    start = time.time()
    while time.time() - start < timeout:
        try:
            req = urllib.request.Request(f"{base_url}/healthz")
            with urllib.request.urlopen(req, timeout=2) as resp:
                if resp.status == 200:
                    body = resp.read().decode("utf-8", errors="replace")
                    if '"healthy"' in body:
                        logger.info(f"Bridge healthy at {base_url}")
                        return True
        except (urllib.error.URLError, OSError, TimeoutError):
            pass
        time.sleep(1)
    logger.error(f"Bridge failed to become healthy after {timeout}s")
    return False


def launch_bridge(
    port: Optional[int] = None,
    bind: str = "127.0.0.1",
    secret: Optional[str] = None,
    timeout: int = 30,
) -> tuple[subprocess.Popen, str, int, str]:
    """Launch kiro_oauth bridge subprocess.

    Returns: (process, base_url, port, secret)
    """
    if port is None:
        port = find_free_port()
    if secret is None:
        secret = os.environ.get("ANUBIS_KIRO_BRIDGE_SECRET") or secrets.token_urlsafe(24)

    base_url = f"http://{bind}:{port}"
    env = os.environ.copy()
    env["ANUBIS_KIRO_BRIDGE_PORT"] = str(port)
    env["ANUBIS_KIRO_BRIDGE_BIND"] = bind
    env["ANUBIS_KIRO_BRIDGE_SECRET"] = secret

    logger.info(f"Launching bridge at {base_url}")

    # Ensure the scripts/ dir is importable so `python -m kiro_oauth` works
    scripts_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{scripts_dir}:{pythonpath}" if pythonpath else scripts_dir

    process = subprocess.Popen(
        [sys.executable, "-m", "kiro_oauth", "--host", bind, "--port", str(port)],
        env=env,
    )

    if not wait_for_health(base_url, timeout):
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
        raise RuntimeError(f"Bridge failed to start within {timeout}s")

    logger.info(f"Bridge launched successfully at {base_url}")
    return process, base_url, port, secret


def shutdown_bridge(process: subprocess.Popen, timeout: int = 5) -> None:
    """Gracefully shutdown bridge process."""
    if process.poll() is None:
        logger.info("Shutting down bridge...")
        process.terminate()
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            logger.warning("Bridge did not shutdown gracefully, killing...")
            process.kill()
            process.wait()


def main(argv: Optional[list[str]] = None) -> int:
    """CLI: `python -m kiro_oauth.launcher [--port N] [--bind HOST] -- CMD...`

    Starts the bridge, injects ANUBIS_KIRO_BRIDGE_* env + OPENAI_* aliases,
    then execs CMD. Tears the bridge down when CMD exits.
    """
    p = argparse.ArgumentParser(prog="python -m kiro_oauth.launcher")
    p.add_argument("--port", type=int, default=None)
    p.add_argument("--bind", default="127.0.0.1")
    p.add_argument("--secret", default=None)
    p.add_argument("--timeout", type=int, default=30)
    p.add_argument("--container-host", default=None,
                   help="Override hostname injected into child env (default: host.docker.internal)")
    p.add_argument("--log-level", default="info")
    p.add_argument("command", nargs=argparse.REMAINDER)
    args = p.parse_args(argv)

    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    cmd = args.command
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]

    try:
        process, base_url, port, secret = launch_bridge(
            port=args.port, bind=args.bind, secret=args.secret, timeout=args.timeout
        )
    except Exception as e:
        print(f"[kiro-launcher] failed to start bridge: {e}", file=sys.stderr)
        return 2

    host = args.container_host or default_container_host()
    container_url = f"http://{host}:{port}"

    # If no command given, print env for the caller and keep the bridge running
    # until SIGINT/SIGTERM.
    child_env = os.environ.copy()
    child_env["ANUBIS_KIRO_BRIDGE_URL"] = base_url
    child_env["ANUBIS_KIRO_BRIDGE_CONTAINER_URL"] = container_url
    child_env["ANUBIS_KIRO_BRIDGE_SECRET"] = secret
    # OpenAI-compatible aliases so agents that read these work without wiring:
    child_env["OPENAI_API_BASE"] = container_url
    child_env["OPENAI_BASE_URL"] = container_url
    child_env["OPENAI_API_KEY"] = secret

    def forward(signum, frame):
        if cmd:
            try:
                os.killpg(os.getpgid(child.pid), signum)
            except (ProcessLookupError, PermissionError):
                pass

    try:
        if not cmd:
            print(f"[kiro-launcher] bridge running at {base_url} "
                  f"(container: {container_url}); Ctrl-C to stop")
            print(f"[kiro-launcher] secret: {secret}")
            signal.signal(signal.SIGINT, lambda *_: sys.exit(0))
            signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
            process.wait()
            return 0

        child = subprocess.Popen(cmd, env=child_env, preexec_fn=os.setsid)
        signal.signal(signal.SIGINT, forward)
        signal.signal(signal.SIGTERM, forward)
        child.wait()
        return child.returncode
    finally:
        shutdown_bridge(process)


if __name__ == "__main__":
    raise SystemExit(main())
