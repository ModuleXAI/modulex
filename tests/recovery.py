"""Exercise cold backup and restore with temporary recipient keys and empty destinations."""
from __future__ import annotations

import argparse
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile

import httpx

from native_install import ROOT, native_home, started, use_private_tools


def execute(env, *command, expect_success=True):
    result = subprocess.run(command, env=env, cwd=ROOT, capture_output=True, timeout=240)
    if (result.returncode == 0) != expect_success:
        raise RuntimeError(f"Unexpected result from {Path(command[0]).name} during recovery check")
    return result.stdout.decode().strip()


def compose(env, *args):
    return execute(env, "docker", "compose", *args)


def setup_admin(env, owner):
    # Supply disposable credentials only to a private process in the test container.
    private = dict(env, MODULEX_ADMIN_EMAIL=owner["email"], MODULEX_ADMIN_PASSWORD=owner["password"])
    compose(private, "exec", "-T", "-e", "MODULEX_ADMIN_EMAIL", "-e", "MODULEX_ADMIN_PASSWORD",
            "modulex", "py/.venv/bin/python", "-B", "deploy/admin.py", "--startup")


def installation(root, name, native):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = str(probe.getsockname()[1])
    env = {k: os.environ[k] for k in (
        "PATH", "TMPDIR", "HOME", "DOCKER_CONFIG", "DOCKER_HOST", "DOCKER_CONTEXT",
        "DOCKER_DEFAULT_PLATFORM", "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY", "XDG_RUNTIME_DIR",
    ) if k in os.environ}
    home = root / name
    home.mkdir(mode=0o700)
    env.update(MODULEX_PORT=port, PUBLIC_URL="http://localhost:" + port, MODULEX_HOME=str(home),
               COMPOSE_DISABLE_ENV_FILE="1", COMPOSE_FILE=str(ROOT / "compose.yaml"),
               COMPOSE_PROJECT_NAME="mxrecovery" + secrets.token_hex(12))
    if image := os.getenv("MODULEX_TEST_IMAGE"):
        override = home / "test.yaml"
        import json
        override.write_text(json.dumps({"services": {"modulex": {"image": image}}}))
        env["COMPOSE_FILE"] += os.pathsep + str(override)
    if native:
        assets = native_home() / "runtime"
        if not (assets / "wasi/python.wasm").is_file():
            raise SystemExit("Prepare native mode before the recovery test")
        (home / "runtime").symlink_to(assets.resolve(), target_is_directory=True)
    return env


@contextmanager
def running(env, native):
    origin = env["PUBLIC_URL"]
    if native:
        with started(env, origin) as client:
            yield client
        return
    try:
        compose(env, "up", "-d", "--no-build", "--pull", "never", "--wait")
        with httpx.Client(base_url=origin + "/backend", headers={"Origin": origin},
                          trust_env=False, timeout=30) as client:
            yield client
    finally:
        compose(env, "stop")


def check(native):
    use_private_tools()
    if not all(shutil.which(cmd) for cmd in ("age", "age-keygen")):
        raise SystemExit("Install age and age-keygen for this test")
    with tempfile.TemporaryDirectory(prefix="mx-restore-") as folder, ExitStack() as cleanup:
        root = Path(folder).resolve()
        identity = root / "identity"
        execute(os.environ, "age-keygen", "-o", identity)
        recipient = execute(os.environ, "age-keygen", "-y", identity)
        archive = root / "backup.age"
        original = installation(root, "original", native)
        target = installation(root, "restored", native)
        if not native:
            for env in (original, target):
                cleanup.callback(compose, env, "down", "--volumes")
        command = [sys.executable, "deploy/backup.py"]
        mode = ["--native"] if native else []

        def backup(ok):
            execute(original, *command, "create", archive, *mode, "--recipient", recipient, expect_success=ok)

        def restore(env, path, ok):
            execute(env, *command, "restore", path, *mode, "--identity", identity, expect_success=ok)

        owner = dict(email="recovery@example.org", password=secrets.token_urlsafe(32))
        if native:
            original.update(MODULEX_ADMIN_EMAIL=owner["email"], MODULEX_ADMIN_PASSWORD=owner["password"])
        with running(original, native) as client:
            if not native:
                assert client.get("/local/status").json()["needsSetup"]
                setup_admin(original, owner)
            assert not client.get("/local/status").json()["needsSetup"]
            assert client.post("/local/login", json=owner).status_code == 200
            org = client.get("/auth/bootstrap", headers={
                "Authorization": "Bearer " + client.post("/local/token").json()["token"],
            }).json()["organizations"][0]["id"]
            backup(False)
            assert not archive.exists()
        print("Refused a live backup", flush=True)
        backup(True)
        assert archive.stat().st_mode & 0o777 == 0o600
        backup(False)
        restore(original, archive, False)
        truncated = root / "short.age"
        with archive.open("rb") as source, truncated.open("xb") as copy:
            shutil.copyfileobj(source, copy)
            copy.truncate(copy.tell() - 8)
        restore(target, truncated, False)
        print("Refused overwrite, populated destination and incomplete ciphertext", flush=True)
        restore(target, archive, True)
        with running(target, native) as client:
            assert not client.get("/local/status").json()["needsSetup"]
            assert client.post("/local/login", json=owner).status_code == 200
            current = client.get("/auth/bootstrap", headers={
                "Authorization": "Bearer " + client.post("/local/token").json()["token"],
            }).json()["organizations"]
            assert any(item["id"] == org for item in current)
        print("Encrypted restore preserved login and workspace on a fresh volume", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", action="store_true")
    check(parser.parse_args().native)
