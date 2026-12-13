"""Unit tests for app.integrations.package_loader.load_all_tool_schemas.

These tests pin down the contract the integrations-repo migration relies
on: package-provided schemas are authoritative, legacy *_integration.json
files act as a fallback only for names the package does not provide, and
malformed JSON does not poison the result set.
"""
import json
from pathlib import Path

import pytest

from app.integrations import package_loader


@pytest.fixture(autouse=True)
def _clear_discovery_cache():
    """Reset the module-level cache around every test so monkeypatching
    ``discover_package_integrations`` is observable."""
    package_loader.reset_cache()
    yield
    package_loader.reset_cache()


def _write_json(directory: Path, name: str, body: dict) -> None:
    (directory / f"{name}_integration.json").write_text(json.dumps(body))


def test_returns_package_schemas_when_no_legacy_path(monkeypatch):
    monkeypatch.setattr(
        package_loader,
        "discover_package_integrations",
        lambda: {"github": {"name": "github", "auth_schemas": []}},
    )

    schemas = package_loader.load_all_tool_schemas(legacy_tools_path=None)

    assert len(schemas) == 1
    assert schemas[0]["name"] == "github"
    assert schemas[0]["integration_type"] == "tool"


def test_legacy_path_provides_integrations_missing_from_package(
    monkeypatch, tmp_path: Path
):
    monkeypatch.setattr(
        package_loader, "discover_package_integrations", lambda: {}
    )
    _write_json(tmp_path, "mcp_server", {"name": "mcp_server", "auth_schemas": []})

    schemas = package_loader.load_all_tool_schemas(legacy_tools_path=tmp_path)

    assert [s["name"] for s in schemas] == ["mcp_server"]
    assert schemas[0]["integration_type"] == "tool"


def test_package_wins_on_name_collision_with_legacy(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(
        package_loader,
        "discover_package_integrations",
        lambda: {"github": {"name": "github", "version": "from-package"}},
    )
    _write_json(tmp_path, "github", {"name": "github", "version": "from-legacy"})

    schemas = package_loader.load_all_tool_schemas(legacy_tools_path=tmp_path)

    assert len(schemas) == 1
    assert schemas[0]["version"] == "from-package"


def test_package_and_legacy_union_when_no_collision(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(
        package_loader,
        "discover_package_integrations",
        lambda: {"github": {"name": "github"}},
    )
    _write_json(tmp_path, "mcp_server", {"name": "mcp_server"})

    schemas = package_loader.load_all_tool_schemas(legacy_tools_path=tmp_path)

    assert sorted(s["name"] for s in schemas) == ["github", "mcp_server"]


def test_missing_legacy_path_is_tolerated(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(
        package_loader,
        "discover_package_integrations",
        lambda: {"github": {"name": "github"}},
    )
    missing = tmp_path / "does-not-exist"

    schemas = package_loader.load_all_tool_schemas(legacy_tools_path=missing)

    assert [s["name"] for s in schemas] == ["github"]


def test_malformed_legacy_json_is_skipped_without_killing_the_run(
    monkeypatch, tmp_path: Path, caplog
):
    monkeypatch.setattr(
        package_loader, "discover_package_integrations", lambda: {}
    )
    _write_json(tmp_path, "good", {"name": "good"})
    (tmp_path / "broken_integration.json").write_text("not-valid-json{")

    with caplog.at_level("WARNING", logger=package_loader.logger.name):
        schemas = package_loader.load_all_tool_schemas(legacy_tools_path=tmp_path)

    assert [s["name"] for s in schemas] == ["good"]
    assert any("broken_integration.json" in r.message for r in caplog.records)


def test_returns_empty_list_when_no_sources_available(monkeypatch, tmp_path: Path):
    """Captures the failure mode the OAuth sync guard now defends against."""
    monkeypatch.setattr(
        package_loader, "discover_package_integrations", lambda: {}
    )

    schemas = package_loader.load_all_tool_schemas(legacy_tools_path=tmp_path)

    assert schemas == []
