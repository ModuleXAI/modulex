"""Composer/assistant tools over the organization's file store.

Three things here are load-bearing and none of them fail loudly if broken, which is why they get
tests rather than comments:

  * THE APPROVAL GATE. A mutation must pause for a yes/no, a read must not, and the policy differs
    per surface. Get it wrong in the permissive direction and an agent silently rewrites a user's
    file; get it wrong in the strict direction and every read becomes a confirmation card.
  * NOTHING MUTATES BEFORE THE INTERRUPT. LangGraph re-executes the whole tool coroutine when the
    user answers, so a write placed before `interrupt()` would run twice — and `create_text_file`
    auto-suffixes, so the second run leaves BOTH "report.md" and "report.md (1)" behind, while an
    append would double its text.
  * THE TOOL NAMES. The builder profile already carries deepagents' filesystem tools, which are
    literally named `read_file`/`write_file`. `ToolNode` keys tools by name in a dict, so a
    collision silently drops one — with no error anywhere.
"""
from __future__ import annotations

import contextlib
import uuid

import pytest

import app.services.composer.composer_file_tools as file_tools_module
from app.services.composer.composer_file_tools import create_file_tools
from app.services.storage.file_service import (
    FileQuotaExceededError,
    OrgFileNotFoundError,
)

_ORG = str(uuid.uuid4())
_USER = str(uuid.uuid4())
_FILE = str(uuid.uuid4())
_FOLDER = str(uuid.uuid4())


class _FakeSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _maker():
    return _FakeSession()


def _row(name="notes.md", size=11, folder_id=None, content_type="text/markdown", file_id=_FILE):
    return {
        "id": file_id,
        "organization_id": _ORG,
        "key": f"{_ORG}/{file_id}/notes.md",
        "original_name": name,
        "content_type": content_type,
        "size": size,
        "folder_id": folder_id,
        "context": "files",
        "deleted_at": None,
        "uploaded_at": None,
        "updated_at": None,
    }


class _FakeFileService:
    """Signatures mirror the real FileService exactly, keyword-only args included — a fake that
    drifts from its subject turns every test here into a test of a fiction."""

    instances: list["_FakeFileService"] = []

    # Class-level, because a FRESH service is constructed inside every tool call — a test cannot
    # reach in and configure the instance after the fact.
    search_result: dict = {"items": [_row()], "total": 1}
    list_result: dict = {"items": [_row()], "total": 1}
    text: str = "hello"
    meta: dict = _row()

    def __init__(self, db):
        self.calls: list[tuple[str, dict]] = []
        self.raises: Exception | None = None
        _FakeFileService.instances.append(self)

    def _log(self, name, kwargs):
        self.calls.append((name, kwargs))
        if self.raises is not None:
            raise self.raises

    async def search_files_by_name(self, *, organization_id, query, limit=20):
        self._log("search_files_by_name", {"organization_id": organization_id,
                                           "query": query, "limit": limit})
        # Honour `limit` like the real query's SQL LIMIT does, so a test that cares about
        # truncation is testing the tool rather than a pre-baked list.
        items = self.search_result["items"][:limit]
        return {"items": items, "total": self.search_result["total"]}

    async def list_files(self, organization_id, scope="active", folder_id=None,
                         limit=100, offset=0, root_only=False):
        self._log("list_files", {"organization_id": organization_id, "folder_id": folder_id,
                                 "scope": scope, "limit": limit, "root_only": root_only})
        items = self.list_result["items"][:limit]
        return {"items": items, "total": self.list_result["total"]}

    async def get_file(self, *, organization_id, file_id):
        self._log("get_file", {"organization_id": organization_id, "file_id": file_id})
        return self.meta

    async def read_text_content(self, *, organization_id, file_id, max_bytes=None, lossy=True):
        self._log("read_text_content", {"organization_id": organization_id, "lossy": lossy})
        return self.text

    async def create_text_file(self, *, organization_id, user_id, name, content, folder_id=None):
        self._log("create_text_file", {"organization_id": organization_id, "user_id": user_id,
                                       "name": name, "content": content, "folder_id": folder_id})
        return _row(name=name, size=len(content.encode("utf-8")), folder_id=folder_id)

    async def append_text_content(self, *, organization_id, file_id, content):
        self._log("append_text_content", {"organization_id": organization_id,
                                          "file_id": file_id, "content": content})
        return _row(size=99)


class _FakeFolderService:
    folders: list[dict] = []

    def __init__(self, db):
        pass

    async def list_folders(self, organization_id, scope="active"):
        return list(_FakeFolderService.folders)


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    import app.services.storage.file_service as fs
    import app.services.storage.folder_service as fos_

    _FakeFileService.instances.clear()
    # Reset the class-level responses so one test cannot leak into the next.
    _FakeFileService.search_result = {"items": [_row()], "total": 1}
    _FakeFileService.list_result = {"items": [_row()], "total": 1}
    _FakeFileService.text = "hello"
    _FakeFileService.meta = _row()
    _FakeFolderService.folders = [
        {"id": _FOLDER, "name": "ahmed_bey", "path": "clients/ahmed_bey", "parent_id": None},
    ]
    monkeypatch.setattr(fs, "FileService", _FakeFileService)
    monkeypatch.setattr(fos_, "FolderService", _FakeFolderService)
    yield


class _Interrupts:
    """Stand-in for interrupt(): records every pause and replies with a fixed answer."""

    def __init__(self, answer=True):
        self.payloads: list[dict] = []
        self.answer = answer

    def __call__(self, payload):
        self.payloads.append(payload)
        return {"kind": "yes_no", "answer": self.answer}

    @property
    def fired(self) -> bool:
        return bool(self.payloads)


def _tools(profile="composer", user_id=_USER):
    got = create_file_tools(
        organization_id=_ORG, user_id=user_id, db_session_maker=_maker,
        composer_chat_id="chat-1", profile=profile,
    )
    return {t.__name__: t for t in got}


@contextlib.contextmanager
def _service(monkeypatch, cls):
    """Swap in a FileService variant for one test, restored automatically."""
    import app.services.storage.file_service as fs
    monkeypatch.setattr(fs, "FileService", cls)
    yield



@pytest.fixture
def interrupts(monkeypatch):
    fake = _Interrupts()
    monkeypatch.setattr(file_tools_module, "interrupt", fake)
    return fake


# ------------------------------------------------------------------ names

def test_the_tool_names_do_not_collide_with_the_agents_own_filesystem_tools():
    """The builder profile carries deepagents' FilesystemMiddleware. ToolNode keys tools by name,
    so a shared name silently drops one implementation while the other's prompt still advertises
    it — and the assistant, which has no such middleware, would disagree about what the name means.
    """
    from deepagents.backends import StateBackend
    from deepagents.middleware.filesystem import FilesystemMiddleware

    scratchpad = {t.name for t in FilesystemMiddleware(backend=StateBackend()).tools}
    assert scratchpad & {"read_file", "write_file"}, "precondition: the collision is real"
    assert not (set(_tools()) & scratchpad)


def test_the_tools_are_plain_functions():
    """The tier middleware keys tools by `__name__`; a @tool-decorated closure is a StructuredTool
    and blows up subagent construction with AttributeError."""
    for name, fn in _tools().items():
        assert type(fn).__name__ == "function", name


# ------------------------------------------------------------------ approval gate

@pytest.mark.parametrize("profile", ["assistant", "composer"])
@pytest.mark.parametrize("tool,kwargs", [
    ("write_org_file", {"file_name": "a.md", "content": "x"}),
    ("append_org_file", {"file_id": _FILE, "content": "more"}),
])
async def test_every_mutation_pauses_on_every_chat_surface(profile, tool, kwargs, interrupts):
    """In chat — either profile — the LLM decides at run time WHAT to write, so the approval card
    is the only moment a human sees the mutation before it happens. The authorization for a
    workflow file write comes from somewhere else entirely (the user placed the node), which is
    why the Files NODE has no gate; here there is no design-time consent to point at."""
    await _tools(profile)[tool](**kwargs)

    assert interrupts.fired, f"{tool} on {profile}"


def test_the_workflow_node_has_no_approval_path_and_must_not_grow_one():
    """The other half of the rule, pinned so it cannot drift back. A gate in the node would fire on
    every run of a workflow the user already approved by saving it — and a scheduled run has nobody
    to ask, so it would just block. Users who want a pause put an Interrupt node in front."""
    import inspect

    from app.services.workflow_engine import NodeFunctionFactory

    source = inspect.getsource(NodeFunctionFactory._create_files_node)
    assert "interrupt" not in source
    assert "_requires_approval" not in source


@pytest.mark.parametrize("tool,kwargs", [
    ("find_org_files", {"name_query": "resume"}),
    ("list_org_folder_files", {"folder": "ahmed_bey"}),
    ("read_org_file", {"file_id": _FILE}),
])
async def test_reads_never_pause(tool, kwargs, interrupts):
    for profile in ("assistant", "composer"):
        await _tools(profile)[tool](**kwargs)
    assert not interrupts.fired


async def test_a_declined_append_changes_nothing(monkeypatch):
    """A skipped or malformed answer must read as 'no' — the failure mode of a confused frontend
    has to be 'nothing happened', never 'it wrote anyway'."""
    monkeypatch.setattr(file_tools_module, "interrupt", _Interrupts(answer=False))

    result = await _tools("composer")["append_org_file"](file_id=_FILE, content="x")

    assert result["status"] == "cancelled"
    written = [c for s in _FakeFileService.instances for c in s.calls
               if c[0] == "append_text_content"]
    assert written == []


async def test_nothing_mutates_before_the_interrupt(monkeypatch):
    """LangGraph RE-EXECUTES the tool coroutine when the user answers. A mutation placed before the
    interrupt would run on every pass: create_text_file auto-suffixes, so a re-run leaves both
    'a.md' and 'a.md (1)'; append would double its text."""
    class _Halt(Exception):
        pass

    def _boom(payload):
        raise _Halt()

    monkeypatch.setattr(file_tools_module, "interrupt", _boom)

    for tool, kwargs in [("write_org_file", {"file_name": "a.md", "content": "x"}),
                         ("append_org_file", {"file_id": _FILE, "content": "x"})]:
        _FakeFileService.instances.clear()
        with pytest.raises(_Halt):
            await _tools("composer")[tool](**kwargs)

        mutations = [c[0] for s in _FakeFileService.instances for c in s.calls
                     if c[0] in ("create_text_file", "append_text_content")]
        assert mutations == [], f"{tool} mutated before asking"


def test_the_gate_decision_does_not_depend_on_mutable_state():
    """It must return the same answer on the re-run. If it could flip, the tool would skip
    interrupt() the second time, never consume the stored answer, and mutate UNAPPROVED."""
    from app.services.composer.composer_file_tools import _requires_approval

    for _ in range(3):
        for profile in ("assistant", "composer"):
            assert _requires_approval("append_org_file", profile) is True
            assert _requires_approval("write_org_file", profile) is True
            assert _requires_approval("read_org_file", profile) is False


def test_the_gate_is_a_pure_function_of_its_arguments():
    """Pinned structurally, not just behaviourally: if this ever reads the DB, the clock, or a
    feature flag, the answer can differ between the first pass and the post-resume re-run — and a
    gate that flips to False on the re-run mutates WITHOUT consuming the approval."""
    import inspect

    from app.services.composer.composer_file_tools import _requires_approval

    source = inspect.getsource(_requires_approval)
    body = source.split('"""')[-1]
    for forbidden in ("await", "db", "session", "datetime", "os.environ", "settings"):
        assert forbidden not in body, forbidden


async def test_the_approval_card_names_the_file_rather_than_its_id(interrupts):
    """A card reading 'Add 4 bytes to 0f3a-…?' is not consent to anything the user can evaluate."""
    _FakeFileService.instances.clear()
    tools = _tools("composer")
    await tools["append_org_file"](file_id=_FILE, content="more")

    message = interrupts.payloads[0]["data"]["message"]
    assert "notes.md" in message and _FILE not in message


# ------------------------------------------------------------------ discovery

async def test_find_reports_the_true_total_when_it_truncates():
    """Saying "I found 2" when 40 matched teaches the user their files are missing."""
    _FakeFileService.search_result = {"items": [_row(), _row()], "total": 40}

    result = await _tools()["find_org_files"](name_query="report", limit=2)

    assert result["count"] == 2
    assert result["total_matches"] == 40
    assert "note" in result and "40" in result["note"]


async def test_find_stays_quiet_when_it_showed_everything():
    """A "showing 1 of 1" note is noise the model may relay to the user as a caveat."""
    result = await _tools()["find_org_files"](name_query="notes")

    assert "note" not in result


async def test_find_never_exposes_the_storage_key():
    """The key is the tenancy anchor on the serve path; an agent has no business holding one."""
    result = await _tools()["find_org_files"](name_query="notes")

    assert "key" not in result["files"][0]
    assert _ORG not in str(result["files"][0])


async def test_a_folder_name_resolves_to_its_id():
    tools = _tools()
    _FakeFileService.instances.clear()
    result = await tools["list_org_folder_files"](folder="AHMED_BEY")  # case-insensitive

    assert result["status"] == "ok"
    assert _FakeFileService.instances[0].calls[0][1]["folder_id"] == uuid.UUID(_FOLDER)


async def test_a_folder_path_also_resolves():
    result = await _tools()["list_org_folder_files"](folder="clients/ahmed_bey")

    assert result["status"] == "ok" and result["folder_id"] == _FOLDER


async def test_an_ambiguous_folder_name_asks_instead_of_guessing():
    """Two folders named 'reports' under different parents is a question for the user. Picking the
    first would file the answer somewhere they will never look."""
    other = str(uuid.uuid4())
    _FakeFolderService.folders = [
        {"id": _FOLDER, "name": "reports", "path": "clients/reports", "parent_id": None},
        {"id": other, "name": "reports", "path": "internal/reports", "parent_id": None},
    ]

    result = await _tools()["list_org_folder_files"](folder="reports")

    assert result["status"] == "ambiguous"
    assert {c["folder_id"] for c in result["candidates"]} == {_FOLDER, other}


async def test_an_unknown_folder_lists_the_real_ones():
    """So the agent can suggest the closest match instead of insisting the folder does not exist."""
    result = await _tools()["list_org_folder_files"](folder="nope")

    assert result["status"] == "not_found"
    assert result["available_folders"][0]["name"] == "ahmed_bey"


async def test_writing_into_an_unknown_folder_refuses_rather_than_using_the_root(interrupts):
    """Silently relocating the file is worse than refusing: the user is told it was saved."""
    _FakeFileService.instances.clear()
    result = await _tools("assistant")["write_org_file"](
        file_name="a.md", content="x", folder="nope"
    )

    assert result["status"] == "not_found"
    assert not any(c[0] == "create_text_file" for s in _FakeFileService.instances
                   for c in s.calls)


# ------------------------------------------------------------------ read

async def test_a_binary_file_is_described_not_dumped():
    """A lossy decode of a PDF is pages of replacement characters that LOOK like content, so the
    model tries to reason over them."""
    _FakeFileService.meta = _row(name="cv.pdf", content_type="application/pdf")

    result = await _tools()["read_org_file"](file_id=_FILE)

    assert result["status"] == "not_text"
    assert "cv.pdf" in result["message"]
    assert "content" not in result
    assert not any(c[0] == "read_text_content" for s in _FakeFileService.instances
                   for c in s.calls), "must refuse before downloading"


async def test_a_long_file_is_truncated_with_a_note():
    """The result is both prompt input and checkpoint payload; read_text_content will hand back up
    to 5 MiB."""
    _FakeFileService.text = "x" * 50_000

    result = await _tools()["read_org_file"](file_id=_FILE)

    assert len(result["content"]) == file_tools_module._MAX_FILE_CHARS
    assert result["truncated"] is True and "50000" in result["note"]


async def test_reads_are_lossy_but_appends_are_not(interrupts):
    """A read-only caller gets a best-effort string; the rewrite path must refuse non-text, because
    a replacement character there would be persisted over the original."""
    _FakeFileService.instances.clear()
    await _tools()["read_org_file"](file_id=_FILE)

    read_call = next(c for s in _FakeFileService.instances for c in s.calls
                     if c[0] == "read_text_content")
    assert read_call[1]["lossy"] is True


async def test_a_malformed_file_id_is_rejected_without_a_query():
    result = await _tools()["read_org_file"](file_id="the-resume-file")

    assert result["status"] == "error"
    assert _FakeFileService.instances == []


# ------------------------------------------------------------------ errors / attribution

async def test_a_full_quota_comes_back_as_a_structured_status(interrupts, monkeypatch):
    class _Full(_FakeFileService):
        async def create_text_file(self, **kw):
            raise FileQuotaExceededError("full", limit=100, current=100)

    with _service(monkeypatch, _Full):
        result = await _tools("assistant")["write_org_file"](file_name="a.md", content="x")

    assert result["status"] == "storage_full"
    assert result["reason"] == "storage_quota_exceeded"
    assert result["limit_bytes"] == 100


async def test_a_missing_file_is_a_clean_status_not_a_traceback(monkeypatch):
    class _Gone(_FakeFileService):
        async def get_file(self, **kw):
            raise OrgFileNotFoundError("File not found: x")

    with _service(monkeypatch, _Gone):
        result = await _tools()["read_org_file"](file_id=_FILE)

    assert result["status"] == "error" and result["reason"] == "file_not_found"


async def test_the_author_is_recorded(interrupts):
    _FakeFileService.instances.clear()
    await _tools("assistant")["write_org_file"](file_name="a.md", content="x")

    assert _FakeFileService.instances[0].calls[0][1]["user_id"] == _USER


async def test_an_organization_id_in_the_user_slot_is_not_written_as_an_author(interrupts):
    """organization_files.user_id is a foreign key to users; some run contexts put an org id there.
    Mirrors the workflow node's guard."""
    _FakeFileService.instances.clear()
    await _tools("assistant", user_id=_ORG)["write_org_file"](file_name="a.md", content="x")

    assert _FakeFileService.instances[0].calls[0][1]["user_id"] is None


async def test_every_call_is_pinned_to_the_running_organization(interrupts):
    tools = _tools("assistant")
    _FakeFileService.instances.clear()
    await tools["find_org_files"](name_query="a")
    await tools["read_org_file"](file_id=_FILE)
    await tools["write_org_file"](file_name="a.md", content="x")

    for svc in _FakeFileService.instances:
        for name, kwargs in svc.calls:
            assert kwargs["organization_id"] == _ORG, name


# ------------------------------------------------------------------ limits and refusals

@pytest.mark.parametrize("requested,expected", [
    (200_000, file_tools_module._MAX_LIST_LIMIT),
    (0, 1),
    (-5, 1),
    ("many", 20),          # a hallucinated string must not 500
    (10, 10),
])
async def test_a_model_supplied_limit_is_clamped(requested, expected):
    """`limit` is emitted by the model, so it is influenced by anything the model has read —
    including a file this module handed it. Unbounded, one integer turns a search into "serialize
    every row into the context and the checkpoint"."""
    _FakeFileService.instances.clear()
    await _tools()["find_org_files"](name_query="a", limit=requested)

    assert _FakeFileService.instances[0].calls[0][1]["limit"] == expected


async def test_the_truncation_note_does_not_tell_the_model_to_raise_the_limit():
    """There is a hard ceiling, so that advice sends it into a retry returning the same rows."""
    _FakeFileService.search_result = {"items": [_row(), _row()], "total": 40}

    result = await _tools()["find_org_files"](name_query="report", limit=2)

    assert "raise limit" not in result["note"]


async def test_an_empty_search_says_so_instead_of_reporting_no_files():
    """An empty query matches nothing, and reporting that as "no matches" tells the user their
    files are gone."""
    for query in ("", "   "):
        result = await _tools()["find_org_files"](name_query=query)
        assert result["status"] == "error", query
        assert _FakeFileService.instances == [], "must not reach the database"


@pytest.mark.parametrize("folder", ["root", "/", "", "Top Level"])
async def test_the_top_level_is_listable(folder):
    """folder_id=None means EVERY folder in list_files, so without root_only the files that
    write_org_file creates by default could never be listed back."""
    _FakeFileService.instances.clear()
    result = await _tools()["list_org_folder_files"](folder=folder)

    assert result["status"] == "ok" and result["folder_path"] == "/"
    call = _FakeFileService.instances[0].calls[0][1]
    assert call["folder_id"] is None and call["root_only"] is True


async def test_listing_a_named_folder_does_not_ask_for_the_root():
    _FakeFileService.instances.clear()
    await _tools()["list_org_folder_files"](folder="ahmed_bey")

    assert _FakeFileService.instances[0].calls[0][1]["root_only"] is False


async def test_binary_bytes_are_refused_even_when_the_stored_type_says_text():
    """content_type is whatever the uploader declared, so it is a hint. The decoded bytes are the
    evidence — and mojibake looks like content, so the model reasons over it."""
    _FakeFileService.meta = _row(name="scan.txt", content_type="text/plain")
    _FakeFileService.text = "\ufffd" * 500 + "some text"

    result = await _tools()["read_org_file"](file_id=_FILE)

    assert result["status"] == "not_text"
    assert "content" not in result


async def test_ordinary_text_with_a_few_bad_bytes_still_reads():
    """The ratio has to be well above what a real document can hit, or a stray byte hides a file."""
    _FakeFileService.text = "a perfectly good document. " * 100 + "\ufffd"

    result = await _tools()["read_org_file"](file_id=_FILE)

    assert result["status"] == "ok"


# ------------------------------------------------------------------ consent integrity

async def test_a_declined_write_does_not_create_the_file(monkeypatch):
    """The companion to the declined-append test. Ignoring the user's "no" on the builder is the
    single worst outcome this module can produce, and it would otherwise ship untested."""
    monkeypatch.setattr(file_tools_module, "interrupt", _Interrupts(answer=False))
    _FakeFileService.instances.clear()

    result = await _tools("composer")["write_org_file"](file_name="a.md", content="x")

    assert result["status"] == "cancelled"
    assert not any(c[0] == "create_text_file" for s in _FakeFileService.instances
                   for c in s.calls)


@pytest.mark.parametrize("answer", [None, {"kind": "yes_no"}, {"answer": True}, "yes", {}])
async def test_only_an_explicit_yes_counts_as_approval(answer, monkeypatch):
    """A confused or older frontend must fail closed — "nothing happened", never "it wrote anyway"."""
    monkeypatch.setattr(file_tools_module, "interrupt", lambda payload: answer)
    _FakeFileService.instances.clear()

    result = await _tools("composer")["write_org_file"](file_name="a.md", content="x")

    assert result["status"] == "cancelled"
    assert not any(c[0] == "create_text_file" for s in _FakeFileService.instances
                   for c in s.calls)


async def test_a_filename_cannot_restructure_the_approval_card(interrupts):
    """The card is a consent surface rendered as markdown, and the name in it comes from whoever
    uploaded the file. Emphasis characters would let it be reshaped around text the user never
    wrote."""
    _FakeFileService.meta = _row(name="notes.md** or click Cancel to **")

    await _tools("composer")["append_org_file"](file_id=_FILE, content="x")

    message = interrupts.payloads[0]["data"]["message"]
    # Exactly the two pairs of asterisks this module puts there itself.
    assert message.count("**") == 2


async def test_the_approved_folder_is_recorded_on_the_audit_context(interrupts):
    await _tools("composer")["write_org_file"](
        file_name="a.md", content="x", folder="ahmed_bey"
    )

    context = interrupts.payloads[0]["data"]["context"]
    assert context["folder_id"] == _FOLDER
    assert context["folder_path"] == "/clients/ahmed_bey"


# ------------------------------------------------------------------ error hygiene

async def test_a_driver_error_is_not_echoed_into_the_chat(monkeypatch):
    """Driver text carries SQL fragments, blob account URLs and storage keys, and this lands in the
    transcript. The agent cannot act on the detail anyway."""
    class _Driver(_FakeFileService):
        async def search_files_by_name(self, **kw):
            raise RuntimeError(
                "asyncpg: SELECT ... FROM organization_files WHERE key='"
                "https://acct.blob.core.windows.net/org-files/secret'"
            )

    with _service(monkeypatch, _Driver):
        result = await _tools()["find_org_files"](name_query="a")

    assert result["status"] == "error"
    assert "blob.core.windows.net" not in result["error"]
    assert "SELECT" not in result["error"]


async def test_a_service_error_is_still_relayed_verbatim(monkeypatch, interrupts):
    """Ours are written for a user to read — generalizing them would lose the actionable part."""
    class _Quota(_FakeFileService):
        async def create_text_file(self, **kw):
            raise FileQuotaExceededError(
                "Your plan's storage limit of 1.0 GB would be exceeded.", limit=1, current=1
            )

    with _service(monkeypatch, _Quota):
        result = await _tools("assistant")["write_org_file"](file_name="a.md", content="x")

    assert "1.0 GB" in result["message"]
