"""Exercise the documented VM proxy and an isolated Compose project with local test TLS."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import tempfile
import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
import httpx

from database_fixture import make_cert
from installation import verify
from native_install import ROOT, use_private_tools
from recovery import compose, installation, running, setup_admin


def certificates(folder):
    root = ec.generate_private_key(ec.SECP256R1())
    ca = make_cert("Temporary test CA", root.public_key(), root)
    key = ec.generate_private_key(ec.SECP256R1())
    server = make_cert("localhost", key.public_key(), root, ca)
    trust = folder / "ca.pem"
    trust.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    (folder / "fullchain.pem").write_bytes(server.public_bytes(serialization.Encoding.PEM))
    (folder / "privkey.pem").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ))
    return trust


@contextmanager
def proxy(folder, port, upstream):
    sample = (ROOT / "docs/https.conf").read_text()
    local = (sample.replace("listen 443 ssl;", f"listen 127.0.0.1:{port} ssl;")
             .replace("workflows.example.org", "localhost").replace("/etc/modulex/tls/", "")
             .replace("127.0.0.1:8080", f"127.0.0.1:{upstream}"))
    assert f"listen 127.0.0.1:{port} ssl;" in local and local.count("listen ") == 1
    config = folder / "nginx.conf"
    # Never refer to the system service's writable paths, including Homebrew defaults.
    prefix = """
pid server.pid;
error_log /dev/null crit;
events {}
http {
    access_log off;
    client_body_temp_path body;
    proxy_temp_path proxy;
    fastcgi_temp_path fastcgi;
    scgi_temp_path scgi;
    uwsgi_temp_path uwsgi;
"""
    config.write_text(prefix + local + "\n}")
    command = ["nginx", "-e", "/dev/null", "-p", str(folder), "-c", str(config), "-g", "daemon off;"]
    proc = subprocess.Popen(command, env={"PATH": os.environ["PATH"]}, cwd=folder,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            if proc.poll() is not None:
                raise RuntimeError("Local proxy unavailable. Check nginx and TLS support.")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1):
                    break
            except OSError:
                time.sleep(0.25)
        else:
            raise TimeoutError("Local proxy did not start")
        yield
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def verify_https(env, ca):
    origin = env["PUBLIC_URL"]
    context = ssl.create_default_context(cafile=str(ca))
    owner = {"email": "owner@example.org", "password": secrets.token_urlsafe(32)}
    setup_admin(env, owner)
    setup = compose(env, "exec", "-T", "modulex", "cat", "/data/private/SETUP_TOKEN")
    with httpx.Client(base_url=origin + "/backend", headers={"Origin": origin},
                      verify=context, trust_env=False, timeout=60) as client:
        assert client.get(origin + "/").headers["location"] == origin + "/auth/login"
        policy = client.get(origin + "/auth/login").headers["content-security-policy"]
        assert origin.replace("https://", "wss://") in policy
        response = client.post("/local/login", json=owner)
        assert response.status_code == 200
        flags = {s.strip().lower() for s in response.headers["set-cookie"].split(";")[1:]}
        assert {"secure", "httponly", "samesite=lax"} <= flags
        assert client.get(origin + "/").is_success
        print("Trusted HTTPS, login redirect, secure session and socket origin OK", flush=True)
        workflow, org, member = verify(client, owner, setup, existing=True)
        sessions = []
        for person in (owner, member):
            assert client.post("/local/login", json=person).is_success
            sessions.append(client.cookies["mx_session"])
            client.cookies.clear()
        payload = dict(origin=origin, session1=sessions[0], session2=sessions[1],
                       workflowId=workflow, organizationId=org)
        subprocess.run(["node", "tests/realtime.cjs"], input=json.dumps(payload), text=True, check=True,
                       env={"PATH": os.environ["PATH"], "NODE_EXTRA_CA_CERTS": str(ca)},
                       cwd=ROOT, timeout=60)


def main():
    os.umask(0o077)
    use_private_tools()
    with tempfile.TemporaryDirectory(prefix="mx-https-") as tmp:
        folder = Path(tmp).resolve()
        ca = certificates(folder)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
            env = installation(folder, "server", False)
        env["PUBLIC_URL"] = f"https://localhost:{port}"
        try:
            with running(env, False), proxy(folder, port, env["MODULEX_PORT"]):
                verify_https(env, ca)
        finally:
            compose(env, "down", "--volumes")
    print("HTTPS and realtime proxy test passed.")


if __name__ == "__main__":
    main()
