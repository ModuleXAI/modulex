"""The Files workflow node: the four operations, their output shapes, and their failure policy.

The dict this node returns is a PUBLIC CONTRACT. LangGraph stores it verbatim under the node's id,
and every ``{{nodeId.path}}`` elsewhere in the workflow reads through those exact keys — and reads
through them SILENTLY, because an unresolvable reference is left as literal text rather than
raising. So a renamed key does not fail loudly in a saved workflow; it just stops working. These
tests are what make that contract expensive to break by accident.

Also pinned here, because both are easy to regress and neither fails visibly:
  * the node RAISES (halting the run) instead of degrading to an ``error`` field, and the raised
    error carries the machine-readable ``.code`` the frontend switches on
  * a MUTATING operation gets exactly one attempt, because append is read-modify-write and the
    engine's retry test matches on message text rather than exception type
"""
from __future__ import annotations

import uuid

import pytest

from app.models.workflow_schemas import NodeDefinition, RetryConfig
from app.services.storage.file_service import (
    FileNotTextError,
    FileQuotaExceededError,
    FileValidationError,
    OrgFileNotFoundError,
)
from app.services.workflow_engine import NodeFunctionFactory
import app.services.workflow_engine as engine_module

_ORG = str(uuid.uuid4())
_USER = str(uuid.uuid4())
_FILE = uuid.uuid4()
_KEY = f"{_ORG}/{_FILE}/notes.md"


class _FakeSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _session_maker():
    return _FakeSession()


class _FakeFileService:
    """Records what the node asked for, so the tests can assert on the CALL as well as the result."""

    instances: list["_FakeFileService"] = []

    # Class-level: a FRESH service is constructed inside every node execution, so a test cannot
    # configure the instance after the fact.
    list_result: dict = {"items": [], "total": 0}

    def __init__(self, db):
        self.db = db
        self.calls: list[tuple[str, dict]] = []
        self.raises: Exception | None = None
        _FakeFileService.instances.append(self)

    def _maybe_raise(self):
        if self.raises is not None:
            raise self.raises

    async def get_file(self, *, organization_id, file_id):
        self.calls.append(("get_file", {"organization_id": organization_id, "file_id": file_id}))
        self._maybe_raise()
        return _row_dict()

    async def list_files(self, organization_id, scope="active", folder_id=None,
                         limit=100, offset=0, root_only=False):
        # Signature mirrors the real FileService exactly, positional order included — a fake that
        # drifts turns every assertion below into a test of a fiction.
        self.calls.append(("list_files", {
            "organization_id": organization_id, "scope": scope, "folder_id": folder_id,
            "limit": limit, "offset": offset, "root_only": root_only,
        }))
        self._maybe_raise()
        return _FakeFileService.list_result

    async def read_text_content(self, *, organization_id, file_id):
        self.calls.append(
            ("read_text_content", {"organization_id": organization_id, "file_id": file_id})
        )
        self._maybe_raise()
        return "stored text"

    async def create_text_file(self, *, organization_id, user_id, name, content, folder_id=None):
        self.calls.append(("create_text_file", {
            "organization_id": organization_id, "user_id": user_id,
            "name": name, "content": content, "folder_id": folder_id,
        }))
        self._maybe_raise()
        return _row_dict(name=name, size=len(content.encode("utf-8")))

    async def append_text_content(self, *, organization_id, file_id, content):
        self.calls.append(("append_text_content", {
            "organization_id": organization_id, "file_id": file_id, "content": content,
        }))
        self._maybe_raise()
        return _row_dict(size=99)


def _row_dict(name="notes.md", size=11):
    return {
        "id": str(_FILE),
        "organization_id": _ORG,
        "key": _KEY,
        "original_name": name,
        "content_type": "text/markdown",
        "size": size,
        "folder_id": None,
        "context": "files",
        "deleted_at": None,
        "uploaded_at": None,
        "updated_at": None,
    }


@pytest.fixture(autouse=True)
def fake_service(monkeypatch):
    """The node imports FileService inside the function body, so patch it at its source module."""
    import app.services.storage.file_service as fs_module

    _FakeFileService.instances.clear()
    _FakeFileService.list_result = {"items": [_row_dict()], "total": 1}
    monkeypatch.setattr(fs_module, "FileService", _FakeFileService)
    yield _FakeFileService


def _node(operation, *, node_id="filesStep", user_id=_USER, session_maker=_session_maker, **config):
    node_def = NodeDefinition.model_validate({
        "id": node_id,
        "type": "files",
        "x": 0,
        "y": 0,
        "files_config": {"operation": operation, **config},
    })
    factory = NodeFunctionFactory(
        db=None,
        organization_id=_ORG,
        user_id=user_id,
        db_session_maker=session_maker,
    )
    return factory, node_def


async def _run(operation, state=None, **config):
    factory, node_def = _node(operation, **config)
    func = await factory._create_files_node(node_def)
    return await func(state or {})


# ------------------------------------------------------------------ output shapes

async def test_read_returns_a_single_element_files_array():
    """Wrapped in an array even though v1 reads one file: the documented downstream access is
    {{nodeId.files[0].url}}, and a later multi-file read must not change that shape."""
    out = await _run("read", file_id=str(_FILE))

    assert out == {"filesStep": {"files": [{
        "id": str(_FILE),
        "name": "notes.md",
        "url": f"/storage/serve/{_KEY}",
        "size": 11,
        "type": "text/markdown",
    }]}}


async def test_get_content_returns_a_single_element_contents_array():
    out = await _run("get_content", file_id=str(_FILE))

    assert out == {"filesStep": {"contents": ["stored text"]}}


async def test_write_returns_the_created_file_unwrapped():
    """A write touches exactly one file, so an array would force every reference through [0]."""
    out = await _run("write", file_name="report.md", content="hello")

    assert out == {"filesStep": {
        "id": str(_FILE),
        "name": "report.md",
        "size": 5,
        "url": f"/storage/serve/{_KEY}",
    }}


async def test_append_returns_the_same_shape_as_write():
    """The two mutations are interchangeable downstream; differing shapes would be a trap."""
    out = await _run("append", file_id=str(_FILE), content="more")

    assert set(out["filesStep"]) == {"id", "name", "size", "url"}


async def test_the_output_is_json_serializable():
    """It is published to Redis and appended to chat records, so a UUID or datetime would break
    serialization far from here."""
    import json

    out = await _run("read", file_id=str(_FILE))
    json.dumps(out)


# ------------------------------------------------------------------ template resolution

async def test_a_file_written_earlier_in_the_run_can_be_read_later():
    """The whole point of templated inputs: chain a write into a read without a hardcoded id."""
    state = {"writeStep": {"id": str(_FILE)}}

    await _run("get_content", state=state, file_id="{{writeStep.id}}")

    call = _FakeFileService.instances[-1].calls[-1]
    assert call[1]["file_id"] == _FILE, "resolved to a real UUID, not the literal template"


async def test_content_templates_resolve_against_state():
    state = {"summarize": {"content": "the summary"}}

    await _run("write", state=state, file_name="s.md", content="{{summarize.content}}")

    assert _FakeFileService.instances[-1].calls[-1][1]["content"] == "the summary"


async def test_whitespace_only_content_is_kept_verbatim():
    """Appending a bare newline is ordinary. Treating blank as 'unset' would turn it into a no-op
    that still rewrites the whole file."""
    await _run("append", file_id=str(_FILE), content="\n")

    assert _FakeFileService.instances[-1].calls[-1][1]["content"] == "\n"


async def test_an_unresolved_reference_fails_loudly():
    """resolve_template_string leaves an unresolvable reference as literal text, so without an
    explicit check the node would pass '{{missing.id}}' down as if it were an id."""
    with pytest.raises(FileValidationError) as excinfo:
        await _run("get_content", file_id="{{missing.id}}")

    assert "not a valid file id" in str(excinfo.value)


async def test_a_blank_folder_id_means_the_workspace_root():
    """An unset optional field must not become the string 'None' or an invalid UUID."""
    await _run("write", file_name="s.md", content="x", folder_id="")

    assert _FakeFileService.instances[-1].calls[-1][1]["folder_id"] is None


async def test_a_folder_id_is_resolved_and_passed_through_as_a_uuid():
    folder = uuid.uuid4()
    state = {"pickFolder": {"id": str(folder)}}

    await _run("write", state=state, file_name="s.md", content="x",
               folder_id="{{pickFolder.id}}")

    assert _FakeFileService.instances[-1].calls[-1][1]["folder_id"] == folder


async def test_a_templated_file_name_is_resolved_before_the_file_is_created():
    """Naming a file after an upstream result is the ordinary case — writing the literal
    '{{report.title}}.md' to the workspace would be a silent, visible-to-the-user failure."""
    state = {"report": {"title": "Q3"}}

    await _run("write", state=state, file_name="{{report.title}}.md", content="x")

    assert _FakeFileService.instances[-1].calls[-1][1]["name"] == "Q3.md"


async def test_a_folder_that_does_not_resolve_fails_instead_of_writing_to_the_root():
    """Silently relocating the file to the workspace root would be worse than refusing."""
    with pytest.raises(FileValidationError):
        await _run("write", file_name="s.md", content="x", folder_id="{{missing.id}}")


# ------------------------------------------------------------------ tenancy

async def test_every_call_is_pinned_to_the_running_organization():
    for op, cfg in [
        ("read", {"file_id": str(_FILE)}),
        ("get_content", {"file_id": str(_FILE)}),
        ("write", {"file_name": "a.md", "content": "x"}),
        ("append", {"file_id": str(_FILE), "content": "x"}),
    ]:
        await _run(op, **cfg)
        assert _FakeFileService.instances[-1].calls[-1][1]["organization_id"] == _ORG, op


async def test_a_scheduled_run_does_not_attribute_the_file_to_the_organization():
    """A schedule with no creator passes the ORG id in the user_id slot, but
    organization_files.user_id is a foreign key to users — writing it would fail the insert."""
    await _run("write", user_id=_ORG, file_name="a.md", content="x")

    assert _FakeFileService.instances[-1].calls[-1][1]["user_id"] is None


async def test_a_real_user_is_still_recorded_as_the_author():
    await _run("write", file_name="a.md", content="x")

    assert _FakeFileService.instances[-1].calls[-1][1]["user_id"] == _USER


# ------------------------------------------------------------------ failure policy

@pytest.mark.parametrize("error", [
    OrgFileNotFoundError("nope"),
    FileQuotaExceededError("full", limit=1, current=2),
    FileNotTextError("binary"),
])
async def test_failures_propagate_instead_of_degrading_to_an_error_field(error, monkeypatch):
    """The knowledge node self-catches so a miss degrades into empty context. A Files node must
    NOT: a bound file that is gone, or a half-written mutation, has to halt the run."""
    factory, node_def = _node("read", file_id=str(_FILE))
    func = await factory._create_files_node(node_def)

    import app.services.storage.file_service as fs_module

    class _Boom(_FakeFileService):
        def __init__(self, db):
            super().__init__(db)
            self.raises = error

    monkeypatch.setattr(fs_module, "FileService", _Boom)

    with pytest.raises(type(error)):
        await func({})


def test_the_raised_errors_carry_the_code_the_engine_publishes():
    """_wrap_with_retry_and_events reads getattr(e, 'code', None) onto the node_error event."""
    assert getattr(OrgFileNotFoundError("x"), "code") == "file_not_found"
    assert getattr(FileQuotaExceededError("x"), "code") == "storage_quota_exceeded"


async def test_an_isolated_session_is_mandatory_for_a_files_node():
    """Falling back to the run's shared session would let one quota rollback inside this node
    discard unrelated work pending on it — FileService commits and rolls back that session itself."""
    factory, node_def = _node("read", file_id=str(_FILE), session_maker=None)

    with pytest.raises(ValueError, match="isolated DB session maker"):
        await factory._create_files_node(node_def)


# ------------------------------------------------------------------ retry policy

@pytest.mark.parametrize("operation,config,expected", [
    ("write", {"file_name": "a.md", "content": "x"}, 1),
    ("append", {"file_id": str(_FILE), "content": "x"}, 1),
    ("read", {"file_id": str(_FILE)}, 3),
    ("get_content", {"file_id": str(_FILE)}, 3),
])
def test_mutations_get_exactly_one_attempt(operation, config, expected):
    """_should_retry_error matches on MESSAGE TEXT, not exception type — any storage error
    mentioning an https URL trips its 'HTTPError' test. Retrying an append that actually succeeded
    would silently duplicate the appended text; a failed run is the better outcome."""
    factory, node_def = _node(operation, **config)

    assert factory._default_retry_config_for(node_def).max_attempts == expected


@pytest.mark.parametrize("operation,config,expected", [
    ("append", {"file_id": str(_FILE), "content": "x"}, 1),
    ("read", {"file_id": str(_FILE)}, 3),
])
async def test_the_policy_actually_reaches_the_retry_wrapper(operation, config, expected,
                                                             monkeypatch):
    """Asserting on _default_retry_config_for alone would stay green if create_node_function
    stopped calling it — which is the whole mechanism."""
    factory, node_def = _node(operation, **config)
    seen = {}

    original = factory._wrap_with_retry_and_events

    def _spy(*, node_func, node_id, node_name, retry_config=None):
        seen["max_attempts"] = retry_config.max_attempts if retry_config else None
        return original(node_func=node_func, node_id=node_id, node_name=node_name,
                        retry_config=retry_config)

    monkeypatch.setattr(factory, "_wrap_with_retry_and_events", _spy)
    await factory.create_node_function(node_def)

    assert seen["max_attempts"] == expected


async def test_an_explicit_retry_config_still_wins(monkeypatch):
    """The default is a safety net, not a policy the author cannot override."""
    factory, node_def = _node("append", file_id=str(_FILE), content="x")
    node_def.retry_config = RetryConfig(max_attempts=5)
    seen = {}

    original = factory._wrap_with_retry_and_events

    def _spy(*, node_func, node_id, node_name, retry_config=None):
        seen["max_attempts"] = retry_config.max_attempts if retry_config else None
        return original(node_func=node_func, node_id=node_id, node_name=node_name,
                        retry_config=retry_config)

    monkeypatch.setattr(factory, "_wrap_with_retry_and_events", _spy)
    await factory.create_node_function(node_def)

    assert seen["max_attempts"] == 5


def test_other_node_types_keep_the_standard_retry_policy():
    """The override is scoped to mutating Files nodes; nothing else may change behaviour."""
    factory, _ = _node("read", file_id=str(_FILE))
    other = NodeDefinition.model_validate({
        "id": "n", "type": "transformer", "x": 0, "y": 0,
        "transformer_config": {"source": "x", "operations": []},
    })

    assert factory._default_retry_config_for(other).max_attempts == 3


# ------------------------------------------------------------------ engine wiring

async def test_the_engine_dispatches_the_files_type():
    """Without a branch in create_node_function the node saves fine and then dies at graph build."""
    factory, node_def = _node("read", file_id=str(_FILE))

    wrapped = await factory.create_node_function(node_def)
    out = await wrapped({})

    assert "filesStep" in out


def test_the_palette_advertises_the_shapes_this_module_produces():
    """The served output_schema is what the canvas builds its reference hints from. If it drifts
    from the real output, every hint the builder shows is wrong."""
    from app.api.workflows import NODE_DEFAULT_SCHEMAS
    from app.models.workflow_schemas import FilesOperation

    files = NODE_DEFAULT_SCHEMAS["files"]
    served = files["output_schema"]["by_operation"]
    every_operation = {o.value for o in FilesOperation}

    # Derived from the enum rather than hardcoded, so adding an operation and forgetting to serve
    # it fails here instead of shipping an operation the canvas cannot describe.
    assert set(served) == every_operation
    assert {o["value"] for o in files["operations"]} == every_operation

    item_shape = {"id", "name", "url", "size", "type"}
    assert set(served["read"]["properties"]["files"]["items"]["properties"]) == item_shape
    # list reuses read's item shape EXACTLY — that is what lets one reference path serve both.
    assert set(served["list"]["properties"]["files"]["items"]["properties"]) == item_shape
    assert "total" in served["list"]["properties"]
    assert set(served["write"]["properties"]) == {"id", "name", "size", "url"}
    assert set(served["append"]["properties"]) == {"id", "name", "size", "url"}
    assert "contents" in served["get_content"]["properties"]


def test_every_field_any_operation_uses_has_a_served_spec():
    """`operations[]` carries field NAMES only, so a panel that maps name -> widget needs a spec
    for each one. Without this a new field renders as nothing at all — silently."""
    from app.api.workflows import NODE_DEFAULT_SCHEMAS

    files = NODE_DEFAULT_SCHEMAS["files"]
    used = {f for op in files["operations"]
            for f in op["required_fields"] + op["optional_fields"]}

    assert used <= set(files["field_specs"]), used - set(files["field_specs"])


# ------------------------------------------------------------------ list (discovery)

async def test_list_returns_the_same_item_shape_as_read():
    """Sharing the shape is the point: {{nodeId.files[0].url}} means the same thing whichever
    operation produced it, so downstream references and the schema-path extractor need no new
    cases."""
    out = await _run("list")

    read_out = await _run("read", file_id=str(_FILE))
    assert set(out["filesStep"]["files"][0]) == set(read_out["filesStep"]["files"][0])


async def test_list_reports_the_unclipped_total():
    """Without it a workflow cannot tell "these are all the files" from "these are the first 50"
    — and it would act on a prefix believing it was the whole set."""
    _FakeFileService.list_result = {"items": [_row_dict()], "total": 137}

    out = await _run("list")

    assert out["filesStep"]["total"] == 137
    assert len(out["filesStep"]["files"]) == 1


async def test_list_defaults_to_the_workspace_root_not_everywhere():
    """list_files treats folder_id=None as EVERY folder, which would make the default output
    depend on the org's whole file count. Root is where write puts a file with no folder, so it is
    the answer that matches the rest of the node."""
    await _run("list")

    call = _FakeFileService.instances[-1].calls[-1][1]
    assert call["folder_id"] is None and call["root_only"] is True


async def test_list_targets_a_named_folder_when_given_one():
    folder = uuid.uuid4()
    await _run("list", state={"pick": {"id": str(folder)}}, folder_id="{{pick.id}}")

    call = _FakeFileService.instances[-1].calls[-1][1]
    assert call["folder_id"] == folder and call["root_only"] is False


@pytest.mark.parametrize("raw,expected", [
    (None, 50),
    ("10", 10),
    ("100000", 200),
    ("0", 1),
    ("-3", 1),
    ("not a number", 50),
    ("{{unresolved.limit}}", 50),
])
async def test_the_list_limit_is_clamped(raw, expected):
    """Author-supplied, but it can be a {{nodeId.path}} resolved from an upstream node at run time
    — so it is exactly as trustworthy as that node is. Junk falls back rather than halting: a
    listing is not worth failing a workflow over."""
    await _run("list", limit=raw)

    assert _FakeFileService.instances[-1].calls[-1][1]["limit"] == expected


async def test_list_only_returns_live_files():
    await _run("list")

    assert _FakeFileService.instances[-1].calls[-1][1]["scope"] == "active"


async def test_list_needs_no_configuration_at_all():
    """Its whole value is acting on files that were NOT bound at design time, so requiring an input
    would defeat it. A bare list node must be valid."""
    from app.models.workflow_schemas import FilesNodeConfig

    FilesNodeConfig(operation="list")  # must not raise


async def test_a_list_limit_may_arrive_as_a_json_number():
    """A config panel has every reason to send 50 rather than "50" for something called a maximum,
    and pydantic v2 does not coerce int to str — that would be a validation error on save."""
    from app.models.workflow_schemas import FilesNodeConfig

    assert FilesNodeConfig(operation="list", limit=50).limit == "50"


async def test_list_is_read_only():
    """No approval gate and no mutation: it is a workflow node (design-time consent) and it only
    reads metadata."""
    await _run("list")

    calls = [c[0] for s in _FakeFileService.instances for c in s.calls]
    assert calls == ["list_files"]
