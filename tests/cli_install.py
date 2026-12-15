"""Exercise the public CLI against two disposable Compose projects and a temporary age key."""
from __future__ import annotations

import argparse
import http.client
import json
import os
import select
import secrets
import socket
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return str(probe.getsockname()[1])


def request(number, path, body=None):
    origin = "http://localhost:" + number
    client = http.client.HTTPConnection("127.0.0.1", int(number), timeout=20)
    client.request("GET" if body is None else "POST", "/backend/local/" + path,
                   json.dumps(body) if body else None,
                   {"Host": "localhost:" + number, "Origin": origin, "Content-Type": "application/json"})
    result = client.getresponse()
    assert result.status == 200, (path, result.status)
    response = json.load(result)
    client.close()
    return response


def run(image, cli, folder):
    env = {k: v for k, v in os.environ.items() if k.startswith("DOCKER_") or k in
           ("PATH", "HOME", "TMPDIR", "XDG_RUNTIME_DIR")}
    project = "mxtest" + secrets.token_hex(10)
    restored = project + "restored"
    alias = "modulex:" + project
    key = folder / "key"
    backup = folder / "backup.age"
    before = folder / "pre-upgrade.age"
    env["LOCAL_MODEL_ID"] = "original-model"
    env["LOCAL_MODEL_BASE_URL"] = "http://127.0.0.1:18093/v1"

    def quiet(*argv):
        return subprocess.run(argv, env=env, cwd=folder, capture_output=True, check=True,
                              timeout=180, text=True).stdout.strip()

    def command(action, *args, target=project, ok=True):
        argv = [cli, action, "--project", target, *args]
        result = subprocess.run(argv, capture_output=True, check=False, cwd=folder, env=env, timeout=480, text=True)
        if (result.returncode == 0) != ok:
            raise AssertionError(f"Unexpected CLI result during {action}")
        return result.stdout

    def setup(password, allowed):
        reader, writer = os.openpty()
        try:
            with subprocess.Popen([cli, "setup", "--project", project], env=env, cwd=folder,
                                  stdin=writer, stdout=writer, stderr=writer) as proc:
                try:
                    for prompt, value in [(b"email (hidden)", "owner@example.org"),
                                          (b"12 to 512", password), (b"Confirm password", password)]:
                        output = b""
                        while prompt not in output:
                            assert select.select([reader], [], [], 20)[0], "Missing private setup prompt"
                            output += os.read(reader, 2048)
                        os.write(reader, value.encode() + b"\n")
                    assert (proc.wait(timeout=30) == 0) == allowed
                finally:
                    if proc.poll() is None:
                        proc.kill()
        finally:
            os.close(reader)
            os.close(writer)

    def service(name):
        return quiet("docker", "ps", "-aq", "--filter", "label=com.docker.compose.project=" + name,
                     "--filter", "label=com.docker.compose.service=modulex")

    assert "ModuleX" in quiet(cli, "--version")
    assert not service(project) and not service(restored)
    assert not any(name.startswith(project) for name in quiet("docker", "volume", "ls", "-q").splitlines())
    quiet("age-keygen", "-o", key)
    recipient = quiet("age-keygen", "-y", key)
    listen = port()
    quiet("docker", "tag", image, alias)
    try:
        command("doctor", "--port", "0", ok=False)
        command("doctor", "--port", listen)
        command("start", "--image", image, "--port", listen)
        old = service(project)
        assert "healthy" in command("status")
        command("start")
        assert service(project) == old
        command("start", "--image", image, ok=False)
        command("start", "--port", port(), ok=False)
        assert not command("setup", ok=False)
        token = secrets.token_urlsafe(32)
        assert request(listen, "status")["needsSetup"]
        setup(token, True)
        setup(secrets.token_urlsafe(32), False)
        request(listen, "login", {"email": "owner@example.org", "password": token})
        logs = command("logs")
        assert "ready on port 8080" in logs and token not in logs and "owner@example.org" not in logs
        command("backup", backup, "--recipient", recipient, ok=False)
        command("restart")
        assert not request(listen, "status")["needsSetup"]
        print("CLI owner, private terminal, lifecycle, port and active backup checks passed", flush=True)

        env["LOCAL_MODEL_ID"] = "unexpected-model"
        command("upgrade", "--image", alias, "--backup", before, "--recipient", recipient)
        assert before.read_bytes().startswith(b"age-encryption.org/v1")
        assert service(project) != old
        assert quiet("docker", "exec", service(project), "python", "-c",
                     "import os; print(os.getenv('LOCAL_MODEL_ID'))") == "original-model"
        assert not request(listen, "status")["needsSetup"]
        command("stop")
        command("backup", backup, "--recipient", recipient)
        assert backup.stat().st_mode & 0o077 == 0
        command("backup", backup, "--recipient", recipient, ok=False)
        command("restore", backup, "--identity", key, ok=False)
        fresh = port()
        wrong = folder / "other"
        quiet("age-keygen", "-o", wrong)
        command("restore", backup, "--identity", wrong, "--port", fresh, "--image", image,
                target=restored, ok=False)
        assert "incomplete" in command("status", target=restored)
        command("start", target=restored, ok=False)
        command("restore", backup, "--identity", key, target=restored)
        command("restore", backup, "--identity", key, target=restored, ok=False)
        command("start", target=restored)
        assert not request(fresh, "status")["needsSetup"]
        command("stop", target=restored)
        print("CLI upgrade, preserved settings, encrypted backup, retry and restored owner passed", flush=True)
    finally:
        for name in (project, restored):
            cid = service(name)
            if cid:
                quiet("docker", "stop", "-t", "60", cid)
                quiet("docker", "rm", cid)
            volume = name + "_modulex-data"
            if volume in quiet("docker", "volume", "ls", "-q", "--filter",
                               "label=com.docker.compose.project=" + name).splitlines():
                quiet("docker", "volume", "rm", volume)
            network = name + "_default"
            if network in quiet("docker", "network", "ls", "--format", "{{.Name}}", "--filter",
                                "label=com.docker.compose.project=" + name).splitlines():
                quiet("docker", "network", "rm", network)
        quiet("docker", "image", "rm", alias)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", nargs="?", default="modulex:local")
    parser.add_argument("--cli", type=Path, default=ROOT / "bin/modulex")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        run(args.image, args.cli.absolute(), Path(tmp))
