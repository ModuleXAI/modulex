"""An external end-user is not a ModuleX user, and must not be passed off as one.

`credential_usage_logs.user_id` carries a foreign key to `users`. The Project
assistant path fed it `str(endpoint.id)` — a `project_endpoints` primary key,
which is never a row in `users` — so the first LLM usage recording of any
assistant call would abort on the constraint and take the request down as
`502 assistant_failed`.

Proven against the live staging database before fixing:

    ERROR: insert or update on table "credential_usage_logs" violates foreign key
           constraint "credential_usage_logs_user_id_fkey"
    DETAIL: Key (user_id)=(cd3661fc-…) is not present in table "users".

The column is nullable exactly for callers with no human behind them, and the
row still carries `organization_id`, which is what the organization is billed
on. Credential *selection* never reads `user_id` — it resolves on organization,
integration and credential id — so passing None costs nothing.

This is the same defect class as the `mcp_server_id` crash on the workflow path:
a value that satisfies the signature and fails at the persistence layer. Both
were invisible to every test because neither path had ever served real traffic.
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

_RUNTIME = Path(__file__).resolve().parents[3] / "app" / "api" / "project_runtime.py"


def _initialize_llm_call() -> ast.Call:
    """The single `initialize_llm(...)` call that builds the assistant's model.

    Lives in `_build_assistant_agent`, which the buffered and streaming paths
    share. It used to be inline in `_invoke_assistant`; this guard follows the
    code rather than the name, because the argument it protects is the same
    either way.
    """
    tree = ast.parse(_RUNTIME.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "_build_assistant_agent":
            for inner in ast.walk(node):
                if (
                    isinstance(inner, ast.Call)
                    and isinstance(inner.func, ast.Name)
                    and inner.func.id == "initialize_llm"
                ):
                    return inner
    pytest.fail(
        "_build_assistant_agent no longer calls initialize_llm — re-check this guard"
    )


def test_the_assistant_never_forges_a_user_id():
    """Asserted on the source because the failure is a database constraint.

    Reproducing it for real needs Postgres, a credential and a live LLM call, so
    the cheap durable guard is that the argument is a literal None — anything
    else is either a real user (impossible here) or a forgery.
    """
    call = _initialize_llm_call()
    user_id = next((kw.value for kw in call.keywords if kw.arg == "user_id"), None)

    assert user_id is not None, "initialize_llm must be called with an explicit user_id"
    assert isinstance(user_id, ast.Constant) and user_id.value is None, (
        "the assistant path passed a non-None user_id to initialize_llm. There is no "
        "ModuleX user behind an external end-user's call, and credential_usage_logs."
        "user_id is FK-constrained to users — a forged id aborts the insert and 502s "
        "the request."
    )


def test_initialize_llm_admits_a_missing_user():
    """The signature has to permit what the caller now passes."""
    from app.services.workflow_engine import initialize_llm

    param = inspect.signature(initialize_llm).parameters["user_id"]
    annotation = str(param.annotation)
    assert "Optional" in annotation or "None" in annotation, (
        f"initialize_llm still declares user_id as {annotation!r}; the Project "
        "assistant path legitimately has no user"
    )


def test_the_usage_recorder_maps_a_missing_user_to_null():
    """Pins the downstream half, so None survives to the column rather than crashing."""
    source = (
        Path(__file__).resolve().parents[3]
        / "app" / "services" / "usage_service.py"
    ).read_text()
    assert "uuid.UUID(resolved_user_id) if resolved_user_id else None" in source, (
        "the credential-usage recorder no longer tolerates a missing user; a Project "
        "assistant call would start writing an invalid user_id again"
    )
