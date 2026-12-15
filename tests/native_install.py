"""Test a disposable native home using only the prepared runtime and executables."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
import pwd
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import httpx
import psycopg

from installation import verify, verify_persistence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy"))
from native_tools import use_private_tools  # noqa: E402
from volume import native_home  # noqa: E402


@contextmanager
def started(env, origin):
    server = subprocess.Popen([sys.executable, "deploy/native.py", "start"], cwd=ROOT, env=env)
    try:
        with httpx.Client(base_url=origin + "/backend", headers={"Origin": origin},
                          trust_env=False, timeout=60) as client:
            for _ in range(120):
                if server.poll() is not None:
                    raise RuntimeError("Native installation failed to start")
                try:
                    if client.get("/system/health", timeout=2).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(1)
            else:
                raise TimeoutError("Native installation failed to become ready")
            yield client
    finally:
        server.terminate()
        server.wait(timeout=90)


def verify_invitations(client, home, owner, member, org):
    """Exercise invite expiry, replacement and both membership entry points."""
    def call(method, path, expected=200, **kwargs):
        response = client.request(method, path, **kwargs)
        assert response.status_code == expected, f"Invitation check expected {expected}, got {response.status_code}"
        return response.json() if response.content else {}

    def login(person):
        client.headers.pop("Authorization", None)
        client.headers.pop("X-Organization-ID", None)
        client.cookies.clear()
        call("POST", "/local/login", json=person)
        client.headers["Authorization"] = "Bearer " + call("POST", "/local/token")["token"]

    def invite(email, workspace):
        client.headers["X-Organization-ID"] = workspace
        return call("POST", "/organizations/invite", json={"invited_email": email})["invitation"]

    login(owner)
    extra = call("POST", "/organizations", json={"name": "Team Test"})["organization"]["id"]
    expired = invite(member["email"], extra)
    client.headers["X-Organization-ID"] = org
    pending = call("POST", "/files/presigned", json={
        "filename": "temporary.txt", "content_type": "text/plain", "file_size": 4,
    })
    call("PUT", "/files/upload", 204, headers=pending["upload_headers"], content=b"test")
    orphan = home / "data/files" / pending["key"]
    assert orphan.read_bytes() == b"test"
    # Change only the synthetic fixture in this disposable installation.
    data = home / "data"
    with psycopg.connect(host="127.0.0.1", dbname="modulex", connect_timeout=5,
                         port=int((data / "postgres/postmaster.pid").read_text().splitlines()[3]),
                         user="modulex_app" if pwd.getpwuid(os.getuid()).pw_name == "modulex" else "modulex",
                         password=(data / "private/POSTGRES_PASSWORD").read_text().strip()) as db:
        row = db.execute("UPDATE organization_invitations SET expires_at=now()-interval '1 day' "
                         "WHERE id=%s RETURNING invitation_metadata, invitation_token",
                         (expired["id"],)).fetchone()
        assert row and not row[0] and row[1] != expired["token"]
        assert db.execute("UPDATE pending_uploads SET expires_at=now()-interval '1 day'").rowcount == 1
        # Simulate a crash between committing the ordinary file and releasing its marker.
        saved = db.execute("SELECT key, size FROM organization_files WHERE organization_id=%s LIMIT 1",
                           (org,)).fetchone()
        db.execute("INSERT INTO pending_uploads (bucket, object_key, organization_id, size, expires_at) "
                   "VALUES ('files', %s, %s, %s, now()-interval '1 day')", (saved[0], org, saved[1]))
    login(member)
    path = "/auth/invitations/{}/accept"
    call("POST", path.format(expired["id"]), 400)
    login(owner)
    first = invite(member["email"], extra)
    second = invite(member["email"], extra)
    full = invite("another@example.org", org)
    login(member)
    call("POST", path.format(first["id"]), 400)
    call("POST", path.format(second["id"]))
    call("POST", path.format(second["id"]), 400)
    client.headers["X-Organization-ID"] = extra
    call("POST", "/organizations/invite", 403, json={"invited_email": "third@example.org"})
    client.headers.pop("Authorization")
    client.headers.pop("X-Organization-ID")
    client.cookies.clear()
    denied = call("POST", "/local/register", 403, json={
        "email": "another@example.org", "password": secrets.token_urlsafe(32), "code": full["token"],
    })
    assert "limit" in denied["detail"]
    print("Expired and replaced invitations, owner permissions and member limit OK", flush=True)
    return orphan, home / "data/files" / saved[0]


def main():
    use_private_tools()
    assets = native_home() / "runtime"
    if not (assets / "wasi/python.wasm").is_file():
        raise SystemExit("Prepare the native installation first")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with TemporaryDirectory(prefix="mx-test-") as folder:
        home = Path(folder).resolve()
        (home / "runtime").symlink_to(assets.resolve(), target_is_directory=True)
        env = dict(PATH=os.environ["PATH"], HOME=str(home), MODULEX_PORT=str(port),
                   MODULEX_HOME=str(home), LOCAL_MODEL_ID="offline-test", MAX_WORKSPACE_MEMBERS="2",
                   LOCAL_MODEL_BASE_URL="http://127.0.0.1:18093/v1")
        os.environ["LOCAL_MODEL_ID"] = env["LOCAL_MODEL_ID"]
        origin = f"http://localhost:{port}"
        owner = {"email": "owner@example.org", "password": secrets.token_urlsafe(32)}
        env.update(MODULEX_ADMIN_EMAIL=owner["email"], MODULEX_ADMIN_PASSWORD=owner["password"])
        with started(env, origin) as client:
            setup = (home / "data/private/SETUP_TOKEN").read_text().strip()
            workflow, org, member = verify(client, owner, setup)
            orphan, saved = verify_invitations(client, home, owner, member, org)
            sessions = []
            for person in (owner, member):
                r = client.post("/local/login", json=person)
                assert r.status_code == 200
                sessions.append(client.cookies.get("mx_session"))
                client.cookies.clear()
            payload = dict(origin=origin, session1=sessions[0], session2=sessions[1],
                           workflowId=workflow, organizationId=org)
            subprocess.run(["node", "tests/realtime.cjs"], cwd=ROOT, env=env, timeout=60,
                           input=json.dumps(payload), text=True, check=True)
        with started(env, origin) as client:
            verify_persistence(client, owner)
            assert not orphan.exists() and saved.stat().st_size == 4096
            print("Unregistered object removed on restart and committed object retained", flush=True)
    print("Native installation passed.")


if __name__ == "__main__":
    main()
