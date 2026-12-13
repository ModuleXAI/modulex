"""Tests for the restricted expression evaluator that replaced eval() in workflow_engine.

Regression coverage for expression evaluation. Calling eval(expr, {"__builtins__": {}}, ns) is NOT a
sandbox — with no builtins an attacker still reaches ().__class__.__bases__[0].__subclasses__() and
from there subprocess.Popen. These tests pin that the escape routes are closed AND that legitimate
workflow conditions still evaluate.
"""
import math

import pytest

from app.services.safe_expr import safe_eval, UnsafeExpressionError


# --- the escapes that made the old eval() an RCE must all be rejected ---

@pytest.mark.parametrize("expr", [
    "().__class__.__bases__[0].__subclasses__()",
    "x.__class__",
    "x.__class__.__mro__",
    "().__class__",
    "(1).__class__.__bases__",
    "type(x)",                      # type() is not whitelisted
    "open('/etc/passwd')",
    "__import__('os')",
    "__import__('os').system('id')",
    "globals()",
    "locals()",
    "eval('1')",
    "exec('x=1')",
    "getattr(x, '__class__')",
    "[c for c in ().__class__.__bases__]",   # comprehension not allowed
    "(lambda: 1)()",                          # lambda not allowed
    "x if x.__class__ else 0",
])
def test_blocks_escapes_and_dunder(expr):
    with pytest.raises(UnsafeExpressionError):
        safe_eval(expr, {"x": 1})


def test_attribute_access_blocked_on_arbitrary_objects():
    # Even a benign-looking attribute on a namespace value is rejected — only the math module is
    # allowed to be dotted into.
    with pytest.raises(UnsafeExpressionError):
        safe_eval("s.upper()", {"s": "hi"})


# --- legitimate workflow conditions must keep working ---

def test_allows_legitimate_conditions():
    assert safe_eval("count < 10 and status == 'ok'", {"count": 3, "status": "ok"}) is True
    assert safe_eval("count < 10 and status == 'ok'", {"count": 30, "status": "ok"}) is False
    assert safe_eval("len(items) > 0", {"items": [1, 2]}) is True
    assert safe_eval("x * 2 + 1", {"x": 5}) == 11
    assert safe_eval("state['n'] >= 5", {"state": {"n": 7}}) is True


def test_chained_comparison_and_membership():
    assert safe_eval("0 < x < 10", {"x": 5}) is True
    assert safe_eval("0 < x < 10", {"x": 50}) is False
    assert safe_eval("'a' in tags", {"tags": ["a", "b"]}) is True
    assert safe_eval("'z' not in tags", {"tags": ["a", "b"]}) is True


def test_boolean_short_circuit_returns_operand():
    # Python semantics: `and`/`or` return the deciding operand, not a coerced bool.
    assert safe_eval("a or b", {"a": 0, "b": "fallback"}) == "fallback"
    assert safe_eval("a and b", {"a": "", "b": "x"}) == ""


def test_conditional_expression():
    assert safe_eval("'big' if n > 100 else 'small'", {"n": 5}) == "small"


def test_math_module_whitelisted_functions_work():
    # The MATH transform binds `math` in the namespace; math.floor(x) etc. must keep working.
    assert safe_eval("math.floor(x)", {"x": 3.9, "math": math}) == 3
    assert safe_eval("math.sqrt(x)", {"x": 16, "math": math}) == 4.0
    assert safe_eval("x * 2 + 10", {"x": 4}) == 18


def test_math_dangerous_attrs_still_blocked():
    # Only the whitelisted math attributes resolve; a non-whitelisted one is rejected even on math.
    with pytest.raises(UnsafeExpressionError):
        safe_eval("math.__loader__", {"math": math})


def test_unknown_name_rejected():
    with pytest.raises(UnsafeExpressionError):
        safe_eval("nonexistent + 1", {})


def test_runtime_errors_surface_as_unsafe_expression_error():
    with pytest.raises(UnsafeExpressionError):
        safe_eval("1 / 0", {})
    with pytest.raises(UnsafeExpressionError):
        safe_eval("state['missing']", {"state": {}})


def test_empty_and_oversized_expressions_rejected():
    with pytest.raises(UnsafeExpressionError):
        safe_eval("", {})
    with pytest.raises(UnsafeExpressionError):
        safe_eval("1 + " * 400 + "1", {})   # exceeds MAX_EXPR_LEN / MAX_NODES
