"""SSE for the Project assistant.

Negotiated on `Accept: text/event-stream`, so the customer keeps one endpoint and
one contract and a client that knows nothing about streaming keeps getting the
JSON it always got.

Deliberately NOT routed through Redis the way the in-app assistant is. That shape
exists so a browser tab can reconnect to a run it lost, and it costs a second
request, a run id and a channel. An embedded widget calling one endpoint needs
none of that.

Two properties here are not cosmetic:

* The request-scoped session is released BEFORE the response starts. FastAPI
  tears down yield-dependencies only after a response completes, so a stream
  would otherwise pin one pooled connection for its whole life. The pool is 10+5
  per replica and this endpoint admits 30 calls a minute lasting up to 230s.
* Bookkeeping runs in `finally`, because the likeliest ending is not an
  exception but a closed socket — an end-user navigating away mid-answer. The
  organization was charged before execution began, so a vanished request must
  still leave a closed log rather than a row stuck at `running`.
"""

from __future__ import annotations

import ast
import inspect
import json
from pathlib import Path

import pytest

from app.api.project_runtime import _sse, wants_stream

pytestmark = pytest.mark.unit

_RUNTIME = Path(__file__).resolve().parents[3] / "app" / "api" / "project_runtime.py"


class _Request:
    def __init__(self, accept):
        self.headers = {"accept": accept} if accept is not None else {}


@pytest.mark.parametrize(
    "accept,expected",
    [
        ("text/event-stream", True),
        ("text/event-stream; charset=utf-8", True),
        ("application/json, text/event-stream", True),
        ("TEXT/EVENT-STREAM", True),
        ("application/json", False),
        ("*/*", False),
        ("", False),
        (None, False),
    ],
)
def test_streaming_is_opt_in_through_accept(accept, expected):
    assert wants_stream(_Request(accept)) is expected


def test_the_frame_is_a_single_sse_event():
    frame = _sse({"type": "delta", "text": "hi"})
    assert frame.endswith("\n\n")
    assert frame.startswith("data: ")
    assert json.loads(frame[len("data: "):].strip()) == {"type": "delta", "text": "hi"}


def test_non_serialisable_values_do_not_break_the_frame():
    """A frame that raises mid-stream would truncate the answer with no event."""
    import uuid as _uuid

    frame = _sse({"type": "done", "id": _uuid.uuid4()})
    assert frame.startswith("data: ") and frame.endswith("\n\n")


def _function(name):
    tree = ast.parse(_RUNTIME.read_text())
    return next(
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
    )


def test_the_pooled_session_is_released_before_the_stream_starts():
    source = ast.get_source_segment(_RUNTIME.read_text(), _function("_run_assistant_endpoint"))
    assert "await db.close()" in source, (
        "the request session is not released before streaming; every open stream "
        "would pin one of the replica's 15 pooled connections for up to 230 seconds"
    )
    assert source.index("await db.close()") < source.index("StreamingResponse("), (
        "the session is released after the response starts, which is too late"
    )


def test_bookkeeping_runs_even_when_the_caller_disappears():
    """Asserted STRUCTURALLY, on the AST.

    The first version checked `"finally:" in source` and passed with the outer
    `finally` removed, because the function contains a second one. A substring
    is not a structure, and a guard that survives the thing it guards against is
    worse than no guard.
    """
    function = _function("_assistant_event_stream")
    outer_tries = [node for node in function.body if isinstance(node, ast.Try)]
    assert outer_tries, "the stream body is no longer wrapped in try/finally"

    finalbody = outer_tries[0].finalbody
    assert finalbody, (
        "the outer try has no finally; a client that disconnects mid-answer would "
        "leave the request log stuck at 'running' forever, after the organization "
        "had already been charged"
    )
    closed = any(
        isinstance(node, ast.Call)
        and getattr(node.func, "id", getattr(node.func, "attr", None)) == "close_request_log"
        for statement in finalbody
        for node in ast.walk(statement)
    )
    assert closed, "close_request_log is not reached from the finally block"


def test_a_failure_after_the_headers_is_an_event_not_a_status():
    source = ast.get_source_segment(_RUNTIME.read_text(), _function("_assistant_event_stream"))
    assert '"type": "error"' in source, (
        "a mid-stream failure has no way to reach the caller; the 200 was already "
        "sent when the stream opened"
    )


def test_both_paths_build_the_same_agent():
    """A difference between what a streaming and a buffered caller are served
    would be a difference in what the assistant can DO, decided by a header."""
    for name in ("_invoke_assistant", "_stream_assistant"):
        source = ast.get_source_segment(_RUNTIME.read_text(), _function(name))
        assert "_build_assistant_agent(" in source, (
            f"{name} builds its own agent; the two surfaces will drift"
        )


def test_the_stream_opens_its_own_sessions():
    """The request session is gone by then — anything else is a use-after-close."""
    source = ast.get_source_segment(_RUNTIME.read_text(), _function("_assistant_event_stream"))
    assert "AsyncSessionLocal()" in source
    assert "db: AsyncSession" not in source


def test_the_generator_yields_text_only():
    """It briefly yielded a (None, str) sentinel as its last item; a consumer that
    treated every yield as text would have appended a tuple to the answer."""
    source = inspect.getsource(
        __import__("app.api.project_runtime", fromlist=["x"])._stream_assistant
    )
    assert "yield None" not in source
