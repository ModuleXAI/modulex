"""Check manual background startup and shutdown without touching an existing home."""
from __future__ import annotations

import os
from pathlib import Path
import socket
import sys
import tempfile
from unittest.mock import patch

import httpx

from native_install import native_home, use_private_tools
from recovery import execute, installation
from volume import data_path


def check_home_selection():
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"HOME": folder}):
        os.environ.pop("MODULEX_HOME", None)
        base = Path(folder) / ".local/share"
        current, previous = base / "modulex", base / "modulex-community"
        assert native_home() == current
        assert data_path(False) == Path("/data")
        previous.mkdir(parents=True)
        assert native_home() == previous
        assert data_path(True) == previous.resolve() / "data"
        current.mkdir()
        assert native_home() == current
        os.environ["MODULEX_HOME"] = "~/custom"
        assert native_home() == Path(folder) / "custom"
        assert data_path(True) == Path(folder).resolve() / "custom/data"


def check():
    check_home_selection()
    use_private_tools()
    with tempfile.TemporaryDirectory(prefix="mx-lifecycle-") as folder:
        root = Path(folder).resolve()
        env = installation(root, "isolated-" + "x" * 70, True)
        other = installation(root, "other", True)
        data = Path(env["MODULEX_HOME"]) / "data"
        control = data / "private/control.sock"
        command = [sys.executable, "deploy/native.py"]

        def run(action, ok=True, target=env):
            return execute(target, *command, action, expect_success=ok)

        run("status", False)
        run("stop")
        assert not data.exists()
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", int(env["MODULEX_PORT"])))
            reserved.listen(1)
            run("up", False)
            assert not data.exists()
        try:
            for _ in range(2):
                assert env["PUBLIC_URL"] in run("up")
                assert env["PUBLIC_URL"] in run("up")
                assert control.is_socket() and control.stat().st_mode & 0o777 == 0o600
                run("status", False, other)
                run("stop", target=other)
                assert env["PUBLIC_URL"] in run("status")
                assert httpx.get(env["PUBLIC_URL"] + "/backend/system/health", trust_env=False).is_success
                assert not (root / "other/data").exists()
                assert "stopped" in run("stop")
                assert not control.exists() and not (data / "postgres/postmaster.pid").exists()
                run("status", False)
            print("Occupied port, background readiness, isolated control and clean restart OK")
        finally:
            if control.is_socket():
                run("stop")


if __name__ == "__main__":
    check()
