"""Pinned arguments scope an organization's credential down to one end-user.

The organization's credential reaches the customer's entire dataset. Without a
scope, "delete my appointment" and "delete every appointment" are the same tool
call with different arguments — and the arguments are chosen by a model reading
a stranger's sentence. ModuleX cannot infer which rows belong to whom, because
the data model is the customer's, not ours.

So the customer declares the mapping once, per endpoint::

    {"pinned_arguments": {"appointments": {"customer_ref": "{external_subject}"}}}

and the runtime resolves it against the VERIFIED token subject on every call.
The model can neither set nor override it.

The resolver fails closed on purpose. An unresolved placeholder would travel
onward as the literal text "{customer_id}", and a remote API that does not
recognise a filter value very often ignores it rather than rejecting it —
silently turning a scoped query into an unscoped one. That failure would look
like success right up to the data breach.
"""

from __future__ import annotations

import uuid

import pytest

from app.services.projects.assistant import (
    AssistantGrant,
    PinnedArgumentError,
    build_system_prompt,
    resolve_pinned_arguments,
)

pytestmark = pytest.mark.unit

SUBJECT = "auth0|6a6f8ac96fe8fbec02e1eff9"
USER_ID = uuid.UUID("fcd010f9-dc23-454c-aa79-6cf56ddf82a3")


def _resolve(raw):
    return resolve_pinned_arguments(raw, external_subject=SUBJECT, external_user_id=USER_ID)


def test_the_verified_subject_is_substituted():
    resolved = _resolve({"appointments": {"customer_ref": "{external_subject}"}})
    assert resolved == {"appointments": {"customer_ref": SUBJECT}}


def test_our_own_row_id_is_available_too():
    resolved = _resolve({"tables": {"owner": "{external_user_id}"}})
    assert resolved == {"tables": {"owner": str(USER_ID)}}


def test_a_placeholder_may_be_embedded_in_a_larger_value():
    resolved = _resolve({"crm": {"external_key": "idp:{external_subject}"}})
    assert resolved == {"crm": {"external_key": f"idp:{SUBJECT}"}}


def test_non_string_values_pass_through():
    resolved = _resolve({"api": {"limit": 25, "active": True}})
    assert resolved == {"api": {"limit": 25, "active": True}}


def test_an_unknown_placeholder_is_refused():
    """It would otherwise be sent onward as the literal text "{tenant_id}"."""
    with pytest.raises(PinnedArgumentError, match="unresolved placeholder"):
        _resolve({"crm": {"tenant": "{tenant_id}"}})


def test_a_value_resolving_to_empty_is_refused():
    """An empty scope is not a scope — it is every row."""
    with pytest.raises(PinnedArgumentError, match="empty"):
        resolve_pinned_arguments(
            {"crm": {"ref": "{external_subject}"}},
            external_subject="",
            external_user_id=USER_ID,
        )


def test_a_malformed_config_is_refused_rather_than_ignored():
    with pytest.raises(PinnedArgumentError):
        _resolve({"crm": "customer_ref"})
    with pytest.raises(PinnedArgumentError):
        _resolve(["crm"])


def test_absent_configuration_is_simply_empty():
    assert _resolve(None) == {}
    assert _resolve({}) == {}


def test_the_prompt_tells_the_model_the_scope_is_fixed():
    """A model that does not know a value is fixed will ask the user for it."""
    grant = AssistantGrant(
        allowed_integrations=frozenset({"appointments"}),
        credential_ids={"appointments": str(uuid.uuid4())},
        knowledge_base_ids=(),
        system_prompt="",
        pinned_arguments={"appointments": {"customer_ref": SUBJECT}},
    )
    prompt = build_system_prompt(grant=grant, tools=[])

    assert "appointments" in prompt
    assert "customer_ref" in prompt
    assert "cannot be changed" in prompt
    # The subject itself is not worth putting in the prompt, and repeating an
    # identifier invites the model to echo it back to the end-user.
    assert SUBJECT not in prompt


def test_the_prompt_says_to_ask_in_a_message():
    """There is no approval dialog on this surface; the reply is the channel."""
    grant = AssistantGrant(
        allowed_integrations=frozenset(),
        credential_ids={},
        knowledge_base_ids=(),
        system_prompt="",
    )
    prompt = build_system_prompt(grant=grant, tools=[])
    assert "Their next message is the answer" in prompt


# --------------------------------------------------------------- enforcement
#
# The resolver above decides WHAT the scope is. These decide that it is actually
# applied — and that a model cannot argue its way out of it, which is the half
# that matters if the model is ever persuaded by the end-user's text.


class _CapturingTool:
    """Stands in for the resolved integration tool; records what it was called with."""

    def __init__(self):
        self.seen = None

    async def ainvoke(self, params):
        self.seen = params
        return {"ok": True}


class _FakeSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _session_maker():
    return _FakeSession()


async def _run_tool(monkeypatch, *, pinned, model_parameters):
    """Drive execute_integration_tool far enough to observe the final arguments."""
    import app.tools as app_tools
    from app.services.composer.composer_exec_tools import create_execution_tools

    captured = _CapturingTool()

    async def _fake_create_tools(db, organization_id, user_id, definitions, **kwargs):
        return [captured]

    monkeypatch.setattr(app_tools, "create_tools_from_db_list", _fake_create_tools)

    tool = create_execution_tools(
        organization_id=str(uuid.uuid4()),
        user_id=str(uuid.uuid4()),
        db_session_maker=_session_maker,
        profile="project_assistant",
        allowed_integrations=frozenset({"appointments"}),
        credential_ids={"appointments": str(uuid.uuid4())},
        hitl_enabled=False,
        pinned_arguments=pinned,
    )[0]

    # `list_appointments` is read-shaped, so it does not hit the always-gate list
    # and the call reaches execution.
    await tool(
        integration_name="appointments",
        tool_name="list_appointments",
        parameters=model_parameters,
    )
    return captured.seen


async def test_the_pin_is_applied_to_the_real_call(monkeypatch):
    seen = await _run_tool(
        monkeypatch,
        pinned={"appointments": {"customer_ref": SUBJECT}},
        model_parameters={"status": "upcoming"},
    )
    assert seen == {"status": "upcoming", "customer_ref": SUBJECT}


async def test_the_model_cannot_widen_its_own_scope(monkeypatch):
    """The attack: the end-user talks the model into naming someone else."""
    seen = await _run_tool(
        monkeypatch,
        pinned={"appointments": {"customer_ref": SUBJECT}},
        model_parameters={"customer_ref": "auth0|somebody-else"},
    )
    assert seen["customer_ref"] == SUBJECT


async def test_a_pin_for_another_integration_does_not_leak_across(monkeypatch):
    seen = await _run_tool(
        monkeypatch,
        pinned={"crm": {"owner": "someone"}},
        model_parameters={"status": "upcoming"},
    )
    assert seen == {"status": "upcoming"}


def test_build_tools_hands_the_pins_to_the_executor():
    """Pins the wiring: a scope computed and then dropped is the same as none."""
    import ast
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[3] / "app" / "services" / "projects" / "assistant.py"
    ).read_text()
    tree = ast.parse(source)

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "create_execution_tools"
        ):
            assert "pinned_arguments" in {kw.arg for kw in node.keywords}, (
                "build_tools resolves pinned arguments and does not pass them on; the "
                "endpoint would silently run unscoped"
            )
            return
    pytest.fail("build_tools no longer calls create_execution_tools")


# ------------------------------------------------- depth, and inert pins
#
# Two holes found by the modulex-ui team reviewing the brief, both of the same
# shape as the one the resolver was written to close — a pin that looks
# configured and enforces nothing.


def test_a_placeholder_nested_inside_a_value_is_resolved():
    """It used to escape as literal text.

    Only top-level strings were substituted, so `{"filter": {"user":
    "{external_subject}"}}` reached the third-party API as the characters
    `{external_subject}` — the exact unscoped-query failure the top-level check
    exists to prevent, one level down where it could not see.
    """
    resolved = _resolve({"crm": {"filter": {"user": "{external_subject}"}}})
    assert resolved == {"crm": {"filter": {"user": SUBJECT}}}


def test_a_placeholder_inside_a_list_is_resolved():
    resolved = _resolve({"crm": {"owners": ["{external_subject}", "static"]}})
    assert resolved == {"crm": {"owners": [SUBJECT, "static"]}}


def test_an_unresolved_placeholder_is_refused_at_any_depth():
    with pytest.raises(PinnedArgumentError, match="unresolved placeholder"):
        _resolve({"crm": {"filter": {"tenant": "{tenant_id}"}}})
    with pytest.raises(PinnedArgumentError, match="unresolved placeholder"):
        _resolve({"crm": {"owners": ["{tenant_id}"]}})


def test_values_are_trimmed():
    """A leading space in a resolved filter is invisible and breaks matching."""
    assert _resolve({"crm": {"ref": "  {external_subject}  "}}) == {"crm": {"ref": SUBJECT}}


def test_an_empty_argument_name_is_refused():
    with pytest.raises(PinnedArgumentError, match="empty argument name"):
        _resolve({"crm": {"   ": "value"}})


class _SchemaTool(_CapturingTool):
    def __init__(self, accepted):
        super().__init__()
        self.args = {name: {} for name in accepted}


async def _run_with_schema(monkeypatch, *, accepted, pinned, parameters=None):
    import app.tools as app_tools
    from app.services.composer.composer_exec_tools import create_execution_tools

    tool_stub = _SchemaTool(accepted)

    async def _fake_create_tools(db, organization_id, user_id, definitions, **kwargs):
        return [tool_stub]

    monkeypatch.setattr(app_tools, "create_tools_from_db_list", _fake_create_tools)

    tool = create_execution_tools(
        organization_id=str(uuid.uuid4()),
        user_id=str(uuid.uuid4()),
        db_session_maker=_session_maker,
        profile="project_assistant",
        allowed_integrations=frozenset({"appointments"}),
        credential_ids={"appointments": str(uuid.uuid4())},
        hitl_enabled=False,
        pinned_arguments=pinned,
    )[0]
    result = await tool(
        integration_name="appointments",
        tool_name="list_appointments",
        parameters=parameters or {},
    )
    return result, tool_stub


async def test_a_pin_the_action_does_not_accept_is_refused(monkeypatch):
    """The reported hole: `customer_id` pinned where the action takes `customer_ref`.

    The pin is inert, the query runs across every row, and nothing anywhere says
    so. Refusing is the only reading that keeps "pinned" meaning scoped.
    """
    result, tool_stub = await _run_with_schema(
        monkeypatch,
        accepted={"customer_ref", "status"},
        pinned={"appointments": {"customer_id": SUBJECT}},
    )
    assert result["status"] == "error"
    assert "customer_id" in result["error"]
    assert tool_stub.seen is None, "the unscoped call ran anyway"


async def test_a_pin_the_action_accepts_goes_through(monkeypatch):
    result, tool_stub = await _run_with_schema(
        monkeypatch,
        accepted={"customer_ref", "status"},
        pinned={"appointments": {"customer_ref": SUBJECT}},
    )
    assert result["status"] != "error"
    assert tool_stub.seen == {"customer_ref": SUBJECT}


async def test_an_unreadable_schema_does_not_refuse(monkeypatch):
    """"We could not look" must not be read as "the action accepts nothing".

    That gap is ours, not the admin's — refusing would break every pinned call
    for a tool whose schema we simply failed to read, with nothing they could do
    about it. Logged for operators instead.
    """
    result, tool_stub = await _run_with_schema(
        monkeypatch,
        accepted=set(),  # _SchemaTool then exposes an empty args dict -> unreadable
        pinned={"appointments": {"customer_ref": SUBJECT}},
    )
    assert result["status"] != "error"
    assert tool_stub.seen == {"customer_ref": SUBJECT}
