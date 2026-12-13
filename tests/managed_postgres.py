"""Exercise a replaceable container using PostgreSQL on a private, isolated Docker network."""
from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path
import secrets
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
IMAGE = sys.argv[1] if len(sys.argv) > 1 else "modulex-community:local"
PYTHON = "/opt/modulex/py/.venv/bin/python"


def docker(*args, **kwargs):
    return subprocess.run(["docker", *args], check=True, **kwargs)


def transfer(source, path, dest):
    # Keep synthetic credentials in the containers and an anonymous pipe.
    with subprocess.Popen(["docker", "cp", source + ":" + path, "-"], stdout=subprocess.PIPE) as copy:
        try:
            docker("cp", "-", dest + ":/tmp/", stdin=copy.stdout)
        finally:
            copy.stdout.close()
        if copy.wait():
            raise RuntimeError("Fixture transfer failed")


def remove(cid):
    subprocess.run(["docker", "rm", "-fv", cid], capture_output=True)


def wait(cid, *cmd):
    for _ in range(120):
        if subprocess.run(["docker", "exec", cid, *cmd], capture_output=True).returncode == 0:
            return
        if docker("inspect", "-f", "{{.State.Running}}", cid,
                  capture_output=True).stdout.strip() != b"true":
            break
        time.sleep(2)
    for line in docker("logs", cid, capture_output=True).stdout.decode(errors="ignore").splitlines():
        if line.startswith("ModuleX | ") and len(line) < 100:
            print(line)
    raise RuntimeError("Test service unavailable")


def main():
    with ExitStack() as cleanup:
        net = "mx-test-" + secrets.token_hex(8)
        docker("network", "create", "--internal", net, capture_output=True)
        cleanup.callback(docker, "network", "rm", net, capture_output=True)

        def create(*args):
            cid = docker("create", "--network", net, "--security-opt", "no-new-privileges:true",
                         *args, capture_output=True, text=True).stdout.strip()
            cleanup.callback(remove, cid)
            return cid

        db = create("--network-alias", "test-database", "--user", "postgres",
                    "--no-healthcheck", "--entrypoint", PYTHON, IMAGE, "/tmp/database_fixture.py")
        docker("cp", str(ROOT / "database_fixture.py"), db + ":/tmp/database_fixture.py")
        docker("start", db, capture_output=True)
        wait(db, "test", "-f", "/tmp/db-ready")

        def app(*, config="settings", trust=True):
            args = ["-e", "MODULEX_DATABASE_CONFIG=/tmp/fixture/" + config + ".json",
                    "-e", "LOCAL_MODEL_ID=offline-test",
                    "-e", "LOCAL_MODEL_BASE_URL=http://127.0.0.1:18093/v1"]
            if trust:
                args += ["-e", "MODULEX_CA_FILE=/tmp/fixture/ca.pem",
                         "-e", "MODULEX_CONNECTOR_CA_FILE=/tmp/fixture/ca.pem"]
            cid = create(*args, IMAGE)
            transfer(db, "/tmp/fixture", cid)
            for item in ("installation.py", "local_provider.py", "services.py"):
                docker("cp", str(ROOT / item), cid + ":/tmp/" + item)
            return cid

        def start(cid):
            docker("start", cid, capture_output=True)
            wait(cid, "python", "/opt/modulex/deploy/runtime.py", "health")

        def refused(cid):
            docker("start", cid, capture_output=True)
            assert docker("wait", cid, capture_output=True, timeout=35).stdout.strip() == b"1"
            logs = docker("logs", cid, capture_output=True).stdout
            assert b"database lease stopped unexpectedly" in logs

        refused(app(trust=False))
        first = app()
        start(first)
        refused(app())
        print("Certificate verification and single-instance lease OK", flush=True)
        docker("exec", first, PYTHON, "/tmp/installation.py")
        second = app()
        transfer(first, "/tmp/installation-test-password", second)
        docker("stop", "-t", "60", first, capture_output=True)
        docker("rm", "-v", first, capture_output=True)
        refused(app(config="unrelated"))
        print("Mismatched installation keys rejected", flush=True)
        start(second)
        docker("exec", second, PYTHON, "/tmp/installation.py", "check-restart")
        docker("stop", "-t", "60", second, capture_output=True)
        print("External PostgreSQL installation passed after container replacement.")


if __name__ == "__main__":
    main()
