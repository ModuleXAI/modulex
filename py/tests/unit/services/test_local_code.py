"""Contract checks against the two real interpreters installed by prepare."""
import os
from pathlib import Path

import pytest

from app.services.code_sandbox import LocalSandbox, SandboxUnavailable, get_sandbox


def test_hosted_sandbox_requires_explicit_selection(monkeypatch):
    monkeypatch.delenv("MODULEX_CODE_PROVIDER", raising=False)
    monkeypatch.delenv("MODULEX_WASI_DIR", raising=False)
    monkeypatch.setenv("E2B_API_KEY", "test-fixture")
    with pytest.raises(SandboxUnavailable, match="Local Code"):
        get_sandbox()


@pytest.fixture
def sandbox(monkeypatch):
    path = os.getenv("MODULEX_WASI_DIR")
    if not path:
        pytest.skip("Set MODULEX_WASI_DIR to the prepared interpreter directory")
    monkeypatch.setenv("MODULEX_CODE_PROVIDER", "local")
    monkeypatch.setenv("MODULEX_TEST_PARENT", "fixture")
    value = get_sandbox()
    assert isinstance(value, LocalSandbox) and value.directory == Path(path)
    return value


@pytest.mark.asyncio
@pytest.mark.parametrize("language,code", [
    ("python", "import os\nprint('yes')\n[os.getenv('MODULEX_TEST_PARENT'), text, 21*2]"),
    ("javascript", "console.log('yes'); [std.getenv('MODULEX_TEST_PARENT') ?? null, text, 21*2]"),
])
async def test_inputs_as_data_without_host_environment(sandbox, language, code):
    text = "'\"ß\n{{name}}\\"
    result = await sandbox.run(language=language, code=code, variables={"text": text},
                               env={}, timeout_ms=30_000)
    assert result.ok and result.result == [None, text, 42] and result.stdout == "yes\n"
    assert not result.stderr


@pytest.mark.asyncio
@pytest.mark.parametrize("code", [
    "open('/data/private/SETUP_TOKEN').read()",
    "open('/lib/temp.txt', 'w')",
    "import socket\nsocket.socket()",
    "1 / 0",
])
async def test_no_host_storage_or_network(sandbox, code):
    result = await sandbox.run(language="python", code=code, variables={}, env={}, timeout_ms=30_000)
    assert not result.ok and result.error and not result.infrastructure_error


@pytest.mark.asyncio
async def test_limits(sandbox):
    async def run(code, timeout=30_000):
        return await sandbox.run(language="javascript", code=code, variables={}, env={}, timeout_ms=timeout)
    assert "timed out" in (await run("while (true) {}", 100)).error
    assert "output exceeds" in (await run("print('x'.repeat(1100000))")).error
    assert (await run("6 * 7")).result == 42


@pytest.mark.asyncio
async def test_repeated_guest_shutdown_preserves_results_and_output(sandbox):
    # The child must exit successfully as well as flush the expected JSON.
    for count in range(8):
        result = await sandbox.run(
            language="javascript", code="console.log(count); count * 2",
            variables={"count": count}, env={}, timeout_ms=30_000,
        )
        assert result.ok and result.result == count * 2
        assert result.stdout == f"{count}\n" and not result.stderr
