"""No call site may disagree with the signature it calls.

`kb_is_managed` gained a required `organization_id` parameter. Two of its three callers were
updated; the third, `_gate_managed_ingest` in app/api/knowledge.py, was not. That function runs
first on all three knowledge-document endpoints, so every KB upload — staging and production —
answered "An unexpected internal server error occurred." for two weeks before anyone tried one.

The failure is invisible until the line executes. The import sits inside the function body, so
nothing resolves it at import time; `--strict-markers` and ruff do not check arity; and the one
test that names `kb_is_managed` calls it with the *new* signature, so it proved the callee right
while the stale caller went unread.

This is the same bought-back safety as test_projects_lazy_imports.py, one level up: that file
asserts deferred imports resolve to something, this one asserts the something can actually be
called the way the caller calls it.

Deliberately conservative — it resolves only what it can be sure of, and says how much that was:

  * module-level `def`/`async def`, reached through an import binding or from the same module
  * `self.method(...)` inside a class with no base class (a subclass may legitimately override
    with a different signature)
  * never `*args`/`**kwargs` or decorated definitions (a decorator can replace the callable),
    and never a name rebound by assignment or bound as a parameter

Anything outside that is skipped rather than guessed at, so a finding here is a real defect.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

_PY_ROOT = Path(__file__).resolve().parents[2]
_ROOTS = ("app", "migrations")


class _Signature:
    def __init__(self, node: ast.AST, module: str) -> None:
        args = node.args
        self.name = node.name
        self.module = module
        self.lineno = node.lineno
        self.positional = [p.arg for p in args.posonlyargs] + [p.arg for p in args.args]
        self.keyword_only = [p.arg for p in args.kwonlyargs]
        self.required_keyword_only = {
            p.arg for p, default in zip(args.kwonlyargs, args.kw_defaults) if default is None
        }
        self.required_positional = len(self.positional) - len(args.defaults)
        self.opaque = bool(args.vararg or args.kwarg or node.decorator_list)

    def drop_receiver(self) -> "_Signature":
        if self.positional and self.positional[0] in ("self", "cls"):
            self.positional = self.positional[1:]
            self.required_positional -= 1
        return self


def _module_name(path: Path) -> tuple[str, bool]:
    parts = path.relative_to(_PY_ROOT).with_suffix("").parts
    is_package = parts[-1] == "__init__"
    if is_package:
        parts = parts[:-1]
    return ".".join(parts), is_package


def _absolute_import(module: str, is_package: bool, node: ast.ImportFrom) -> str:
    if not node.level:
        return node.module or ""
    package = module if is_package else module.rpartition(".")[0]
    parts = package.split(".") if package else []
    parts = parts[: len(parts) - (node.level - 1)]
    prefix = ".".join(parts)
    if not node.module:
        return prefix
    return f"{prefix}.{node.module}" if prefix else node.module


def _bindings(tree: ast.AST, module: str, is_package: bool) -> dict[str, tuple]:
    """local name -> ('function', module, original name) | ('module', dotted name).

    Walks the whole tree so imports nested in a function body are included — those are
    precisely the ones no import-time check ever sees.
    """
    bindings: dict[str, tuple] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            target = _absolute_import(module, is_package, node)
            for alias in node.names:
                if alias.name != "*":
                    bindings[alias.asname or alias.name] = ("function", target, alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.partition(".")[0]
                bindings[local] = ("module", alias.name if alias.asname else local)
    return bindings


def _rebound_names(tree: ast.AST) -> set[str]:
    """Names assigned or bound as parameters. `def`/`class` names are NOT included: those are
    the definitions we want to resolve against, and excluding them would silently drop every
    same-module call from the sweep."""
    names: set[str] = set()

    def record(target: ast.AST) -> None:
        for node in ast.walk(target):
            if isinstance(node, ast.Name):
                names.add(node.id)

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            for parameter in args.posonlyargs + args.args + args.kwonlyargs:
                names.add(parameter.arg)
            for extra in (args.vararg, args.kwarg):
                if extra:
                    names.add(extra.arg)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                record(target)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.For, ast.AsyncFor)):
            record(node.target)
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            record(node.optional_vars)
    return names


def _class_of_each_call(tree: ast.AST) -> dict[int, str | None]:
    owner: dict[int, str | None] = {}

    def walk(node: ast.AST, class_name: str | None) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Call):
                owner[id(child)] = class_name
            walk(child, child.name if isinstance(child, ast.ClassDef) else class_name)

    walk(tree, None)
    return owner


def _mismatches(signature: _Signature, call: ast.Call) -> list[str]:
    if any(isinstance(a, ast.Starred) for a in call.args):
        return []
    keywords = [k.arg for k in call.keywords]
    if None in keywords:  # **kwargs at the call site — undecidable statically
        return []

    problems: list[str] = []
    given = len(call.args)
    if given > len(signature.positional):
        problems.append(
            f"passes {given} positional argument(s), definition accepts "
            f"{len(signature.positional)}"
        )

    bound = set(signature.positional[:given])
    for keyword in keywords:
        if keyword in bound:
            problems.append(f"duplicate value for {keyword!r}")
        if keyword not in set(signature.positional) | set(signature.keyword_only):
            problems.append(f"unexpected keyword {keyword!r}")
        bound.add(keyword)

    missing = [p for p in signature.positional[: signature.required_positional] if p not in bound]
    if missing:
        problems.append("missing required argument(s): " + ", ".join(missing))
    missing_keyword_only = sorted(k for k in signature.required_keyword_only if k not in bound)
    if missing_keyword_only:
        problems.append("missing required keyword(s): " + ", ".join(missing_keyword_only))
    return problems


def _sweep() -> tuple[list[str], int]:
    sources = sorted(
        path
        for root in _ROOTS
        for path in (_PY_ROOT / root).rglob("*.py")
        if "__pycache__" not in path.parts
    )

    parsed: dict[str, tuple[Path, ast.AST, bool]] = {}
    functions: dict[str, dict[str, _Signature]] = {}
    methods: dict[str, dict[str, tuple[dict[str, _Signature], bool]]] = {}

    for path in sources:
        module, is_package = _module_name(path)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        parsed[module] = (path, tree, is_package)
        functions[module] = {
            node.name: _Signature(node, module)
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        methods[module] = {
            node.name: (
                {
                    item.name: _Signature(item, f"{module}.{node.name}").drop_receiver()
                    for item in node.body
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                },
                bool(node.bases),
            )
            for node in ast.walk(tree)
            if isinstance(node, ast.ClassDef)
        }

    findings: list[str] = []
    checked = 0

    for module, (path, tree, is_package) in parsed.items():
        bindings = _bindings(tree, module, is_package)
        rebound = _rebound_names(tree)
        owner = _class_of_each_call(tree)

        for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
            func = call.func
            signature = None
            if isinstance(func, ast.Name):
                if func.id in rebound:
                    continue
                binding = bindings.get(func.id)
                if binding is None:
                    signature = functions.get(module, {}).get(func.id)
                elif binding[0] == "function":
                    signature = functions.get(binding[1], {}).get(binding[2])
            elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                if func.value.id == "self":
                    entry = methods.get(module, {}).get(owner.get(id(call)))
                    if entry and not entry[1]:
                        signature = entry[0].get(func.attr)
                elif func.value.id not in rebound:
                    binding = bindings.get(func.value.id)
                    if binding and binding[0] == "module":
                        signature = functions.get(binding[1], {}).get(func.attr)

            if signature is None or signature.opaque:
                continue
            checked += 1
            for problem in _mismatches(signature, call):
                findings.append(
                    f"{path.relative_to(_PY_ROOT)}:{call.lineno} calls {signature.name}() "
                    f"[defined {signature.module}:{signature.lineno}] — {problem}"
                )

    return findings, checked


_FINDINGS, _CHECKED = _sweep()

# Enough call sites must resolve for a clean result to mean anything. An earlier draft counted
# `def` names as rebound, which silently dropped every same-module call and still reported zero
# findings — a sweep that checks nothing passes just as quietly as one that checks everything.
_MINIMUM_COVERAGE = 1500


def test_the_sweep_actually_resolves_call_sites():
    assert _CHECKED >= _MINIMUM_COVERAGE, (
        f"only {_CHECKED} call sites resolved (expected at least {_MINIMUM_COVERAGE}) — "
        "the resolver is broken or the tree moved, so a clean run proves nothing"
    )


def test_no_call_site_disagrees_with_its_definition():
    assert not _FINDINGS, (
        f"call sites that raise TypeError the moment they run ({_CHECKED} checked):\n  "
        + "\n  ".join(_FINDINGS)
    )


def test_findings_are_reported_once_per_call_site():
    """A duplicated finding would mean the walk visits a call twice and the count is inflated."""
    counts = defaultdict(int)
    for finding in _FINDINGS:
        counts[finding] += 1
    assert not [f for f, n in counts.items() if n > 1]
