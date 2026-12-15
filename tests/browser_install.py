"""Run Chromium against a disposable native installation or a single Docker container."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import secrets
import select
import socket
import subprocess
import sys
import tempfile

from copy_fixture import send
from local_provider import local_provider
from native_install import ROOT, use_private_tools
from recovery import compose, installation, running, setup_admin


def project_key(home):
    key = home / "test.pem"
    cmd = [sys.executable, "deploy/project_key.py"]
    uri = subprocess.check_output([*cmd, "init", key], cwd=ROOT, text=True).strip()
    assert key.stat().st_mode & 0o777 == 0o600
    assert subprocess.check_output([*cmd, "public", key], cwd=ROOT, text=True).strip() == uri
    assert subprocess.run([*cmd, "init", key], cwd=ROOT, capture_output=True).returncode
    output = home / "access.token"
    subprocess.run([*cmd, "issue", key, "--subject", "viewer", "--audience", "browser",
                    "--output", output], cwd=ROOT, check=True, capture_output=True)
    assert output.stat().st_mode & 0o777 == 0o600 and output.stat().st_size > 100
    return uri


def browser(origin, setup, uri, token, password):
    payload = dict(origin=origin, email="owner@example.org", password=password,
                   setup=setup, publicKey=uri, providerKey=token)
    browser_env = {k: os.environ[k] for k in (
        "PATH", "HOME", "TMPDIR", "PLAYWRIGHT_BROWSERS_PATH", "CHROMIUM_EXECUTABLE_PATH",
    ) if k in os.environ}
    result = subprocess.run(["node", "tests/browser.mjs"], cwd=ROOT, env=browser_env,
                            input=json.dumps(payload), text=True, timeout=240)
    if result.returncode:
        raise SystemExit("Browser test failed")


def docker_browser(env, uri):
    # Keep both the test endpoint and its key inside the temporary project and private pipes.
    env.update(LOCAL_MODEL_ID="offline-test", LOCAL_MODEL_BASE_URL="http://127.0.0.1:18093/v1")
    fixture = """
from local_provider import local_provider
import sys
with local_provider() as (_, token, calls):
    print(token, flush=True)
    sys.stdin.read()
    assert {'test', 'completion', 'llm-prompt', 'agent-prompt'}.issubset(calls)
"""
    try:
        password = secrets.token_urlsafe(32)
        with running(env, False):
            setup_admin(env, {"email": "owner@example.org", "password": password})
            setup = compose(env, "exec", "-T", "modulex", "cat", "/data/private/SETUP_TOKEN")
            send(compose(env, "ps", "-q", "modulex"), "local_provider.py", env=env)
            command = ["docker", "compose", "exec", "-T", "--user", "modulex", "--workdir", "/tmp",
                       "modulex", "python", "-B", "-c", fixture]
            with subprocess.Popen(command, env=env, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True) as server:
                try:
                    if not select.select([server.stdout], [], [], 30)[0]:
                        raise TimeoutError("Local provider did not start")
                    token = server.stdout.readline().strip()
                    if not token:
                        raise RuntimeError("Local provider unavailable")
                    browser(env["PUBLIC_URL"], setup, uri, token, password)
                finally:
                    server.stdin.close()
                    try:
                        server.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        raise
                if server.returncode:
                    raise RuntimeError("Local provider did not confirm both requests")
    finally:
        compose(env, "down", "--volumes")


def native_browser(env, uri):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with local_provider(port) as (name, token, calls):
        env.update(LOCAL_MODEL_ID=name, LOCAL_MODEL_BASE_URL=f"http://127.0.0.1:{port}/v1")
        password = secrets.token_urlsafe(32)
        env.update(MODULEX_ADMIN_EMAIL="owner@example.org", MODULEX_ADMIN_PASSWORD=password)
        with running(env, True):
            setup = (Path(env["MODULEX_HOME"]) / "data/private/SETUP_TOKEN").read_text().strip()
            browser(env["PUBLIC_URL"], setup, uri, token, password)
            assert {"test", "completion", "llm-prompt", "agent-prompt"}.issubset(calls)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docker", action="store_true")
    args = parser.parse_args()
    if not args.docker:
        use_private_tools()
    with tempfile.TemporaryDirectory(prefix="mx-browser-") as folder:
        home = Path(folder).resolve()
        env = installation(home, "browser", not args.docker)
        if args.docker:
            docker_browser(env, project_key(home))
        else:
            native_browser(env, project_key(home))
    print("Browser test passed.")


if __name__ == "__main__":
    main()
