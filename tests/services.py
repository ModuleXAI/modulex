"""Single-installation checks using only synthetic, disposable resources."""
import base64
import json
import time
from urllib.parse import parse_qs, urlsplit

from cryptography.hazmat.primitives.asymmetric import ec
import httpx
import jwt


def verify_catalog_and_consent(call, client, private_value):
    """Only build a provider URL. Simulate a denied consent locally without following a redirect."""
    catalog = call("GET", "/integrations/browse", params={"paginate": "false", "include_details": "true"})
    tools = [item for item in catalog["integrations"] if item["integration_type"] == "tool"]
    assert len(tools) >= 179 and sum(len(item["actions"] or []) for item in tools) >= 1784
    print("Bundled integration catalog and action definitions OK", flush=True)

    origin = client.headers["Origin"]
    redirect = origin + "/backend/credentials/oauth2/callback"
    payload = {
        "integration_name": "github", "use_modulex_oauth": False, "redirect_uri": redirect,
        "custom_oauth_config": {"client_id": "offline", "client_secret": private_value},
    }
    call("POST", "/credentials/oauth2/initiate", 400, json={**payload, "redirect_uri": origin})
    result = call("POST", "/credentials/oauth2/initiate", json=payload)
    parsed = urlsplit(result["authorization_url"])
    assert parsed.scheme == "https" and parsed.hostname == "github.com"
    assert parse_qs(parsed.query)["redirect_uri"] == [redirect]
    state = result["state"]
    assert parse_qs(parsed.query)["state"] == [state]

    def denial(expected):
        response = client.get("/credentials/oauth2/callback", params={
            "state": state, "error": "access_denied", "error_description": "external-error-description",
        }, follow_redirects=False)
        assert response.status_code == 302
        url = response.headers["location"]
        assert url.startswith(origin + "/oauth/callback?")
        assert not any(value in url for value in (private_value, state, "external-error-description"))
        assert parse_qs(urlsplit(url).query)["error_code"] == [expected]

    denial("access_denied")
    denial("invalid_state")
    print("Browser-bound OAuth callback, denial and single-use state OK", flush=True)


def exercise_services(call, origin, org, workflow_id, tag):
    schedule = call("POST", "/schedules", json={
        "name": "Scheduled " + tag, "workflow_id": workflow_id,
        "schedule_type": "interval", "interval_seconds": 60,
    })
    path = "/schedules/" + schedule["id"]
    call("POST", path + "/pause")
    call("POST", path + "/resume")
    print("Schedule creation, pause and resume OK", flush=True)

    with httpx.Client(timeout=45, trust_env=False) as service:
        verify_mcp(call, service, origin, workflow_id, tag)
        verify_project(call, service, origin, workflow_id, tag)
        verify_scope(call, service, origin, org, tag)
    return path


def await_schedule(call, path):
    for _ in range(75):
        runs = call("GET", path + "/runs")["runs"]
        if runs and runs[0]["status"] == "succeeded":
            break
        assert not runs or runs[0]["status"] not in ("failed", "error")
        time.sleep(2)
    else:
        raise AssertionError("Scheduled deployment did not finish")
    call("DELETE", path)
    print("Scheduled workflow execution OK", flush=True)


def verify_mcp(call, service, origin, workflow_id, tag):
    published = call("POST", "/mcp/servers", 201, json={
        "name": "Test " + tag, "initial_key_name": "Offline",
        "builtin_tools": ["files_list", "knowledge_list"],
        "workflow_tools": [{"workflow_id": workflow_id, "external_name": "run_local"}],
    })
    server = published["server"]
    key = published["initial_key"]
    assert server["serve_url"] == origin + "/backend/mcp/serve/" + server["id"]
    assert key["key"] not in str(call("GET", "/mcp/servers/" + server["id"] + "/keys"))

    def rpc(method, params, *, revoked=False):
        result = service.post(server["serve_url"], headers={
            "Authorization": "Bearer " + key["key"], "Accept": "application/json, text/event-stream",
        }, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        if revoked:
            assert result.status_code == 401
            return
        assert result.status_code == 200 and key["key"] not in result.text
        return result.json()["result"]

    rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "local", "version": "1"}})
    assert "run_local" in {t["name"] for t in rpc("tools/list", {})["tools"]}
    assert not rpc("tools/call", {"name": "files_list", "arguments": {}})["isError"]
    run = rpc("tools/call", {"name": "run_local", "arguments": {}})
    assert not run["isError"] and tag in run["content"][0]["text"]
    call("DELETE", f"/mcp/servers/{server['id']}/keys/{key['id']}")
    rpc("tools/list", {}, revoked=True)
    print("MCP discovery, local workflow execution and key revocation OK", flush=True)


def verify_project(call, service, origin, workflow_id, tag):
    signer = ec.generate_private_key(ec.SECP256R1())
    public = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(signer.public_key()))
    raw = json.dumps(public, separators=(",", ":"), sort_keys=True).encode()
    issuer = "https://localhost"
    audience = "demo-" + tag
    project = call("POST", "/projects", 201, json={
        "name": "Project " + tag, "slug": "project-" + tag,
        "verifier": {"provider": "local", "issuer": issuer, "audience": audience,
                     "algorithms": ["ES256"], "aud_policy": "required",
                     "jwks_uri": "data:application/jwk+json;base64," + base64.b64encode(raw).decode()},
    })
    assert project["base_url"] == f"http://{project['subdomain_label']}.localhost:{urlsplit(origin).port}"
    endpoint = call("POST", "/projects/" + project["id"] + "/endpoints", 201, json={
        "name": "example", "kind": "workflow", "workflow_id": workflow_id, "binding_mode": "live",
    })

    def invoke(aud):
        token = jwt.encode({"sub": "local-test", "iss": issuer, "aud": aud,
                            "exp": int(time.time()) + 180}, signer, algorithm="ES256")
        return service.post(origin + endpoint["path"], json={}, headers={
            "Authorization": "Bearer " + token, "Host": urlsplit(project["base_url"]).netloc,
        })

    assert invoke("different-project").status_code == 401
    for _ in range(3):
        result = invoke(audience)
        assert result.status_code == 200, f"Project endpoint returned HTTP {result.status_code}"
        assert tag in result.text, "Project response did not contain the workflow output"
    print("Local project endpoint, audience and signature OK", flush=True)


def verify_scope(call, service, origin, org, tag):
    second = call("POST", "/organizations", json={"name": "Extra " + tag})["organization"]["id"]
    key = call("POST", "/api-keys", 201, json={"name": "Test " + tag, "organization_id": org})
    assert key["key"] not in str(call("GET", "/api-keys"))

    def listing(workspace):
        return service.get(origin + "/backend/workflows", headers={
            "Authorization": "Bearer " + key["key"], "X-Organization-ID": workspace,
        }).status_code

    assert listing(org) == 200
    assert listing(second) == 403
    call("DELETE", "/api-keys/" + key["id"])
    assert listing(org) == 401
    print("Workspace scope and API key revocation OK", flush=True)
