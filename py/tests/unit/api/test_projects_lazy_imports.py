"""Every function-level import on the Projects surface must actually resolve.

`_invoke_assistant` opened with

    from app.services.llm_service import LLMConfig, initialize_llm

against a module that has never existed in this repository. `LLMConfig` lives in
`app.models.workflow_schemas` and `initialize_llm` in
`app.services.workflow_engine`. Every assistant call raised ModuleNotFoundError
and returned 502.

A module-level import would have been caught the first time anything imported
the file — including by collection of any test that touches the router. Deferred
inside a function body, it is invisible to the interpreter, to linters that do
not resolve imports, and to every test that does not actually execute that line.
The Projects surface uses deferred imports heavily and deliberately (to keep the
public runtime's import graph small and to break cycles), so the safety that
normally comes free had to be bought back explicitly.

This walks the AST rather than naming the imports, so it covers ones added
later — which is the whole point. It checks the attributes too: a module that
exists but no longer exports the name fails identically at runtime.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

_PY_ROOT = Path(__file__).resolve().parents[3]
_TARGETS = [
    _PY_ROOT / "app" / "api" / "project_runtime.py",
    _PY_ROOT / "app" / "api" / "projects.py",
    *sorted((_PY_ROOT / "app" / "services" / "projects").glob("*.py")),
]


def _module_name(path: Path, node: ast.ImportFrom) -> str:
    """Absolute dotted name, resolving `from ..x import y` against the file."""
    if not node.level:
        return node.module or ""
    parts = path.relative_to(_PY_ROOT).with_suffix("").parts
    base = parts[: len(parts) - node.level]
    return ".".join(base + ((node.module,) if node.module else ()))


def _deferred_imports() -> list[tuple[Path, ast.ImportFrom]]:
    found: list[tuple[Path, ast.ImportFrom]] = []
    for path in _TARGETS:
        tree = ast.parse(path.read_text())
        for function in ast.walk(tree):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(function):
                if isinstance(node, ast.ImportFrom):
                    found.append((path, node))
    return found


def test_there_are_deferred_imports_to_check():
    """Guards the guard: an empty sweep would pass silently and prove nothing."""
    assert _deferred_imports(), (
        "no function-level imports found on the Projects surface — either the "
        "file list in this test is stale, or the AST walk stopped working"
    )


def test_every_deferred_import_resolves():
    failures: list[str] = []

    for path, node in _deferred_imports():
        name = _module_name(path, node)
        location = f"{path.relative_to(_PY_ROOT)}:{node.lineno}"
        try:
            module = importlib.import_module(name)
        except Exception as exc:
            failures.append(f"{location} cannot import {name!r} ({type(exc).__name__}: {exc})")
            continue
        for alias in node.names:
            if not hasattr(module, alias.name):
                failures.append(f"{location} {name!r} has no attribute {alias.name!r}")

    assert not failures, (
        "deferred imports that would only fail once the code path runs:\n  "
        + "\n  ".join(failures)
    )
