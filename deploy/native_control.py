"""Control the native supervisor using an owner-only local socket, without a PID file."""
from __future__ import annotations

import contextlib
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
import time

from volume import exclusive

ADDRESS = "control.sock"


@contextlib.contextmanager
def directory(home: Path):
    # Use a relative address to support long home paths on macOS. The launcher and
    # supervisor are single-threaded and never start children in this directory.
    for path in (home, home / "data", home / "data/private"):
        entry = path.lstat()
        if (not stat.S_ISDIR(entry.st_mode) or entry.st_uid != os.geteuid()
                or entry.st_mode & (0o022 if path == home else 0o077)):
            raise SystemExit("Use private installation directories owned by this account.")
    with contextlib.chdir(home / "data/private"):
        yield


@contextlib.contextmanager
def listener(home: Path):
    # Called only while holding the installation lock. A stale socket can survive a crash.
    with socket.socket(socket.AF_UNIX) as server:
        with directory(home):
            if os.path.lexists(ADDRESS):
                if not stat.S_ISSOCK(os.lstat(ADDRESS).st_mode):
                    raise RuntimeError("Unexpected native control path")
                os.unlink(ADDRESS)
            server.bind(ADDRESS)
            os.chmod(ADDRESS, 0o600)
        try:
            server.listen(2)
            server.settimeout(0.5)
            yield server
        finally:
            with directory(home):
                Path(ADDRESS).unlink(missing_ok=True)


def serve(home, port, check_processes):
    with listener(home) as server:
        while True:
            check_processes()
            try:
                client, _ = server.accept()
            except TimeoutError:
                continue
            with client, contextlib.suppress(OSError):
                client.settimeout(1)
                with client.makefile("rb") as stream:
                    command = stream.readline(16)
                if command == b"status\n":
                    client.sendall(f"{port}\n".encode())
                elif command == b"stop\n":
                    client.sendall(b"stopping\n")
                    return


def request(home: Path, action="status"):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(3)
        try:
            with directory(home):
                client.connect(ADDRESS)
        except (FileNotFoundError, ConnectionRefusedError):
            return None
        client.sendall((action + "\n").encode())
        with client.makefile("rb") as stream:
            response = stream.readline(16).strip()
    if action == "stop" and response == b"stopping":
        return True
    if action == "status" and response.isdigit() and 1024 <= int(response) <= 65535:
        return int(response)
    raise SystemExit("Unexpected response from local control socket.")


def show(port):
    print(f"ModuleX is running at http://localhost:{port}")


def stop(home):
    data = home / "data"
    stopping = request(home, "stop")
    # The socket closes before the supervisor finishes shutting down PostgreSQL.
    for _ in range(300):
        if not data.exists():
            break
        try:
            with exclusive(data):
                break
        except RuntimeError:
            if not stopping:
                raise SystemExit("Installation is busy. Wait for startup or shutdown to finish.") from None
            time.sleep(0.25)
    else:
        raise SystemExit("Timed out waiting for shutdown. Check status before starting again.")
    print("ModuleX is stopped.")


def background(home):
    if port := request(home):
        show(port)
        return
    proc = subprocess.Popen(
        [sys.executable, str(Path(__file__).with_name("native.py")), "start"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        for _ in range(1200):
            if proc.poll() is not None:
                raise SystemExit("Startup failed. Run python3 deploy/native.py start to see the last stage.")
            if port := request(home):
                show(port)
                return
            time.sleep(0.25)
        raise SystemExit("Timed out waiting for ModuleX startup.")
    except BaseException:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=90)
        raise
