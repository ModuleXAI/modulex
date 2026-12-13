"""Restricted expression evaluator for user-supplied workflow conditions.

Replaces ``eval(expr, {"__builtins__": {}}, ns)``, which is NOT a sandbox: with no builtins an
attacker still reaches ``().__class__.__bases__[0].__subclasses__()`` and from there
``subprocess.Popen`` — i.e. RCE in the worker container, which holds an Azure managed identity.
(Incident 2026-07-16, remediation §5.) The only durable fix is an explicit node allowlist that
never permits arbitrary attribute access or arbitrary calls.

Grammar allowed:
  - literals (numbers, strings, bools, None, lists, tuples)
  - names bound in the caller-supplied ``namespace``
  - arithmetic (+ - * / // % **), unary +/-/not, boolean and/or (short-circuit), comparisons
    (incl. chained + in / not in), subscripting (``state['k']``), and the conditional ``a if c else b``
  - calls to whitelisted pure functions only (``len``, ``abs``, ``min``, ``max`` … see ``_SAFE_FUNCS``)

Explicitly NOT allowed: attribute access (blocks ``.__class__``) EXCEPT a narrow whitelist of
attributes on the ``math`` module when — and only when — ``math`` is bound in the namespace (used by
the MATH transform so ``math.floor(x)`` keeps working); lambdas, comprehensions, imports,
assignments, walrus, f-strings, starred args, keyword args.
"""
from __future__ import annotations

import ast
import math
import operator
from typing import Any, Dict, Optional

_BIN_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod, ast.Pow: operator.pow,
}
_CMP_OPS = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
    ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b,
}
_UNARY_OPS = {ast.Not: operator.not_, ast.USub: operator.neg, ast.UAdd: operator.pos}

# Whitelisted callables. NOTHING here can reach the type/class hierarchy or perform I/O.
_SAFE_FUNCS = {
    "len": len, "abs": abs, "min": min, "max": max, "round": round,
    "sum": sum, "int": int, "float": float, "str": str, "bool": bool,
    "sorted": sorted, "any": any, "all": all,
}

# Attributes readable on the `math` module ONLY (see module docstring). These are pure functions;
# permitting them does NOT weaken the sandbox because attribute access is gated on the value being
# the `math` module object itself (identity check), which an attacker cannot forge from an
# expression — the only way `math` enters scope is the caller putting it in `namespace`.
_MATH_ATTRS = frozenset({
    "floor", "ceil", "sqrt", "trunc", "exp", "log", "log10", "log2", "pow",
    "fabs", "hypot", "factorial", "gcd", "isnan", "isinf", "pi", "e", "tau",
})

# Every callable that may appear in the func position of a Call, by identity. Belt-and-suspenders:
# even if a func node somehow evaluates to an object, it is only invoked when it is one of these.
_ALLOWED_CALL_IDS = frozenset(
    [id(f) for f in _SAFE_FUNCS.values()]
    + [id(getattr(math, a)) for a in _MATH_ATTRS if callable(getattr(math, a, None))]
)

MAX_EXPR_LEN = 1000
MAX_NODES = 500


class UnsafeExpressionError(ValueError):
    """Raised when an expression uses a construct outside the allowlist, or is malformed."""


def safe_eval(expression: str, namespace: Optional[Dict[str, Any]] = None) -> Any:
    """Evaluate a boolean/arithmetic expression against ``namespace``.

    Raises UnsafeExpressionError for anything outside the grammar in the module docstring, and for
    ordinary runtime errors (NameError/TypeError/ZeroDivisionError/KeyError) so callers can treat a
    single exception type as "expression rejected or failed".
    """
    ns = namespace or {}
    if not isinstance(expression, str) or not expression.strip():
        raise UnsafeExpressionError("Expression missing or empty")
    if len(expression) > MAX_EXPR_LEN:
        raise UnsafeExpressionError(f"Expression too long (> {MAX_EXPR_LEN} chars)")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as e:
        raise UnsafeExpressionError(f"Invalid expression syntax: {e}") from None

    # Bound the tree size so a length-capped-but-deeply-nested expression cannot blow the stack.
    if sum(1 for _ in ast.walk(tree)) > MAX_NODES:
        raise UnsafeExpressionError("Expression too complex")

    def _ev(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return _ev(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id in ns:
                return ns[node.id]
            if node.id in _SAFE_FUNCS:
                return _SAFE_FUNCS[node.id]
            raise UnsafeExpressionError(f"Unknown name: {node.id}")
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            return _BIN_OPS[type(node.op)](_ev(node.left), _ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return _UNARY_OPS[type(node.op)](_ev(node.operand))
        if isinstance(node, ast.BoolOp):
            # Short-circuit with Python semantics (return the deciding operand, not a coerced bool).
            if isinstance(node.op, ast.And):
                result: Any = True
                for v in node.values:
                    result = _ev(v)
                    if not result:
                        return result
                return result
            result = False
            for v in node.values:
                result = _ev(v)
                if result:
                    return result
            return result
        if isinstance(node, ast.Compare):
            left = _ev(node.left)
            for op, comp in zip(node.ops, node.comparators):
                if type(op) not in _CMP_OPS:
                    raise UnsafeExpressionError(f"Operator not allowed: {type(op).__name__}")
                right = _ev(comp)
                if not _CMP_OPS[type(op)](left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.Call):
            if node.keywords:
                raise UnsafeExpressionError("Keyword arguments are not allowed")
            if any(isinstance(a, ast.Starred) for a in node.args):
                raise UnsafeExpressionError("Argument unpacking is not allowed")
            func = _ev(node.func)
            if id(func) not in _ALLOWED_CALL_IDS:
                raise UnsafeExpressionError("Only whitelisted functions may be called")
            return func(*[_ev(a) for a in node.args])
        if isinstance(node, ast.Attribute):
            # Attribute access is the escape hatch (``().__class__``). Permit it ONLY on the `math`
            # module object itself, for a whitelisted attribute. Any other value → rejected.
            value = _ev(node.value)
            if value is math and node.attr in _MATH_ATTRS:
                return getattr(math, node.attr)
            raise UnsafeExpressionError("Attribute access is not allowed")
        if isinstance(node, ast.Subscript):
            return _ev(node.value)[_ev(node.slice)]
        if isinstance(node, ast.Index):  # py<3.9 slice wrapper, harmless on 3.9+
            return _ev(node.value)  # type: ignore[attr-defined]
        if isinstance(node, (ast.List, ast.Tuple)):
            return [_ev(e) for e in node.elts]
        if isinstance(node, ast.IfExp):
            return _ev(node.body) if _ev(node.test) else _ev(node.orelse)
        raise UnsafeExpressionError(f"Construct not allowed: {type(node).__name__}")

    try:
        return _ev(tree)
    except UnsafeExpressionError:
        raise
    except Exception as e:  # NameError / TypeError / ZeroDivisionError / KeyError / IndexError …
        raise UnsafeExpressionError(f"Expression evaluation failed: {type(e).__name__}: {e}") from None
