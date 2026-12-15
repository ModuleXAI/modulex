"""End-to-end checks for an empty, disposable ModuleX instance. No provider calls."""
from __future__ import annotations

from pathlib import Path
import json
import secrets
import os
import time

import httpx


def verify(client: httpx.Client, owner: dict, setup_code: str, *, existing=False):
    tag = secrets.token_hex(6)
    key = secrets.token_urlsafe(48)

    def call(method, path, expected=200, *, as_bytes=False, **kwargs):
        response = client.request(method, path, **kwargs)
        # Never display response bodies, credentials, resource IDs or headers on failure.
        assert response.status_code == expected, (
            f"{method} /{path.split('/')[1]} returned {response.status_code}, expected {expected}"
        )
        assert key.encode() not in response.content, "Credential was disclosed"
        if as_bytes:
            return response.content
        return response.json() if response.content else None

    if not existing:
        assert not call("GET", "/local/status")["needsSetup"], "Run private administrator setup first"
        call("POST", "/local/register", 403, json={**owner, "code": "invalid"})
        call("POST", "/local/register", 403, json={**owner, "code": setup_code})
    call("POST", "/local/login", 403, json=owner, headers={"Origin": "https://invalid.example"})
    call("POST", "/local/login", 401, json={**owner, "password": "invalid"})
    call("POST", "/local/login", json=owner)
    token = call("POST", "/local/token")["token"]
    client.headers["Authorization"] = "Bearer " + token
    org = call("GET", "/auth/bootstrap")["organizations"][0]["id"]
    client.headers["X-Organization-ID"] = org
    call("GET", "/organizations/llms")
    call("GET", "/dashboard/users")
    print("Local identity and workspace OK", flush=True)
    if not existing:
        from services import verify_catalog_and_consent
        verify_catalog_and_consent(call, client, key)
    if os.getenv("MODULEX_DATABASE_CONFIG") == "/tmp/fixture/settings.json":
        config = json.loads(Path("/tmp/fixture/settings.json").read_text())
        values = {"POSTGRESQL_" + name.upper(): config[name]
                  for name in ("host", "user", "port", "password", "database")}
        check = call("POST", "/credentials/test-temporary", json={
            "integration_name": "postgresql", "auth_type": "custom", "auth_data": values,
        })
        assert check["is_valid"] and check["test_method"] == "database_connection"
        assert config["password"] not in str(check) and config["host"] not in str(check)
        print("Verified TLS database connector and private result OK", flush=True)

    kb = call("POST", "/knowledge-bases", 201, json={"name": "Test " + tag})
    base = "/knowledge-bases/" + kb["id"]
    text = b"Apples are a fruit that grows in orchards."
    if existing:
        doc = call("POST", base + "/documents", 201, files={"file": ("fruit.txt", text, "text/plain")})
    else:
        assert call("GET", "/knowledge-bases/info/storage-status")["direct_upload_supported"]
        upload = call("POST", base + "/documents/presign", json={
            "filename": "fruit.txt", "content_type": "text/plain", "file_size": len(text),
        })
        assert upload["upload_url"] == "/backend" + base + "/documents/upload"
        headers = upload["upload_headers"]
        call("PUT", "/files/upload", 403, headers=headers, content=text)
        call("PUT", base + "/documents/upload", 400, headers=headers, content=text[:-1])
        call("PUT", base + "/documents/upload", 204, headers=headers, content=text)
        call("PUT", base + "/documents/upload", 409, headers=headers, content=text)
        token = {"upload_token": upload["upload_token"]}
        doc = call("POST", base + "/documents/register", 201, json=token)
        assert doc["id"] == call("POST", base + "/documents/register", 201, json=token)["id"]
        print("Scoped document upload, exact size and idempotent registration OK", flush=True)
    for _ in range(100):
        status = call("GET", base + "/documents/" + doc["id"] + "/status")
        if status["status"] in ("completed", "ready", "indexed"):
            break
        assert status["status"] != "failed", "Document processing failed"
        time.sleep(1)
    else:
        raise AssertionError("Document processing timed out")
    results = call("POST", base + "/search", json={"query": "elma meyvesi", "min_score": 0.25})
    assert results["total_matches"] == 1 and "Apples" in str(results["matches"])
    print("Worker, local multilingual model and pgvector OK", flush=True)

    credential = call("POST", "/credentials", 201, json={
        "integration_name": "openai", "auth_data": {"api_key": key},
        "display_name": "Offline test " + tag, "make_default": True,
    })
    call("GET", "/credentials")
    call("GET", "/credentials/" + credential["credential_id"])
    audit = call("GET", "/credentials/" + credential["credential_id"] + "/audit")
    assert audit and audit[0]["event_type"] == "CREDENTIAL_CREATED"
    assert not audit[0]["changes"] and not audit[0]["ip_address"] and not audit[0]["user_agent"]
    events = call("GET", "/dashboard/logs")["data"]["logs"]
    assert events and all("@example.org" not in json.dumps(row) and tag not in json.dumps(row)
                          for row in events)
    print("Credential creation, masking and private audit trail OK", flush=True)

    data = secrets.token_bytes(4096)
    upload = call("POST", "/files/presigned", json={
        "filename": tag + ".txt", "content_type": "text/plain", "file_size": len(data)
    })
    headers = upload["upload_headers"]
    assert upload["upload_url"] == "/backend/files/upload"
    call("PUT", "/files/upload", 400, headers=headers, content=data[:-1])
    call("PUT", "/files/upload", 204, headers=headers, content=data)
    call("PUT", "/files/upload", 409, headers=headers, content=data)
    row = call("POST", "/files/register", 201, json={"upload_token": upload["upload_token"]})["file"]
    download = call("POST", "/files/" + row["id"] + "/download")["download_url"]
    assert call("GET", download, as_bytes=True) == data
    print("Local file upload, bounds, replay and download OK", flush=True)

    # A real persisted graph, immutable deployment and local background run.
    schema = {
        "metadata": {"name": "Offline " + tag, "version": "1.0.0"},
        "state_schema": {"fields": {}},
        "nodes": [
            {"id": "pause", "x": 250, "y": 100, "type": "wait", "wait_config": {"seconds": 0.1}},
            {"id": "math", "x": 460, "y": 100, "type": "function",
             "function_config": {"language": "python", "code": "import math\nmath.factorial(4)"}},
            {"id": "double", "x": 680, "y": 100, "type": "function",
             "function_config": {"language": "javascript", "code": "count * 2",
                                 "input_mapping": {"count": "{{math.result}}"}}},
            {"id": "answer", "x": 900, "y": 100, "type": "response",
             "response_config": {"body": {"test": "ok", "value": tag, "python": "{{math.result}}",
                                          "javascript": "{{double.result}}"}}},
        ],
        "edges": [{"source": "__start__", "target": "pause"}, {"source": "pause", "target": "math"},
                  {"source": "math", "target": "double"}, {"source": "double", "target": "answer"}],
    }
    call("POST", "/workflows", 422, json={"workflow_schema": {"metadata": key}})
    flow = call("POST", "/workflows", 201, json={"workflow_schema": schema})
    saved = call("GET", "/workflows/" + flow["id"])["workflow_schema"]
    for source_node, saved_node in zip(schema["nodes"], saved["nodes"], strict=True):
        field = source_node["type"] + "_config"
        assert source_node[field] == saved_node["config"][field]
    call("POST", "/workflows/" + flow["id"] + "/deploy", json={})
    execution = call("POST", "/workflows/run", json={
        "workflow_id": flow["id"], "input": {}, "config": {}, "ephemeral": True,
    })
    for _ in range(60):
        rows = call("GET", "/workflow-runs", params={"workflow_id": flow["id"]})["runs"]
        run = next((item for item in rows if item["run_id"] == execution["run_id"]), None)
        if run and run["status"] == "succeeded":
            result = call("GET", "/workflow-runs/" + run["id"])
            output = result["output_summary"]["output"]
            assert output["answer"]["body"]["value"] == tag
            assert str(output["answer"]["body"]["python"]) == "24"
            assert str(output["answer"]["body"]["javascript"]) == "48"
            break
        assert not run or run["status"] != "failed"
        time.sleep(1)
    else:
        raise AssertionError("Local workflow did not finish")
    print("Deployment, local Python and JavaScript, response and history OK", flush=True)

    if not existing:
        from services import exercise_services, await_schedule
        schedule = exercise_services(call, client.headers["Origin"], org, flow["id"], tag)

    if os.environ.get("LOCAL_MODEL_ID") == "offline-test":
        from local_provider import verify_provider
        verify_provider(call)

    if not existing:
        await_schedule(call, schedule)

    member = {"email": tag + "@example.org", "password": secrets.token_urlsafe(32)}
    invite = call("POST", "/organizations/invite", json={
        "invited_email": member["email"], "role": "admin",
    })["invitation"]
    call("POST", "/local/logout")
    call("GET", "/auth/me", 401)
    call("POST", "/local/token", 401)
    del client.headers["Authorization"]
    del client.headers["X-Organization-ID"]
    redemption = {**member, "code": invite["token"]}
    call("POST", "/local/register", 403, json={**redemption, "email": "other@example.org"})
    call("POST", "/local/register", json=redemption)
    call("POST", "/local/register", 403, json=redemption)
    client.headers["Authorization"] = "Bearer " + call("POST", "/local/token")["token"]
    assert call("GET", "/auth/bootstrap")["organizations"][0]["id"] == org
    if not existing and Path("/opt/modulex/deploy/reset_password.py").is_file():
        import asyncio
        import sys
        sys.path.insert(0, "/opt/modulex/deploy")
        from reset_password import reset
        password = secrets.token_urlsafe(32)
        asyncio.run(reset(Path("/data"), member["email"], password))
        call("GET", "/auth/me", 401)
        call("POST", "/local/token", 401)
        del client.headers["Authorization"]
        call("POST", "/local/login", 401, json=member)
        call("POST", "/local/login", json={**member, "password": password})
        print("Local account recovery and revocation OK", flush=True)
    call("POST", "/local/logout")
    print("Invitation scope, single use and session revocation OK", flush=True)
    return flow["id"], org, member


def verify_persistence(client, owner):
    def call(method, path, **kwargs):
        result = client.request(method, path, **kwargs)
        assert result.status_code == 200, "Unexpected status after restart"
        return result.json()

    assert not call("GET", "/local/status")["needsSetup"]
    call("POST", "/local/login", json=owner)
    client.headers["Authorization"] = "Bearer " + call("POST", "/local/token")["token"]
    orgs = call("GET", "/auth/bootstrap")["organizations"]
    org = next(item["id"] for item in orgs if item["name"] != "Team Test" and not item["name"].startswith("Extra "))
    client.headers["X-Organization-ID"] = org
    base = "/knowledge-bases/" + call("GET", "/knowledge-bases")[0]["id"]
    results = call("POST", base + "/search", json={"query": "elma meyvesi", "min_score": 0.25})
    assert results["total_matches"] == 1
    assert any(item["status"] == "succeeded" for item in call("GET", "/workflow-runs")["runs"])
    assert "openai" in str(call("GET", "/credentials"))
    assert "txt" in str(call("GET", "/files"))
    call("POST", "/local/logout")
    print("Restart preserved the owner, credentials, files, vectors and workflow history")


if __name__ == "__main__":
    import sys

    origin = "http://localhost:8080"
    # A disposable test account shared only across a container restart.
    path = Path("/tmp/installation-test-password")
    after_restart = sys.argv[1:] == ["check-restart"]
    if not after_restart:
        os.umask(0o077)
        with path.open("x") as handle:
            handle.write(secrets.token_urlsafe(32))
    owner = {"email": "owner@example.org", "password": path.read_text()}
    with httpx.Client(base_url=origin + "/backend", headers={"Origin": origin},
                      timeout=60, trust_env=False) as client:
        if after_restart:
            path.unlink()
            verify_persistence(client, owner)
        else:
            import asyncio
            sys.path.insert(0, "/opt/modulex/deploy")
            from admin import provision
            marker = Path("/data/private/SETUP_TOKEN").read_text().strip()
            assert client.post("/local/register", json={**owner, "code": marker}).status_code == 403
            assert asyncio.run(provision(Path("/data"), **owner)) == "created"
            verify(client, owner, marker)
