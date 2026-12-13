"""No function body may reference a name nothing defines.

Python resolves a global inside a function body at CALL time, not at import time. So a name that
was deleted — or never existed — leaves a module that imports cleanly, a tool that binds cleanly,
and a call that dies with `NameError` the first time a user reaches it. Nothing before that point
fails, which is why this keeps happening and why it always reaches production-shaped environments
rather than a test run.

Twice now:

  * a deferred import of a module that did not exist survived inside a function body, and every
    call to it returned 502.
  * retiring the v1 composer toolset deleted two constants that were locals of the retired tool
    while a SURVIVING tool read them out of the same closure. The composer imported, the tool bound,
    and every attempt to set a workflow input parameter failed with
    `NameError: name '_INPUT_PARAM_ALLOWED_TYPES' is not defined`.

Both times the response was "AST-sweep function bodies after deleting anything", written down as a
working convention. A convention is not a guard: the second one happened anyway, and was found by a
person using the product. This is the sweep, run on every commit.

The check is deliberately coarse — it collects every binding anywhere in a module and complains
only about names bound NOWHERE. That misses a name defined in one function and used in another
(legal at module scope, which is what the composer bug abused), but it never guesses: a failure
here is always a real free name.
"""
from __future__ import annotations

import ast
import builtins
import pathlib

import pytest

_APP = pathlib.Path(__file__).resolve().parents[2] / "app"

# Module-level dunders the interpreter provides. Not defined by any statement, so a name-collecting
# pass cannot see them; every one of them is genuinely available at runtime.
_MODULE_DUNDERS = {"__file__", "__name__", "__doc__", "__package__", "__spec__", "__loader__"}

_ALLOWED = set(dir(builtins)) | _MODULE_DUNDERS


def _bound_names(tree: ast.AST) -> set[str]:
    """Every name this module binds, by any means, anywhere."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            names.update(node.names)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.alias) and node.asname:
            names.add(node.asname)
    return names


def _free_names(path: pathlib.Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text())
    bound = _bound_names(tree) | _ALLOWED
    return sorted(
        {
            (node.lineno, node.id)
            for node in ast.walk(tree)
            if isinstance(node, ast.Name)
            and isinstance(node.ctx, ast.Load)
            and node.id not in bound
        }
    )


_MODULES = sorted(_APP.rglob("*.py"))


def test_the_sweep_actually_reads_the_application():
    """A path typo would make every case below pass by scanning nothing — the same failure shape
    this file exists to catch."""
    assert len(_MODULES) > 100, f"only found {len(_MODULES)} modules under {_APP}"


@pytest.mark.parametrize("path", _MODULES, ids=lambda p: str(p.relative_to(_APP)))
def test_no_module_references_a_name_nothing_defines(path):
    free = _free_names(path)
    assert not free, "\n".join(
        f"{path.relative_to(_APP)}:{line} references undefined {name!r}" for line, name in free
    )
