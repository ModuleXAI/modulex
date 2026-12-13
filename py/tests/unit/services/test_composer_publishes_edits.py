"""A composer edit has to reach the canvas that is watching it.

The composer writes the CANONICAL `workflows.workflow_schema` row on every accepted batch — not a
pending snapshot — so the moment a batch commits, any open builder is rendering a document that no
longer exists. The only thing that closes that gap is a message on `workflow:{id}:changes`, which an
SSE endpoint relays to the browser.

Retiring the v1 toolset dropped this. v1 published from six places; the replacement inherited one,
in a different module, for a tool that edits input parameters rather than the graph. So the model
would build an entire workflow, every node saved correctly, and the canvas showed nothing until the
user pressed Save and the page re-read — which looks exactly like "the composer did not do
anything" and was reported that way.

There are two channels and the distinction is load-bearing. `workflow:updated` is the one that
reaches the CANVAS — the collaboration server subscribes to it, finds the room for `workflow_id`
and re-emits to every client there. Its client only re-renders when the message carries the whole
`workflow` document, and it reads `version`, defaulting a missing key to 0 — which a client
discards as older than what it already has. So publishing the right thing on the wrong key is
indistinguishable from not publishing at all.

The publish is checked as an OUTCOME (the right channels, the right shape, after the commit) rather
than as a line of code, so moving it or renaming the helper cannot break the check without breaking
the behaviour.
"""
from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.composer.composer_graph_access import create_graph_access

WORKFLOW_ID = str(uuid.uuid4())

_SCHEMA = {
    "metadata": {"name": "t"},
    "state_schema": {"fields": {}},
    "nodes": [],
    "edges": [],
}


class _Recorder:
    """Stands in for the Redis client, remembering what was published and when."""

    def __init__(self, committed):
        self.messages = []
        self._committed = committed

    async def publish(self, channel, payload):
        # Captured at publish time so the ordering assertion is about what actually happened
        # rather than about the order of two statements in a file.
        self.messages.append((channel, json.loads(payload), self._committed[0]))


def _db(row):
    db = MagicMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = row
    db.execute = AsyncMock(return_value=result)
    db.commit = AsyncMock()
    db.__aenter__ = AsyncMock(return_value=db)
    db.__aexit__ = AsyncMock(return_value=False)
    return db


async def _apply(operations, *, schema=None):
    committed = [False]
    row = SimpleNamespace(
        id=uuid.uuid4(),
        workflow_schema=dict(schema or _SCHEMA),
        edit_version=4,
        updated_at=None,
    )
    db = _db(row)

    async def _commit():
        committed[0] = True

    db.commit = AsyncMock(side_effect=_commit)
    recorder = _Recorder(committed)

    async def _redis():
        return SimpleNamespace(_redis=recorder)

    _load, apply_operations = create_graph_access(
        workflow_id=WORKFLOW_ID, db_session_maker=lambda: db
    )

    with patch("app.services.redis_event_service.get_redis_service", _redis), patch(
        "app.services.workflow_graph_sync.ensure_graph_rows", AsyncMock()
    ):
        result = await apply_operations(operations)
    return result, recorder, row


def _canvas_message(recorder):
    """The message on the channel that actually reaches a browser."""
    for channel, payload, _committed in recorder.messages:
        if channel == "workflow:updated":
            return payload
    raise AssertionError(f"no canvas message; published on {[c for c, _, _ in recorder.messages]}")


_ADD_NODE = [{
    "op": "add_node",
    "id": "a",
    "node_type": "transformer",
    "config": {"source": "{{payload}}", "operations": []},
}]


@pytest.mark.asyncio
async def test_an_accepted_batch_announces_itself_on_the_workflows_channel():
    result, recorder, _row = await _apply(_ADD_NODE)

    assert "error" not in result, result
    assert recorder.messages, "the canvas was never told the workflow changed"

    channels = {channel for channel, _p, _c in recorder.messages}
    assert "workflow:updated" in channels, (
        "nothing was published on the channel the collaboration server listens to, so no open "
        f"canvas can learn about this edit (published on: {sorted(channels)})"
    )
    assert f"workflow:{WORKFLOW_ID}:changes" in channels


@pytest.mark.asyncio
async def test_the_announcement_carries_the_version_that_was_just_written():
    """A subscriber reacts by re-reading, and uses this to tell its own echo from someone else's
    edit. A stale number makes it drop the update it was waiting for."""
    _result, recorder, row = await _apply(_ADD_NODE)

    payload = _canvas_message(recorder)
    # `version`, not `edit_version`: the relay reads `data.version` and defaults it to 0, so the
    # wrong key arrives as version 0 and the client drops the update as stale.
    assert payload["version"] == row.edit_version == 5


@pytest.mark.asyncio
async def test_nothing_is_announced_until_the_write_has_committed():
    """A subscriber answers by re-reading the workflow. Announcing before the commit races it into
    fetching the state the edit was meant to replace."""
    _result, recorder, _row = await _apply(_ADD_NODE)

    assert all(was_committed for _c, _p, was_committed in recorder.messages)


@pytest.mark.asyncio
async def test_a_rejected_batch_announces_nothing():
    """Nothing was written, so a canvas that re-read would find the document it already has — and
    a change notification for a change that did not happen trains a client to ignore them."""
    # An llm node with no model: it validates as an operation and then fails to compile, which is
    # the case that must write nothing AND announce nothing.
    bad = [{"op": "add_node", "id": "b", "node_type": "llm",
            "config": {"prompt": "x", "llm": {"integration_name": "", "provider_id": "",
                                              "model_id": None}}}]
    result, recorder, _row = await _apply(bad)

    assert "error" in result
    assert recorder.messages == []


@pytest.mark.asyncio
async def test_a_failing_publish_never_costs_the_user_their_edit():
    """The notification is an optimisation on top of a write that already succeeded. Losing the
    message costs a reload; losing the edit costs the work."""
    committed = [False]
    row = SimpleNamespace(
        id=uuid.uuid4(), workflow_schema=dict(_SCHEMA), edit_version=1, updated_at=None
    )
    db = _db(row)

    async def _commit():
        committed[0] = True

    db.commit = AsyncMock(side_effect=_commit)

    async def _broken():
        raise RuntimeError("redis is down")

    _load, apply_operations = create_graph_access(
        workflow_id=WORKFLOW_ID, db_session_maker=lambda: db
    )
    with patch("app.services.redis_event_service.get_redis_service", _broken), patch(
        "app.services.workflow_graph_sync.ensure_graph_rows", AsyncMock()
    ):
        result = await apply_operations(_ADD_NODE)

    assert "error" not in result, result
    assert committed[0] is True
    assert result["edit_version"] == 2


@pytest.mark.asyncio
async def test_the_canvas_message_carries_the_whole_document():
    """Its client re-renders only when `workflow` is present. A bare version number would leave the
    canvas exactly as stale as no message at all — and the alternative, making every client refetch
    on every batch, turns one edit into a request per client per step of the model's output."""
    _result, recorder, _row = await _apply(_ADD_NODE)

    workflow = _canvas_message(recorder)["workflow"]

    assert [n["id"] for n in workflow["nodes"]] == ["a"]
    assert "edges" in workflow and "state_schema" in workflow


@pytest.mark.asyncio
async def test_the_canvas_message_names_the_composer_as_its_source():
    """The client suppresses the echo of edits it made itself by looking at this, so a wrong or
    missing source either double-applies an edit or silently drops it."""
    _result, recorder, _row = await _apply(_ADD_NODE)

    assert _canvas_message(recorder)["source"] == "composer"
