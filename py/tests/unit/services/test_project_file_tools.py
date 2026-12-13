"""File tools scoped to ONE external end-user of ONE project.

The organization owns the storage; the caller does not. They are one of the
customer's own end-users, known only by a verified JWT, and their documents must
be unreachable by the project's other end-users and absent from the
organization's ordinary file browser.

The scope is never an argument. There is no folder parameter and no folder
concept, so there is nothing for a caller to name and nothing to escape through;
a file id is the only thing the model supplies, and it is checked against the
scope in the WHERE clause before anything is read or written.
"""

from __future__ import annotations

import uuid

import pytest

from app.services.projects.assistant import AssistantGrant, build_tools
from app.services.projects.files import create_file_tools

pytestmark = pytest.mark.unit

PROJECT = uuid.uuid4()
CALLER = uuid.uuid4()


def _grant(**overrides) -> AssistantGrant:
    base = dict(
        allowed_integrations=frozenset(),
        credential_ids={},
        knowledge_base_ids=(),
        system_prompt="",
    )
    base.update(overrides)
    return AssistantGrant(**base)


def _tools(*, project_limit=None, per_user_limit=1000):
    return {
        tool.__name__: tool
        for tool in create_file_tools(
            organization_id=str(uuid.uuid4()),
            project_id=PROJECT,
            external_user_id=CALLER,
            project_limit=project_limit,
            per_user_limit=per_user_limit,
            db_session_maker=None,
        )
    }


def test_files_are_off_unless_the_admin_turns_them_on():
    names = [t.__name__ for t in build_tools(
        organization_id=str(uuid.uuid4()),
        endpoint_id=str(uuid.uuid4()),
        db_session_maker=None,
        grant=_grant(),
        project_id=PROJECT,
        external_user_id=CALLER,
    )]
    assert names == []


def test_turning_them_on_builds_exactly_four():
    names = sorted(t.__name__ for t in build_tools(
        organization_id=str(uuid.uuid4()),
        endpoint_id=str(uuid.uuid4()),
        db_session_maker=None,
        grant=_grant(files_enabled=True),
        project_id=PROJECT,
        external_user_id=CALLER,
        per_user_storage_limit=1000,
    ))
    assert names == ["append_my_file", "list_my_files", "read_my_file", "write_my_file"]


def test_no_org_wide_file_tool_is_ever_built():
    """The whole reason this module exists rather than reusing composer's."""
    names = [t.__name__ for t in build_tools(
        organization_id=str(uuid.uuid4()),
        endpoint_id=str(uuid.uuid4()),
        db_session_maker=None,
        grant=_grant(files_enabled=True),
        project_id=PROJECT,
        external_user_id=CALLER,
        per_user_storage_limit=1000,
    )]
    assert not any("org" in name for name in names), names


def test_files_stay_off_without_a_scope():
    """A grant with nowhere to put the files must not produce unscoped tools."""
    names = [t.__name__ for t in build_tools(
        organization_id=str(uuid.uuid4()),
        endpoint_id=str(uuid.uuid4()),
        db_session_maker=None,
        grant=_grant(files_enabled=True),
        project_id=None,
        external_user_id=None,
    )]
    assert names == []


def test_no_tool_takes_a_folder_or_a_scope_argument():
    """Anything a caller can name is something a caller can aim elsewhere."""
    import inspect

    for name, tool in _tools().items():
        params = set(inspect.signature(tool).parameters)
        forbidden = params & {
            "folder", "folder_id", "folder_path", "organization_id",
            "project_id", "external_user_id", "user_id",
        }
        assert not forbidden, f"{name} accepts {sorted(forbidden)} from the model"


def test_the_grant_reads_the_flag_from_the_admin_config():
    from app.services.projects.assistant import AssistantGrant as G

    assert G(
        allowed_integrations=frozenset(), credential_ids={}, knowledge_base_ids=(),
        system_prompt="",
    ).files_enabled is False


async def test_a_file_id_belonging_to_someone_else_is_not_found():
    """Scope lives in the WHERE clause, so a foreign id simply does not match.

    Reported as "no such file" rather than "not yours": confirming that a file
    exists is itself a disclosure, and here the other party is a stranger.
    """
    captured = {}

    class _Result:
        def scalar_one_or_none(self):
            return None

    class _Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def execute(self, statement):
            # The WHERE clause specifically, and the values bound into it.
            # Asserting on str(statement) was the obvious thing and was WRONG:
            # select(OrganizationFile) names every column, so the scope column
            # appears in the SELECT list whether or not it constrains anything.
            # The test passed with the scope removed.
            captured["where"] = str(statement.whereclause)
            captured["params"] = statement.compile().params
            return _Result()

    tools = {
        tool.__name__: tool
        for tool in create_file_tools(
            organization_id=str(uuid.uuid4()),
            project_id=PROJECT,
            external_user_id=CALLER,
            project_limit=None,
            per_user_limit=1000,
            db_session_maker=lambda: _Session(),
        )
    }
    result = await tools["read_my_file"](str(uuid.uuid4()))

    assert result["status"] == "error"
    assert result["error"] == "No such file."
    where = captured["where"]
    assert "project_id" in where and "project_external_user_id" in where, (
        f"the lookup does not CONSTRAIN on the project scope; a foreign file id would "
        f"match. WHERE was: {where}"
    )
    bound = set(captured["params"].values())
    assert PROJECT in bound and CALLER in bound, (
        "the scope columns are compared against something other than this caller"
    )


async def test_a_malformed_file_id_does_not_reach_the_database():
    called = False

    class _Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def execute(self, statement):
            nonlocal called
            called = True
            raise AssertionError("should not query")

    tools = {
        tool.__name__: tool
        for tool in create_file_tools(
            organization_id=str(uuid.uuid4()),
            project_id=PROJECT,
            external_user_id=CALLER,
            project_limit=None,
            per_user_limit=1000,
            db_session_maker=lambda: _Session(),
        )
    }
    result = await tools["read_my_file"]("../../etc/passwd")
    assert result["status"] == "error"
    assert not called


# ------------------------------------------- isolation from the org's own files


def test_the_org_listing_excludes_project_files():
    """An end-user's documents are the organization's property but not its filing
    cabinet. They carry no folder, so without this they surface in the root
    listing beside the admin's own files."""
    import inspect

    from app.services.storage.file_service import FileService

    source = inspect.getsource(FileService.list_files)
    assert "project_id.is_(None)" in source, (
        "list_files no longer excludes project-scoped rows; an external end-user's "
        "documents would appear in the organization's own file browser"
    )


def test_the_org_search_excludes_project_files():
    """Backs the in-app assistant's find_org_files."""
    import inspect

    from app.services.storage.file_service import FileService

    source = inspect.getsource(FileService.search_files_by_name)
    assert "project_id.is_(None)" in source, (
        "search_files_by_name no longer excludes project-scoped rows; an admin "
        "searching their own files would be answered with a customer's end-user's"
    )


def test_name_dedupe_is_scoped_to_the_end_user():
    """Two end-users both saving notes.md must not collide.

    The uniqueness index keys on (org, folder, external_user, name); project files
    carry no folder, so before the external-user term every end-user shared one
    bucket with each other and with the organization's root files. The dedupe
    search has to mirror the index or it will suffix a name that is in fact free.
    """
    import inspect

    from app.services.storage.file_service import FileService

    signature = inspect.signature(FileService._next_free_name)
    assert "project_external_user_id" in signature.parameters

    source = inspect.getsource(FileService._next_free_name)
    assert "project_external_user_id.is_not_distinct_from(" in source, (
        "the dedupe search does not mirror the uniqueness index's end-user term"
    )


def test_the_migration_widens_rather_than_replaces_the_key():
    """Organization files keep today's behaviour: both terms COALESCE to ''."""
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[3]
        / "migrations" / "schema" / "scope_file_names_per_external_user.py"
    ).read_text()

    assert "COALESCE(project_external_user_id::text, '')" in source
    assert "COALESCE(folder_id::text, '')" in source, (
        "the folder term was dropped from the key; organization files would start "
        "colliding across folders"
    )
    assert source.index("CREATE UNIQUE INDEX") < source.index("DROP INDEX"), (
        "the old index is dropped before the new one is built; a failed build would "
        "leave the table with no name uniqueness at all"
    )


# ------------------------------------------------- the admin's read-only view


def test_the_admin_listing_is_scoped_to_the_project_not_a_folder():
    """Same reason the writes are: folders are ON DELETE SET NULL, so a deleted
    parent would widen this query without anyone touching it."""
    import inspect

    from app.services.projects.service import ProjectService

    source = inspect.getsource(ProjectService.list_project_files)
    assert "OrganizationFile.project_id == project_id" in source
    # The COLUMN, not the word — the docstring explains why folders are avoided,
    # and an assertion that trips on its own rationale is worse than none.
    assert "folder_id" not in source, "the admin listing reintroduced a folder predicate"


def test_the_admin_listing_verifies_the_project_belongs_to_the_org():
    """Without it, a project_id from another tenant would list that tenant's files."""
    import inspect

    from app.services.projects.service import ProjectService

    source = inspect.getsource(ProjectService.list_project_files)
    assert "await self.get_project(" in source, (
        "list_project_files does not check the project belongs to the caller's "
        "organization; a foreign project_id would be listed"
    )


def test_the_admin_view_is_read_only():
    """No update or delete route was added alongside it, on purpose."""
    from app.api.projects import router

    file_routes = [
        (r.path, sorted(r.methods))
        for r in router.routes
        if r.path.endswith("/files")
    ]
    assert file_routes == [("/projects/{project_id}/files", ["GET"])], file_routes
