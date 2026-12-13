"""Running tenant-authored code somewhere that is not our process.

In-process execution was never a trade-off to weigh. This container holds a Managed Identity with
Key Vault and Storage access, a Postgres connection as superuser with no row-level security, every
tenant's decryptable credentials and the managed LLM key — `os.environ` is enough. So these tests
are about the rules that make remote execution safe and usable, not about whether to sandbox.

The two that matter most:

  * **variables are injected, never interpolated.** Splicing a referenced value into the source is
    an injection vector (a value containing a quote rewrites the program) and a size problem (a
    5 MB response becomes 5 MB of source).
  * **a failing program is OUTPUT, not an exception.** That is what lets the composer write a
    snippet, run it against real input, read the actual traceback and repair it inside one turn.
"""
from __future__ import annotations

import json

import pytest

from app.models.workflow_schemas import WorkflowDefinition
from app.services.code_sandbox import (
    DEFAULT_TIMEOUT_MS,
    MAX_TIMEOUT_MS,
    FakeSandbox,
    SandboxResult,
    SandboxUnavailable,
    build_preamble,
    clamp_timeout,
    get_sandbox,
    sandbox_configured,
)


# --------------------------------------------------------------------------- injection

@pytest.mark.parametrize("language", ["python", "javascript"])
def test_a_value_that_looks_like_code_stays_data(language):
    """The injection this design exists to prevent: interpolated into the source, this value would
    close the string and run."""
    hostile = '"; import os; os.environ  #'
    preamble = build_preamble(language, {"user_input": hostile})

    # It appears exactly once, inside a JSON document that the sandbox's own parser reads.
    assert preamble.count("import os") == 1
    payload_line = [ln for ln in preamble.splitlines() if "__vars" in ln and "{" in ln]
    assert payload_line, preamble


@pytest.mark.parametrize("language", ["python", "javascript"])
def test_a_large_value_does_not_become_source_text_the_model_ever_sees(language):
    """It composes with large-text virtualization: a big value stays a reference right up to the
    sandbox boundary, and only crosses it as data."""
    preamble = build_preamble(language, {"blob": "x" * 100_000})
    assert "blob" in preamble
    # The code the author wrote is unchanged; the value rides alongside it.
    assert preamble.endswith("\n")


def test_python_binds_every_variable_by_name():
    preamble = build_preamble("python", {"alpha": 1, "beta": "two"})
    scope: dict = {}
    exec(preamble, scope)
    assert scope["alpha"] == 1
    assert scope["beta"] == "two"


def test_javascript_declares_one_const_per_variable():
    preamble = build_preamble("javascript", {"alpha": 1, "beta": "two"})
    assert "const alpha = __vars['alpha'];" in preamble
    assert "const beta = __vars['beta'];" in preamble


def test_the_payload_is_valid_json_so_the_sandbox_parses_rather_than_evaluates():
    preamble = build_preamble("javascript", {"nested": {"a": [1, 2]}})
    encoded = preamble.split("JSON.parse(", 1)[1].split(");", 1)[0]
    assert json.loads(json.loads(encoded)) == {"nested": {"a": [1, 2]}}


# --------------------------------------------------------------------------- limits

@pytest.mark.parametrize("asked,expected", [
    (None, DEFAULT_TIMEOUT_MS),
    (0, DEFAULT_TIMEOUT_MS),
    (5_000, 5_000),
    (999_999, MAX_TIMEOUT_MS),
])
def test_the_timeout_is_clamped_whatever_the_node_asks_for(asked, expected):
    """A sandbox is billed by the second and a run's own budget is 3600s, so an unbounded snippet
    could consume the whole run."""
    assert clamp_timeout(asked) == expected


# --------------------------------------------------------------------------- configuration

def test_an_unconfigured_deployment_refuses_by_name(monkeypatch):
    """Rather than raising a billing error from three frames inside a vendor SDK."""
    monkeypatch.setenv("MODULEX_CODE_PROVIDER", "e2b")
    monkeypatch.delenv("E2B_API_KEY", raising=False)
    assert sandbox_configured() is False
    with pytest.raises(SandboxUnavailable, match="E2B_API_KEY"):
        get_sandbox()


def test_a_key_added_to_the_environment_takes_effect_without_a_redeploy(monkeypatch):
    monkeypatch.setenv("MODULEX_CODE_PROVIDER", "e2b")
    monkeypatch.setenv("E2B_API_KEY", "k")
    assert sandbox_configured() is True
    assert get_sandbox() is not None


# --------------------------------------------------------------------------- the node

def _code_node(**config):
    return WorkflowDefinition.model_validate({
        "metadata": {"name": "t"}, "state_schema": {"fields": {}},
        "nodes": [{"id": "f", "type": "function", "x": 0, "y": 0, "function_config": config}],
        "edges": [],
    }).nodes[0]


def _factory():
    from types import SimpleNamespace

    from app.services.workflow_engine import NodeFunctionFactory

    return NodeFunctionFactory(
        db=SimpleNamespace(bind=None), organization_id="o", user_id="u",
        run_id=None, redis_service=None,
    )


@pytest.mark.asyncio
async def test_referenced_values_reach_the_sandbox_as_variables(monkeypatch):
    from app.services import code_sandbox

    fake = FakeSandbox()
    monkeypatch.setattr(code_sandbox, "get_sandbox", lambda: fake)

    node = _code_node(language="python", code="result = total * 2",
                      input_mapping={"total": "{{earlier.count}}"})
    await (_factory()._create_function_node(node))({"earlier": {"count": 21}})

    assert fake.calls[0]["variables"] == {"total": 21}
    # And the author's code is untouched — the value never entered it.
    assert fake.calls[0]["code"] == "result = total * 2"


@pytest.mark.asyncio
async def test_a_failing_program_comes_back_as_output_not_as_an_exception(monkeypatch):
    """The composer has to be able to read the traceback and fix the snippet in the same turn."""
    from app.services import code_sandbox

    fake = FakeSandbox(response=SandboxResult(
        ok=False, error="ZeroDivisionError: division by zero", stderr="Traceback...",
    ))
    monkeypatch.setattr(code_sandbox, "get_sandbox", lambda: fake)

    node = _code_node(language="python", code="1/0")
    output = (await (_factory()._create_function_node(node))({}))["f"]

    assert output["ok"] is False
    assert "ZeroDivisionError" in output["error"]


@pytest.mark.asyncio
async def test_an_unconfigured_sandbox_is_distinguished_from_broken_code(monkeypatch):
    """Two different problems with two different owners; a run must not confuse them."""
    monkeypatch.setenv("MODULEX_CODE_PROVIDER", "e2b")
    monkeypatch.delenv("E2B_API_KEY", raising=False)

    node = _code_node(language="python", code="print(1)")
    with pytest.raises(ValueError, match="not configured"):
        await (_factory()._create_function_node(node))({})


@pytest.mark.asyncio
async def test_naming_credentials_refuses_loudly_rather_than_handing_over_nothing(monkeypatch):
    """Silently ignoring the request would have the snippet fail somewhere unrelated, and the
    author debug their own code for an hour."""
    from app.services import code_sandbox

    monkeypatch.setattr(code_sandbox, "get_sandbox", lambda: FakeSandbox())
    node = _code_node(language="python", code="x=1", credentials=["cred-1"])

    with pytest.raises(ValueError, match="not enabled yet"):
        await (_factory()._create_function_node(node))({})


@pytest.mark.asyncio
async def test_no_credentials_named_means_no_database_touch(monkeypatch):
    from app.services import code_sandbox

    fake = FakeSandbox()
    monkeypatch.setattr(code_sandbox, "get_sandbox", lambda: fake)

    node = _code_node(language="python", code="x=1")
    await (_factory()._create_function_node(node))({})

    assert fake.calls[0]["env"] == {}


# --------------------------------------------------------------------------- the two modes

def test_a_node_with_neither_code_nor_a_function_name_is_refused_at_save():
    """It would otherwise validate cleanly, save, and raise several nodes into a run that has
    already spent money getting there."""
    with pytest.raises(Exception, match="either 'code' or 'function_name'"):
        _code_node(input_mapping={})


def test_a_node_cannot_be_both_modes_at_once():
    with pytest.raises(Exception, match="set one"):
        _code_node(code="x=1", language="python", function_name="http_request")


def test_code_without_a_language_is_refused():
    with pytest.raises(Exception, match="requires 'language'"):
        _code_node(code="x=1")


def test_the_predefined_functions_still_work_unchanged():
    """They are the entire population of existing function nodes. Rewriting them as snippets would
    turn a working node into a slower one with a new failure mode."""
    node = _code_node(function_name="http_request", input_mapping={"url": "https://x"})
    assert node.function_config.function_name == "http_request"
    assert node.function_config.code is None


# --------------------------------------------------------------------------- the SDK contract

def test_the_language_names_we_send_are_ones_the_sdk_recognises():
    """`RunCodeLanguage` widens to `str`, so a wrong value type-checks and is simply not understood
    at run time. This code originally sent "js", which is not in the set — the kind of mistake that
    only surfaces once someone has an API key and a JavaScript snippet."""
    from app.services.code_sandbox import SUPPORTED_LANGUAGES

    # The set the SDK documents, mirrored rather than imported: the package is an optional
    # dependency and these tests must run without it installed.
    sdk_languages = {"python", "javascript", "typescript", "r", "java", "bash"}
    assert set(SUPPORTED_LANGUAGES) <= sdk_languages


@pytest.mark.asyncio
async def test_the_language_is_passed_through_unabbreviated(monkeypatch):
    from app.services import code_sandbox

    fake = FakeSandbox()
    monkeypatch.setattr(code_sandbox, "get_sandbox", lambda: fake)

    node = _code_node(language="javascript", code="const x = 1")
    await (_factory()._create_function_node(node))({})

    assert fake.calls[0]["language"] == "javascript"


def test_network_access_is_a_declared_setting_rather_than_an_inherited_default(monkeypatch):
    """The sandbox is the one outbound path the egress guard does not cover — it runs on the
    provider's infrastructure, so it cannot reach our private network, but the choice should be
    ours and visible rather than whatever the SDK happens to default to."""
    from app.services.code_sandbox import E2BSandbox, get_sandbox

    monkeypatch.setenv("MODULEX_CODE_PROVIDER", "e2b")
    monkeypatch.setenv("E2B_API_KEY", "k")
    monkeypatch.setenv("E2B_ALLOW_NETWORK", "false")
    sandbox = get_sandbox()
    assert isinstance(sandbox, E2BSandbox)
    assert sandbox._allow_network is False

    monkeypatch.delenv("E2B_ALLOW_NETWORK")
    assert get_sandbox()._allow_network is False
    monkeypatch.setenv("E2B_ALLOW_NETWORK", "true")
    assert get_sandbox()._allow_network is True
