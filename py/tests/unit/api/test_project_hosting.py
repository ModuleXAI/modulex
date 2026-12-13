"""Project setup is optional for both local and remote installations."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.api import projects


@pytest.mark.parametrize(("domain", "custom", "hosting", "url"), [
    ("", False, "unconfigured", None),
    ("", True, "custom", None),
    ("localhost", False, "local", "http://sample.localhost:8090"),
    (" Projects.Example.org. ", True, "subdomain", "https://sample.projects.example.org"),
])
async def test_empty_workspace_reports_only_its_hosting_mode(monkeypatch, domain, custom, hosting, url):
    monkeypatch.setattr(projects.settings, "PROJECTS_BASE_DOMAIN", domain)
    monkeypatch.setattr(projects.settings, "FRONTEND_URL", "http://localhost:8090")
    monkeypatch.setattr(projects.settings, "PROJECTS_CUSTOM_DOMAIN_CNAME_TARGET", "ingress.example.org")
    monkeypatch.setattr(projects.settings, "PROJECTS_CUSTOM_DOMAIN_VERIFICATION_ID", "example" if custom else "")
    listing = AsyncMock(return_value=[])
    monkeypatch.setattr(projects.ProjectService, "list_projects", listing)
    org = uuid4()
    user = SimpleNamespace(current_organization_id=str(org))
    # Existing API consumers keep their plain array.
    assert await projects.list_projects(user, None) == []
    result = await projects.list_projects(user, None, include_hosting=True)
    assert result.model_dump() == {"items": [], "hosting": hosting}
    listing.assert_awaited_with(organization_id=org)

    project = SimpleNamespace(subdomain_label="sample", custom_domain="api.example.org",
                              custom_domain_status="verifying")
    assert projects._project_base_url(project) == url
    project.custom_domain_status = "active"
    assert projects._project_base_url(project) == "https://api.example.org"


@pytest.fixture
def operator(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[4] / "deploy"))
    import project_domain

    monkeypatch.setenv("PUBLIC_URL", "https://workspace.example.org")
    monkeypatch.setenv("PROJECTS_BASE_DOMAIN", "projects.example.org")
    monkeypatch.setenv("PROJECTS_CUSTOM_DOMAIN_CNAME_TARGET", "ingress.example.org")
    monkeypatch.setenv("PROJECTS_CUSTOM_DOMAIN_VERIFICATION_ID", "example")
    db = AsyncMock()
    monkeypatch.setattr(project_domain, "connect", AsyncMock(return_value=db))
    monkeypatch.setattr(project_domain, "check_domain", AsyncMock(return_value=SimpleNamespace(ok=True)))
    return project_domain, db


@pytest.mark.parametrize("host", ["workspace.example.org", "sample.projects.example.org"])
async def test_activation_keeps_installation_and_generated_addresses_separate(operator, host, tmp_path):
    command, _ = operator
    with pytest.raises(ValueError):
        await command.activate(tmp_path, uuid4(), host)
    command.connect.assert_not_awaited()
    command.check_domain.assert_not_awaited()


@pytest.mark.parametrize("failure", ["unverified", "dns_changed", "concurrent_edit", None])
async def test_activation_requires_current_dns_and_the_same_verified_project(operator, failure, tmp_path):
    command, db = operator
    project_id = uuid4()
    domain = "api.example.org"
    db.fetchval.side_effect = [
        None if failure == "unverified" else 7,
        None if failure == "concurrent_edit" else project_id,
    ]
    command.check_domain.return_value = SimpleNamespace(ok=failure != "dns_changed")
    if failure:
        with pytest.raises(ValueError):
            await command.activate(tmp_path, project_id, domain)
    else:
        await command.activate(tmp_path, project_id, domain)
    db.close.assert_awaited_once()
    if failure in ("unverified", "dns_changed"):
        assert db.fetchval.await_count == 1
    else:
        assert db.fetchval.await_args.args[1:] == (project_id, domain, 7)
    if failure == "unverified":
        command.check_domain.assert_not_awaited()
    else:
        command.check_domain.assert_awaited_once_with(
            domain, cname_target="ingress.example.org", verification_id="example"
        )
