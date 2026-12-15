"""Exercise provider request headers and volume replacement without a cloud account."""
from __future__ import annotations

import base64
import os
import secrets
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

IMAGE = sys.argv[1] if len(sys.argv) > 1 else "modulex:local"
PROBE = "healthcheck.railway.app"


def docker(*args, env=None, data=None, timeout=120):
    return subprocess.run(["docker", *args], input=data, capture_output=True, check=True,
                          env=env, timeout=timeout).stdout.strip()


@contextmanager
def instance(volume, platform, code, *, mount=True):
    env = dict(os.environ, MODULEX_ADMIN_PASSWORD=code, MODULEX_ADMIN_EMAIL="owner@example.org")
    args = ["-e", "MODULEX_ADMIN_EMAIL", "-e", "MODULEX_ADMIN_PASSWORD", "-e", f"MODULEX_HOSTING={platform}", "-e", "PORT=8080",
            "-e", "RAILWAY_PUBLIC_DOMAIN=railway.example.org", "-e", "RENDER_EXTERNAL_HOSTNAME=render.example.org"]
    if mount:
        args += ["-v", volume + ":/data", "-e", "RAILWAY_VOLUME_MOUNT_PATH=/data"]
    cid = docker("run", "--pull", "never", "--network", "none", "-d", *args, IMAGE, env=env).decode()
    try:
        yield cid
    finally:
        docker("stop", "-t", "60", cid)
        logs = docker("logs", cid)
        docker("rm", "-v", cid)
        assert code.encode() not in logs, "Bootstrap code in logs"


def ready(cid):
    for _ in range(100):
        status = docker("inspect", "--format", "{{.State.Status}} {{.State.Health.Status}}", cid)
        if not status.startswith(b"running"):
            for line in docker("logs", cid).decode().splitlines():
                if line.startswith("ModuleX | ") and len(line) < 95:
                    print(line, flush=True)
            raise AssertionError("Startup failed")
        if status.endswith(b" healthy"):
            return
        time.sleep(2)
    raise AssertionError("No healthy container")


def check_inside():
    import http.client
    import json

    platform = os.environ["MODULEX_HOSTING"]
    host = platform + ".example.org"
    token = Path("/data/private/SETUP_TOKEN")
    assert token.stat().st_mode & 0o777 == 0o600
    code = token.read_text().strip()

    def request(path, expected, *, target=host, method="GET", payload=None):
        headers = {"Host": target, "Origin": "https://" + host, "Content-Type": "application/json"}
        conn = http.client.HTTPConnection("127.0.0.1", 8080, timeout=10)
        conn.request(method, path, headers=headers, body=json.dumps(payload) if payload else None)
        response = conn.getresponse()
        assert response.status == expected, (platform, method, path, expected, response.status)
        body = response.read()
        conn.close()
        assert code.encode() not in body
        return body

    assert json.loads(request("/readyz", 200)) == {"status": "healthy"}
    request("/readyz", 200, method="HEAD")
    request("/readyz", 403, method="POST")
    request("/readyz", 421, target="unknown.example.org")
    request("/readyz", 200 if platform == "railway" else 421, target=PROBE)
    request("/backend/local/status", 421, target=PROBE)
    request("/", 421, target=PROBE)
    fresh = sys.argv[1] == "first"
    assert not json.loads(request("/backend/local/status", 200))["needsSetup"]
    owner = {"email": "owner@example.org", "password": os.environ["MODULEX_ADMIN_PASSWORD"], "code": code}
    request("/backend/local/login", 200 if fresh else 401, method="POST", payload=owner)
    request("/backend/local/register", 403, method="POST", payload=owner)
    assert not json.loads(request("/backend/local/status", 200))["needsSetup"]


def main():
    for platform in ("railway", "render"):
        name = "mx-host-test-" + secrets.token_hex(12)
        assert docker("volume", "create", name).decode() == name
        try:
            if platform == "railway":
                with instance(name, platform, secrets.token_urlsafe(48), mount=False) as cid:
                    assert docker("wait", cid, timeout=30) == b"1"
                    assert b"opening installation volume" in docker("logs", cid)
            for phase in ("first", "replacement"):
                code = (secrets.token_hex(32) if platform == "railway"
                        else base64.b64encode(secrets.token_bytes(32)).decode())
                with instance(name, platform, code) as cid:
                    ready(cid)
                    try:
                        docker("exec", "-i", cid, "python", "-IB", "-", phase, data=Path(__file__).read_bytes())
                    except subprocess.CalledProcessError as exc:
                        # Display assertion failures from this synthetic fixture only.
                        msg = exc.stderr.decode(errors="replace").splitlines()[-1]
                        if msg.startswith("AssertionError: (") and code not in msg:
                            print(msg[:150], file=sys.stderr)
                        raise
                    print(platform, phase, "health, hostname restrictions and private admin initialization passed", flush=True)
        finally:
            docker("volume", "rm", name)


if __name__ == "__main__":
    if sys.argv[0] == "-":
        check_inside()
    else:
        main()
