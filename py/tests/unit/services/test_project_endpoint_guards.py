"""Two save-time guards on Project endpoints.

Both exist because the alternative is a failure that surfaces only when a real
external end-user calls the endpoint — a person who cannot report it usefully,
on behalf of an admin who will not understand it.

**Duplicate integration credentials.** The runtime maps integration ->
credential and can carry exactly one. A second grant for the same integration
meant one was silently dropped, and which one won depended on database row
order. That is dangerous in precisely the case an organization is most likely to
hit: keeping a customer-facing key and an internal key for the same integration,
then being unable to tell which one their end-users are spending.

**Pinned arguments.** `assistant_config` is free-form JSONB, so a typo like
`{external_id}` saved cleanly and then failed at request time.

The timeout ceiling is pinned here too, because it is a number that appears in
four places and a platform limit sits just above it.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.unit


def _merge(existing, patch):
    """Calls the REAL merge, then the real validator.

    It used to reimplement the loop, which meant a deep-merge mutation in the
    service left every one of these tests passing — they were testing a copy.
    """
    from app.services.projects.service import _validate_assistant_config, merge_json_patch

    merged = merge_json_patch(existing, patch)
    _validate_assistant_config(merged)
    return merged



# ------------------------------------------------------------ pinned arguments


def test_a_bad_pin_is_rejected_at_save_time():
    from app.services.projects.service import ProjectServiceError, _validate_assistant_config

    with pytest.raises(ProjectServiceError) as raised:
        _validate_assistant_config(
            {"pinned_arguments": {"crm": {"tenant": "{external_id}"}}}
        )
    assert raised.value.code == "invalid_pinned_arguments"


def test_a_good_config_saves():
    from app.services.projects.service import _validate_assistant_config

    _validate_assistant_config(
        {
            "system_prompt": "You are Acme's assistant.",
            "pinned_arguments": {"crm": {"owner": "{external_subject}"}},
        }
    )


def test_an_absent_config_is_fine():
    from app.services.projects.service import _validate_assistant_config

    _validate_assistant_config(None)
    _validate_assistant_config({})


def test_save_time_and_runtime_share_one_implementation():
    """Two validators would drift, and the drift is invisible until it bites.

    The save-time check calls the runtime resolver with stand-in identity values
    rather than reimplementing its rules.
    """
    import inspect

    from app.services.projects.assistant import validate_pinned_arguments_config

    source = inspect.getsource(validate_pinned_arguments_config)
    assert "resolve_pinned_arguments(" in source, (
        "the save-time validator no longer delegates to the runtime resolver; the two "
        "will disagree about what is valid"
    )


# ------------------------------------------------------------ timeout ceiling


def test_the_ceiling_stays_under_the_platform_limit():
    """Azure Container Apps documents a hard, non-configurable 240s ingress timeout.

    Above it the platform severs the connection and the caller gets a 504 that
    our own logs cannot account for, because our code never timed out.
    """
    from app.services.projects.execution import MAX_DEADLINE_SECONDS

    assert MAX_DEADLINE_SECONDS < 240, (
        f"MAX_DEADLINE_SECONDS is {MAX_DEADLINE_SECONDS}; Azure Container Apps cuts the "
        "request at 240 seconds regardless, and the resulting 504 is undiagnosable"
    )


def test_every_layer_agrees_on_the_ceiling():
    """The bound lives in four places; a mismatch is a confusing rejection."""
    import re
    from pathlib import Path

    from app.api.projects import CreateEndpointRequest
    from app.services.projects.execution import MAX_DEADLINE_SECONDS

    api_ceiling = CreateEndpointRequest.model_fields["timeout_seconds"].metadata[-1].le
    assert api_ceiling == MAX_DEADLINE_SECONDS

    model_source = (
        Path(__file__).resolve().parents[3] / "app" / "models" / "project.py"
    ).read_text()
    match = re.search(r"timeout_seconds BETWEEN 1 AND (\d+)", model_source)
    assert match, "the endpoint timeout CHECK is gone from the model"
    assert int(match.group(1)) == MAX_DEADLINE_SECONDS

    migration_source = (
        Path(__file__).resolve().parents[3]
        / "migrations" / "schema" / "widen_project_endpoint_timeout.py"
    ).read_text()
    assert f"AND {MAX_DEADLINE_SECONDS}" in migration_source, (
        "the migration widens the CHECK to a different bound than the model declares, "
        "so a deployed database and a fresh one would disagree"
    )


# ------------------------------------------------- assistant_config merge


class _Endpoint:
    def __init__(self, config):
        self.kind = "assistant"
        self.assistant_config = config




def test_an_omitted_key_survives_the_patch():
    """The live bug: the admin UI rebuilt the object from two fields and every
    edit silently reset max_iterations."""
    merged = _merge(
        {"system_prompt": "old", "max_iterations": 30, "knowledge_base_ids": ["kb"]},
        {"system_prompt": "new"},
    )
    assert merged == {
        "system_prompt": "new",
        "max_iterations": 30,
        "knowledge_base_ids": ["kb"],
    }


def test_a_key_is_removed_by_sending_null():
    """Removal has to be sayable, and it must not be sayable by accident."""
    merged = _merge({"system_prompt": "old", "max_iterations": 30}, {"max_iterations": None})
    assert merged == {"system_prompt": "old"}


def test_the_merged_result_is_what_gets_validated():
    """A patch can be individually fine and still combine into nonsense."""
    from app.services.projects.service import ProjectServiceError

    with pytest.raises(ProjectServiceError):
        _merge({"system_prompt": "old"}, {"pinned_arguments": {"crm": {"a": "{nope}"}}})


def test_the_update_path_really_merges():
    """Source-level, because the alternative needs a database session.

    The defect this replaces produced no error at all — the write succeeded and
    the data was simply gone — so the guard has to be that the merge is still
    there, not that an exception is raised.
    """
    import ast
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[3] / "app" / "services" / "projects" / "service.py"
    ).read_text()
    tree = ast.parse(source)

    update = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "update_endpoint"
    )
    body = ast.get_source_segment(source, update) or ""
    assert "merged" in body and "endpoint.assistant_config = merged" in body, (
        "update_endpoint no longer merges assistant_config; an omitted key would "
        "silently delete stored configuration again"
    )


def test_the_placeholder_catalogue_matches_what_the_resolver_accepts():
    """The UI reads this list. If it drifts, the form offers a token that fails."""
    from app.services.projects.assistant import (
        PINNED_ARGUMENT_PLACEHOLDERS,
        resolve_pinned_arguments,
    )

    for entry in PINNED_ARGUMENT_PLACEHOLDERS:
        assert entry["token"].startswith("{") and entry["token"].endswith("}")
        assert entry["label"] and entry["description"]
        resolved = resolve_pinned_arguments(
            {"crm": {"ref": entry["token"]}},
            external_subject="subject-value",
            external_user_id="user-value",
        )
        assert resolved["crm"]["ref"] in ("subject-value", "user-value"), (
            f"the catalogue offers {entry['token']}, which the resolver does not substitute"
        )


def test_the_merge_is_shallow_and_that_is_the_contract():
    """Un-ticking a credential drops its pins BECAUSE the merge is top-level.

    The admin UI sends `pinned_arguments` without the un-ticked integration and
    expects it gone. A deep merge would preserve the omitted key, and un-ticking
    would silently stop working — no error, just a scope outliving the grant it
    came from. Raised by the modulex-ui team, who depend on this and had no way
    to know it was guaranteed.
    """
    merged = _merge(
        {"pinned_arguments": {"crm": {"a": "1"}, "billing": {"b": "2"}}},
        {"pinned_arguments": {"crm": {"a": "1"}}},
    )
    assert merged["pinned_arguments"] == {"crm": {"a": "1"}}, (
        "the merge went deep; an un-ticked integration's pins survived the save"
    )


def test_a_nested_pin_error_names_the_full_path():
    """The frontend renders structured pins read-only, so this message is the
    only report available when one holds a bad token. It is surfaced verbatim."""
    from app.services.projects.service import ProjectServiceError, _validate_assistant_config

    with pytest.raises(ProjectServiceError) as raised:
        _validate_assistant_config(
            {"pinned_arguments": {"crm": {"filter": {"user": "{nope}"}}}}
        )
    message = str(raised.value)
    assert "crm" in message and "filter" in message and "user" in message, (
        f"the message does not name the offending path, so an admin cannot find it: {message}"
    )
