"""Per-project and per-end-user storage ceilings.

Both are the organization admin's to set, at creation and afterwards, because
only they know what their end-users are for. The defaults differ on purpose:

* per-user has a real default (25 MiB) because it guards the risk this feature
  introduces — without it one external end-user, someone the organization has no
  relationship with beyond a JWT, can consume the whole plan;
* per-project defaults to no additional ceiling, because the organization's own
  quota already bounds it and inventing a second smaller number would confront
  an admin with a limit they never set.

Validated at save time for the usual reason: `settings` is free-form JSONB, so a
limit stored under a misspelled key reads as configured and enforces nothing.
"""

from __future__ import annotations

import pytest

from app.services.projects.storage import (
    DEFAULT_PER_USER_LIMIT_BYTES,
    ProjectStorageSettingsError,
    storage_limits,
    validate_storage_settings,
)

pytestmark = pytest.mark.unit


def _merge_settings(existing, patch):
    """Calls the REAL merge, then the real validator.

    It used to reimplement the loop, which meant a deep-merge mutation in the
    service left every one of these tests passing — they were testing a copy.
    """
    from app.services.projects.service import _validate_project_settings, merge_json_patch

    merged = merge_json_patch(existing, patch)
    _validate_project_settings(merged)
    return merged



def test_the_defaults_apply_when_nothing_is_configured():
    assert storage_limits(None) == (None, DEFAULT_PER_USER_LIMIT_BYTES)
    assert storage_limits({}) == (None, DEFAULT_PER_USER_LIMIT_BYTES)
    assert storage_limits({"allowed_origins": []}) == (None, DEFAULT_PER_USER_LIMIT_BYTES)


def test_both_ceilings_can_be_set():
    limits = storage_limits(
        {"storage": {"project_limit_bytes": 1000, "per_user_limit_bytes": 100}}
    )
    assert limits == (1000, 100)


def test_an_absent_per_user_limit_falls_back_to_the_default_not_to_unlimited():
    """The ceiling exists precisely because the caller was never vetted."""
    project_limit, per_user = storage_limits({"storage": {"project_limit_bytes": 1000}})
    assert project_limit == 1000
    assert per_user == DEFAULT_PER_USER_LIMIT_BYTES


def test_an_explicit_null_project_limit_means_the_org_quota_only():
    assert storage_limits({"storage": {"project_limit_bytes": None}})[0] is None


def test_a_misspelled_key_is_refused_rather_than_ignored():
    """Otherwise the limit reads as configured and enforces nothing."""
    with pytest.raises(ProjectStorageSettingsError, match="unknown keys"):
        validate_storage_settings({"storage": {"per_user_limit": 100}})


def test_a_boolean_is_not_a_byte_count():
    """`True` is an int in Python and would become a one-byte quota."""
    with pytest.raises(ProjectStorageSettingsError, match="whole number"):
        validate_storage_settings({"storage": {"per_user_limit_bytes": True}})


def test_a_non_positive_limit_is_refused():
    for bad in (0, -1):
        with pytest.raises(ProjectStorageSettingsError, match="greater than zero"):
            validate_storage_settings({"storage": {"per_user_limit_bytes": bad}})


def test_a_per_user_limit_above_the_project_limit_is_refused():
    """It could never be reached, so it is certainly a mistake."""
    with pytest.raises(ProjectStorageSettingsError, match="never be reached"):
        validate_storage_settings(
            {"storage": {"project_limit_bytes": 100, "per_user_limit_bytes": 1000}}
        )


def test_a_malformed_storage_block_is_refused():
    with pytest.raises(ProjectStorageSettingsError, match="must be an object"):
        validate_storage_settings({"storage": "25MB"})


def test_settings_without_storage_are_left_alone():
    validate_storage_settings({"allowed_origins": ["http://localhost:5173"]})


# ------------------------------------------------------------ settings merge




def test_adding_a_storage_limit_does_not_wipe_the_allowed_origins():
    """Replacing wholesale would have. A project with no allowed origins answers
    nothing at all from a browser, and shows the admin no error while doing it."""
    merged = _merge_settings(
        {"allowed_origins": ["http://localhost:5173"]},
        {"storage": {"per_user_limit_bytes": 1000}},
    )
    assert merged["allowed_origins"] == ["http://localhost:5173"]
    assert merged["storage"] == {"per_user_limit_bytes": 1000}


def test_a_settings_key_is_removed_by_sending_null():
    merged = _merge_settings(
        {"allowed_origins": ["x"], "storage": {"per_user_limit_bytes": 1000}},
        {"storage": None},
    )
    assert merged == {"allowed_origins": ["x"]}


def test_the_merged_settings_are_what_get_validated():
    from app.services.projects.service import ProjectServiceError

    with pytest.raises(ProjectServiceError):
        _merge_settings({"allowed_origins": ["x"]}, {"storage": {"nope": 1}})


def test_the_update_path_really_merges_settings():
    import ast
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[3] / "app" / "services" / "projects" / "service.py"
    ).read_text()
    tree = ast.parse(source)
    update = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "update_project"
    )
    body = ast.get_source_segment(source, update) or ""
    assert "merged_settings" in body and "project.settings = merged_settings" in body, (
        "update_project no longer merges settings; adding one setting would silently "
        "delete the others, and losing allowed_origins breaks the project invisibly"
    )
