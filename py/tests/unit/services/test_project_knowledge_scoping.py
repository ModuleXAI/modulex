"""Granting a knowledge base must actually grant it — and nothing else.

Found by running the capability grant end to end on 2026-08-02. Asked to run
`list_knowledge_bases`, the assistant reported::

    {"knowledge_bases": [], "count": 4}

Four defects at once, and all four were invisible because the failure mode was
"the feature does nothing":

1. `search_knowledge` was DROPPED. The wrapper matched on the name
   "search_knowledge_base"; the tool is called "search_knowledge". Dropping an
   unrecognized tool is the right security default, but it turned a total
   capability loss into something that looked like normal operation.
2. The listing filter read `kb["id"]`; the payload carries `knowledge_base_id`.
   `str(None)` was compared against the allowlist, so every GRANTED knowledge
   base was filtered out.
3. `count` was forwarded unfiltered — the organization's true total. A filtered
   list beside an unfiltered count is not a partial fix, it is a disclosure: an
   external end-user learns how many collections the organization holds.
4. `_restrict_search` called the underlying tool with `limit=`, which is not a
   parameter of `search_knowledge` (it takes `top_k`). Masked by defect 1, and
   would have raised TypeError the moment that was fixed.

Net effect: granting a knowledge base gave the assistant a listing that always
returned empty, no search tool at all, and one leaked integer.
"""

from __future__ import annotations

import inspect

import pytest

from app.services.projects.assistant import (
    _restrict_listing,
    _restrict_search,
    _scoped_knowledge_tools,
)

pytestmark = pytest.mark.unit

GRANTED = "6ca16289-38cc-4fd3-b626-ecd35aeb6fcc"
WITHHELD = "852afbb9-4379-4184-8ae8-0c849e4b7aa5"


def _listing_payload() -> dict:
    """The shape composer_knowledge_tools actually returns."""
    return {
        "knowledge_bases": [
            {"knowledge_base_id": GRANTED, "name": "testkb"},
            {"knowledge_base_id": WITHHELD, "name": "adamgallovay"},
            {"knowledge_base_id": "43019a56-597b-4283-ae12-d81226f120bd", "name": "yenitaze"},
        ],
        "count": 3,
    }


async def test_the_granted_knowledge_base_is_visible():
    """The positive half. It returned [] in production."""

    async def upstream():
        return _listing_payload()

    result = await _restrict_listing(upstream, {GRANTED})()

    assert [kb["name"] for kb in result["knowledge_bases"]] == ["testkb"]


async def test_withheld_knowledge_bases_are_invisible():
    async def upstream():
        return _listing_payload()

    result = await _restrict_listing(upstream, {GRANTED})()

    serialized = repr(result)
    assert WITHHELD not in serialized
    assert "adamgallovay" not in serialized
    assert "yenitaze" not in serialized


async def test_the_count_is_recomputed_not_forwarded():
    """A filtered list beside the org's true total still discloses it."""

    async def upstream():
        return _listing_payload()

    result = await _restrict_listing(upstream, {GRANTED})()

    assert result["count"] == 1, (
        "count still reports the organization's total; an external end-user can "
        "read how many knowledge bases the organization holds"
    )


async def test_search_refuses_a_knowledge_base_that_was_not_granted():
    called = False

    async def upstream(**kwargs):
        nonlocal called
        called = True
        return {"status": "ok"}

    result = await _restrict_search(upstream, {GRANTED})(
        query="anything", knowledge_base_id=WITHHELD
    )

    assert result["status"] == "error"
    assert not called, "the underlying search ran for a knowledge base outside the grant"


async def test_search_passes_through_for_a_granted_knowledge_base():
    seen: dict = {}

    async def upstream(**kwargs):
        seen.update(kwargs)
        return {"status": "ok", "matches": []}

    result = await _restrict_search(upstream, {GRANTED})(
        query="hello", knowledge_base_id=GRANTED, top_k=3
    )

    assert result["status"] == "ok"
    # Pins defect 4: the call has to match the underlying signature, not a
    # remembered one.
    assert seen == {"query": "hello", "knowledge_base_id": GRANTED, "top_k": 3}


def test_the_wrapper_signature_matches_the_tool_it_wraps():
    """Otherwise the mismatch only appears when a real end-user triggers it."""
    from app.services.composer.composer_knowledge_tools import create_knowledge_tools

    underlying = {
        tool.__name__: tool
        for tool in create_knowledge_tools(organization_id="org", db_session_maker=None)
    }
    wrapper = _restrict_search(underlying["search_knowledge"], set())

    assert list(inspect.signature(wrapper).parameters) == list(
        inspect.signature(underlying["search_knowledge"]).parameters
    )


def test_both_tools_survive_the_scoping_wrapper():
    """The regression: one of the two was silently dropped by a name mismatch."""
    names = [
        tool.__name__
        for tool in _scoped_knowledge_tools(
            organization_id="org", db_session_maker=None, knowledge_base_ids=(GRANTED,)
        )
    ]
    assert sorted(names) == ["list_knowledge_bases", "search_knowledge"]


def test_a_renamed_upstream_tool_fails_loudly():
    """Silence is what let this ship; a future rename must not be silent again."""
    import app.services.projects.assistant as module

    async def list_knowledge_bases():
        return {}

    original = module.create_knowledge_tools if hasattr(module, "create_knowledge_tools") else None
    assert original is None  # imported inside the function, so patch the source module

    import app.services.composer.composer_knowledge_tools as upstream

    real = upstream.create_knowledge_tools
    upstream.create_knowledge_tools = lambda **kwargs: [list_knowledge_bases]
    try:
        with pytest.raises(RuntimeError, match="search_knowledge"):
            _scoped_knowledge_tools(
                organization_id="org", db_session_maker=None, knowledge_base_ids=(GRANTED,)
            )
    finally:
        upstream.create_knowledge_tools = real
