"""Validate hosted installation contracts locally. Never apply Railway, Render or Azure changes."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import secrets
import subprocess
import tempfile
import uuid
from pathlib import Path
from unittest.mock import patch

import jsonschema
import yaml

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    path = ROOT / name
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rejected(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError("Unsafe configuration accepted")


def origin():
    hosting = load("deploy/hosting.py")
    with patch.dict(os.environ, {}, clear=True):
        assert hosting.public_origin(8080, False)[0] == "http://localhost:8080"
        os.environ["MODULEX_HOSTING"] = "railway"
        rejected(hosting.public_origin, 8080, False)
        os.environ["RAILWAY_PUBLIC_DOMAIN"] = "generated.example.org"
        assert hosting.public_origin(8080, False)[0] == "https://generated.example.org"
        for url in ("http://example.org", "https://bad..host", "https://localhost", "https://test:pass@example.org",
                    "https://example.org:0", "https://healthcheck.railway.app", "https://example.org:"):
            os.environ["PUBLIC_URL"] = url
            rejected(hosting.public_origin, 8080, False)
        os.environ["PUBLIC_URL"] = "https://store.example.org"
        assert hosting.public_origin(8080, False)[0] == os.environ["PUBLIC_URL"]
        rejected(hosting.public_origin, 8080, True)
        os.environ["MODULEX_HOSTING"] = "azure"
        rejected(hosting.check_storage, ROOT, False)
        os.environ["MODULEX_INITIAL_SETUP_CODE"] = secrets.token_urlsafe(48)
        rejected(hosting.initial_code)
    print("HTTPS origin and storage safeguards passed")


def railway():
    installer = load(".railway/install.py")
    target = str(uuid.uuid4())
    calls = []

    def record(args, *, cwd, check, env):
        assert cwd == ROOT and check
        assert "_" not in env and env.get("PATH") == os.environ.get("PATH")
        assert args[-4:] == ["--project", target, "--environment", "production"]
        assert all(arg not in args for arg in ("--confirm-destructive", "--decrypt-variables", "--show-values"))
        calls.append(args[:-4])

    def apply(answer):
        installer.install(target, "production", execute=record, confirm=lambda _: answer)

    rejected(apply, "")
    assert calls == [["railway", "config", "plan"]]
    calls.clear()
    apply(target)
    assert calls == [
        ["railway", "config", "plan"],
        ["railway", "config", "apply", "--yes"],
        ["railway", "domain", "--service", "modulex", "--port", "8080"],
        ["railway", "redeploy", "--service", "modulex", "--from-source", "--yes"],
    ]
    print("Railway plan, cancellation and command arguments verified using a recorder")


def validate(path, schema):
    document = yaml.safe_load((ROOT / path).read_text())
    jsonschema.validate(document, json.loads(schema.read_text()))
    return document


def render(schema):
    (app,) = validate("render.yaml", schema)["services"]
    assert app["runtime"] == "docker" and app["healthCheckPath"] == "/readyz"
    assert app["numInstances"] == 1 and app["autoDeployTrigger"] == "off"
    assert app["disk"]["mountPath"] == "/data" and app["disk"]["sizeGB"] >= 5
    variables = {v["key"]: v for v in app["envVars"]}
    assert variables["PORT"]["value"] == "8080"
    assert variables["MODULEX_HOSTING"]["value"] == "render"
    assert variables["MODULEX_INITIAL_SETUP_CODE"] == {"key": "MODULEX_INITIAL_SETUP_CODE", "generateValue": True}
    print("Render Blueprint schema, disk, secret and health checks passed")


def azure(schema, home):
    wrapper = load("infra/azure.py")
    config = validate("azure.yaml", schema)
    assert config["workflows"]["up"]["steps"] == [{"azd": "provision"}]
    result = subprocess.run(["bicep", "build", "infra/main.bicep", "--stdout"], cwd=ROOT,
                            capture_output=True, check=True, text=True)
    assert not result.stderr.strip(), "Check Bicep warnings"
    arm = json.loads(result.stdout)
    nested = arm["resources"][1]["properties"]["template"]
    for doc in (arm, nested):
        for name, kind in (("administratorPassword", "securestring"), ("databaseSettings", "secureobject"),
                           ("registry", "secureobject")):
            assert doc["parameters"][name]["type"].lower() == kind
            assert name not in json.dumps(doc["outputs"])
    resources = {item["type"]: item.get("properties", {}) for item in nested["resources"]}
    pg = resources["Microsoft.DBforPostgreSQL/flexibleServers"]
    assert pg["network"]["publicNetworkAccess"] == "Disabled" and pg["version"] == "15"
    assert resources["Microsoft.DBforPostgreSQL/flexibleServers/configurations"]["value"] == "VECTOR,PG_TRGM"
    app = resources["Microsoft.App/containerApps"]
    assert app["configuration"]["ingress"]["allowInsecure"] is False
    template = app["template"]
    assert template["scale"] == {"minReplicas": 1, "maxReplicas": 1}
    (running,) = template["containers"]
    (init,) = template["initContainers"]
    assert "admin" not in json.dumps(running) and "admin" in json.dumps(init)
    assert running["image"] == init["image"]
    assert (ROOT / "VERSION").read_text().strip() == arm["parameters"]["image"]["defaultValue"].split(":")[-1]

    with patch.dict(os.environ, {"HOME": str(home), "AZD_COLLECT_TELEMETRY": "no"}):
        rejected(wrapper.workspace, "../outside")
        project = wrapper.workspace("dry-run")
        material = wrapper.settings(project)
        assert (project / "installation.json").stat().st_mode & 0o777 == 0o600
        registry = {"user": "fixture", "token": secrets.token_hex(24)}
        with wrapper.project(project, material, registry, None) as work:
            spec = yaml.safe_load((work / "azure.yaml").read_text())
            jsonschema.validate(spec, json.loads(schema.read_text()))
            parameters = work / spec["infra"]["path"] / "main.parameters.json"
            assert parameters.stat().st_mode & 0o777 == 0o600
            params = json.loads(parameters.read_text())["parameters"]
            assert params["registry"]["value"] == registry
            assert params["databaseSettings"]["value"] == material["databaseSettings"]
            assert not (work / ".azure").is_symlink()
            subprocess.run(["azd", "env", "list", "--no-prompt"], cwd=work, capture_output=True, check=True)
        assert not parameters.exists() and not (work / "azure.yaml").exists()
        assert material == wrapper.settings(project)
        (project / "installation.json").unlink()
        rejected(wrapper.settings, project)
    print("Azure schema, Bicep, secure parameters, azd state and key reuse checks passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render-schema", required=True, type=Path)
    parser.add_argument("--azd-schema", required=True, type=Path)
    args = parser.parse_args()
    origin()
    railway()
    render(args.render_schema)
    with tempfile.TemporaryDirectory() as tmp:
        azure(args.azd_schema, Path(tmp))
