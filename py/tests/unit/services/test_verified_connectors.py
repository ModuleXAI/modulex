"""Connector checks must use the same verified driver connection as the tool."""
from importlib import import_module
import secrets
import ssl
from unittest.mock import AsyncMock

import pytest

from app.services.credential_service import _check_database_login
from modulex_integrations.verified_tls import database_tls, obsidian_base


@pytest.fixture(autouse=True)
def private_installation(monkeypatch):
    monkeypatch.delenv("MODULEX_CONNECTOR_CA_FILE", raising=False)
    monkeypatch.delenv("MODULEX_OBSIDIAN_URL", raising=False)


@pytest.mark.parametrize("host", ["127.0.0.1", "::1"])
def test_plain_database_requires_explicit_loopback(host):
    assert database_tls({"host": host}).check_hostname
    assert database_tls({"host": host, "ssl_mode": "disabled"}) is False
    with pytest.raises(ValueError):
        database_tls({"host": "db.example.org", "ssl_mode": "disabled"})


def test_operator_ca_must_load(monkeypatch, tmp_path):
    monkeypatch.setenv("MODULEX_CONNECTOR_CA_FILE", str(tmp_path / "missing.pem"))
    with pytest.raises(OSError):
        database_tls({"host": "db.example.org"})


def test_obsidian_origin_is_selected_by_operator(monkeypatch):
    assert obsidian_base() == "https://127.0.0.1:27124"
    approved = "https://notes.example.org/api"
    monkeypatch.setenv("MODULEX_OBSIDIAN_URL", approved + "/")
    assert obsidian_base(approved) == approved
    with pytest.raises(ValueError):
        obsidian_base("https://elsewhere.example.org")
    monkeypatch.setenv("MODULEX_OBSIDIAN_URL", "http://notes.example.org")
    with pytest.raises(ValueError):
        obsidian_base()


@pytest.mark.asyncio
@pytest.mark.parametrize("name,driver,port,close", [
    ("mysql", "aiomysql", 3306, "ensure_closed"),
    ("postgresql", "asyncpg", 5432, "close"),
])
async def test_database_check_uses_manifest_and_driver(monkeypatch, caplog, name, driver, port, close):
    source = import_module(f"modulex_integrations.tools.{name}.manifest")
    schema = source.manifest.auth_schemas[0].model_dump()
    values = {"HOST": "db.example.org", "USER": "fixture", "PASSWORD": secrets.token_urlsafe(),
              "DATABASE": "sample"}
    raw = {f"{name.upper()}_{key}": value for key, value in values.items()}
    connect = AsyncMock()
    monkeypatch.setattr(import_module(driver), "connect", connect)
    result = await _check_database_login(name, raw, schema, "custom")
    assert result["is_valid"]
    connect.assert_awaited_once()
    args = connect.await_args.kwargs
    assert args["host"] == values["HOST"] and args["password"] == values["PASSWORD"]
    assert args["port"] == port and args["user"] == "fixture"
    assert args["ssl"].check_hostname and args["ssl"].verify_mode == ssl.CERT_REQUIRED
    getattr(connect.return_value, close).assert_awaited_once_with()
    connect.side_effect = RuntimeError(values["PASSWORD"])
    failed = await _check_database_login(name, raw, schema, "custom")
    assert not failed["is_valid"]
    assert values["PASSWORD"] not in repr((result, failed, caplog.text))
    assert values["HOST"] not in repr((result, failed, caplog.text))
    connect.reset_mock()
    incomplete = await _check_database_login(name, {}, schema, "custom")
    assert not incomplete["is_valid"]
    connect.assert_not_called()
