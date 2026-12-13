"""Run Code nodes in an isolated local guest or an explicitly selected provider.

Values cross the boundary as data. Access to deployment credentials is never inherited.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
import time
import logging
import os
from dataclasses import dataclass, field as dc_field
from typing import Any, Dict, List, Optional, Protocol

logger = logging.getLogger(__name__)

SUPPORTED_LANGUAGES = ("python", "javascript")

MAX_TIMEOUT_MS = 120_000
DEFAULT_TIMEOUT_MS = 30_000


@dataclass
class SandboxResult:
    """What came back. Never raises for code that merely failed — a traceback is an OUTPUT.

    That distinction is the whole reason the composer can write, run and repair a snippet in one
    turn: a failing program has to come back as text it can read, not as an exception that ends the
    turn.
    """

    ok: bool
    result: Any = None
    stdout: str = ""
    stderr: str = ""
    error: Optional[str] = None
    execution_ms: int = 0
    # Set when the sandbox itself was unavailable, as opposed to the code failing. The caller
    # treats these differently: one is the author's problem, the other is ours.
    infrastructure_error: bool = False

    def as_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "result": self.result,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "error": self.error,
            "execution_ms": self.execution_ms,
        }


class SandboxUnavailable(Exception):
    """No sandbox is configured. Distinct from code that failed, and named so the message says
    which of the two happened."""


class CodeSandbox(Protocol):
    """What a sandbox has to do. Deliberately one method — everything else is a detail of the
    provider, and a wider interface would make the fake a second implementation to maintain."""

    async def run(
        self,
        *,
        language: str,
        code: str,
        variables: Dict[str, Any],
        timeout_ms: int,
        env: Dict[str, str],
    ) -> SandboxResult:
        ...


# --------------------------------------------------------------------------- preamble

def build_preamble(language: str, variables: Dict[str, Any]) -> str:
    """Bind injected values to names, as data.

    The values travel as a single JSON document and are bound by the sandbox's own parser, so a
    value containing quotes, braces or a whole program is data and stays data. Interpolating them
    into the source is the injection this exists to prevent.
    """
    payload = json.dumps(variables, default=str)
    if language == "python":
        return (
            "import json as __json\n"
            f"__vars = __json.loads({payload!r})\n"
            "globals().update(__vars)\n"
        )
    # JSON is a subset of JavaScript object syntax, but it is still parsed rather than spliced, so
    # the same guarantee holds.
    return (
        f"const __vars = JSON.parse({json.dumps(payload)});\n"
        + "".join(f"const {name} = __vars[{name!r}];\n" for name in variables)
    )


def clamp_timeout(timeout_ms: Optional[int]) -> int:
    if not timeout_ms:
        return DEFAULT_TIMEOUT_MS
    return max(1, min(int(timeout_ms), MAX_TIMEOUT_MS))


# --------------------------------------------------------------------------- providers

class E2BSandbox:
    """Firecracker microVMs, started per execution.

    Imported lazily so a deployment that never runs code does not carry the dependency, and so an
    absent package is reported as "sandbox not installed" rather than as an ImportError at startup.
    """

    def __init__(
        self, api_key: str, template: Optional[str] = None, allow_network: bool = False
    ):
        self._api_key = api_key
        self._template = template
        self._allow_network = allow_network

    async def run(
        self,
        *,
        language: str,
        code: str,
        variables: Dict[str, Any],
        timeout_ms: int,
        env: Dict[str, str],
    ) -> SandboxResult:
        try:
            from e2b_code_interpreter import AsyncSandbox
        except ImportError as exc:
            raise SandboxUnavailable(
                "Code execution needs the e2b-code-interpreter package, which is not installed."
            ) from exc

        source = build_preamble(language, variables) + code
        kwargs: Dict[str, Any] = {
            "api_key": self._api_key,
            "envs": env or {},
            # The sandbox runs on the provider's infrastructure, so it cannot reach OUR private
            # network or metadata service — the reason `http_egress` exists does not apply here.
            # It is still the one outbound path that guard does not cover, so it is declared
            # rather than left to a default nobody chose.
            "allow_internet_access": self._allow_network,
        }
        if self._template:
            kwargs["template"] = self._template

        sandbox = await AsyncSandbox.create(**kwargs)
        try:
            execution = await sandbox.run_code(
                source,
                # Passed straight through: the SDK's language set is
                # python/javascript/typescript/r/java/bash, so an abbreviation like "js" is not a
                # value it recognises — it would be accepted by the type (which widens to str) and
                # then not understood by the runtime.
                language=language,
                timeout=timeout_ms / 1000,
            )
        finally:
            # Always, even on timeout: an orphaned microVM is billed until it is reaped.
            try:
                await sandbox.kill()
            except Exception:
                logger.warning("Sandbox cleanup failed")

        stdout = "".join(getattr(execution.logs, "stdout", []) or [])
        stderr = "".join(getattr(execution.logs, "stderr", []) or [])
        if execution.error:
            return SandboxResult(
                ok=False,
                stdout=stdout,
                stderr=stderr,
                error=f"{execution.error.name}: {execution.error.value}",
            )
        results = getattr(execution, "results", None) or []
        return SandboxResult(
            ok=True,
            result=getattr(results[-1], "text", None) if results else None,
            stdout=stdout,
            stderr=stderr,
        )


# Keep parallel WebAssembly compilations bounded per application process.
_local_slots = asyncio.Semaphore(2)


@dataclass
class LocalSandbox:
    directory: Path

    async def run(self, *, language, code, variables, timeout_ms, env) -> SandboxResult:
        if language not in SUPPORTED_LANGUAGES:
            return SandboxResult(ok=False, error="Unsupported Code language.")
        if env:
            return SandboxResult(ok=False, error="Local Code does not expose credentials.")
        try:
            payload = json.dumps({"code": code, "variables": variables},
                                 default=str, allow_nan=False).encode()
        except (RecursionError, ValueError):
            return SandboxResult(ok=False, error="Invalid Code input.")
        if len(payload) > 8 * 1024 * 1024:
            return SandboxResult(ok=False, error="Code input exceeds 8 MiB.")
        started = time.monotonic()
        try:
            async with asyncio.timeout(clamp_timeout(timeout_ms) / 1000), _local_slots:
                proc = await asyncio.create_subprocess_exec(
                    sys.executable, "-IB", str(Path(__file__).with_name("code_guest.py")),
                    str(self.directory), language,
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL, env={}, close_fds=True, cwd="/",
                )
                try:
                    stdout, _ = await proc.communicate(payload)
                finally:
                    if proc.returncode is None:
                        try:
                            proc.kill()
                        except ProcessLookupError:
                            pass
                        await proc.wait()
                if proc.returncode == 72:
                    return SandboxResult(ok=False, error="Code output exceeds 1 MiB.")
                if proc.returncode:
                    raise SandboxUnavailable("The local Code interpreter could not run.")
                response = SandboxResult(**json.loads(stdout))
        except TimeoutError:
            response = SandboxResult(ok=False, error="Code execution timed out.")
        except (OSError, ValueError, RecursionError):
            raise SandboxUnavailable("The local Code interpreter is unavailable.") from None
        response.execution_ms = int((time.monotonic() - started) * 1000)
        return response


def get_sandbox() -> CodeSandbox:
    provider = os.getenv("MODULEX_CODE_PROVIDER", "local")
    if provider == "local":
        directory = Path(os.getenv("MODULEX_WASI_DIR", ""))
        if not directory.is_absolute() or not all(
            (directory / name).is_file() for name in ("python.wasm", "qjs.wasm")
        ):
            raise SandboxUnavailable("Local Code is not configured. Prepare the WASI interpreters.")
        return LocalSandbox(directory)
    if provider != "e2b":
        raise SandboxUnavailable("Code execution is not configured on this installation.")
    api_key = os.getenv("E2B_API_KEY")
    if not api_key:
        raise SandboxUnavailable("Code execution is not configured. E2B_API_KEY is unset.")
    return E2BSandbox(
        api_key,
        os.getenv("E2B_TEMPLATE") or None,
        allow_network=os.getenv("E2B_ALLOW_NETWORK", "false").lower() == "true",
    )


def sandbox_configured() -> bool:
    try:
        get_sandbox()
    except SandboxUnavailable:
        return False
    return True


# --------------------------------------------------------------------------- the fake

@dataclass
class FakeSandbox:
    """Records what it was asked to run. The tests' sandbox, and the reason the interface exists.

    Every rule worth pinning is observable here: that variables arrived as data rather than spliced
    text, that only named credentials reached the environment, and that the timeout was clamped.
    """

    response: SandboxResult = dc_field(default_factory=lambda: SandboxResult(ok=True, result=None))
    calls: List[Dict[str, Any]] = dc_field(default_factory=list)

    async def run(
        self,
        *,
        language: str,
        code: str,
        variables: Dict[str, Any],
        timeout_ms: int,
        env: Dict[str, str],
    ) -> SandboxResult:
        self.calls.append(
            {
                "language": language,
                "code": code,
                "variables": variables,
                "timeout_ms": timeout_ms,
                "env": env,
                "source": build_preamble(language, variables) + code,
            }
        )
        return self.response
