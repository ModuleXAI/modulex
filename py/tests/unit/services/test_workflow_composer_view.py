"""The model-facing workflow view and large-text virtualization (v2 phase 3).

Measured across all 211 production workflows: 295,371 tokens of raw document become 27,550 as
outlines (**-90.7%**) or 125,391 as full views (-57.5%). The largest real workflow goes from
13,794 tokens to 1,040 (**-92.5%**).

The property worth protecting is not the ratio, it is that **leaving a field alone costs nothing**.
Everything below either pins that or pins a case where being clever would corrupt an unread field.
"""
import pytest

from app.services.workflow_composer_view import (
    PREVIEW_MAX,
    TEXT_THRESHOLD,
    build_composer_view,
    build_node_view,
    build_outline,
    is_text_ref,
    make_text_ref,
    patch_text,
    read_text,
    search_text,
    virtualize,
    virtualize_config,
)


def _node(node_id, ntype="llm", config=None, **kw):
    return {"id": node_id, "type": ntype, "name": node_id, "config": config or {}, **kw}


def _edge(src, tgt, port="out"):
    return {"source_node_id": src, "target_node_id": tgt, "source_port": port, "target_port": "in"}


# --------------------------------------------------------------------------------------
# Threshold and reference shape
# --------------------------------------------------------------------------------------

def test_short_strings_are_left_alone():
    """Below the threshold a reference costs about as much as the content, so replacing it would
    spend tokens to hide nothing."""
    value = "x" * TEXT_THRESHOLD
    assert virtualize(value) == value


def test_strings_over_the_threshold_become_a_reference():
    ref = virtualize("x" * (TEXT_THRESHOLD + 1))
    assert is_text_ref(ref)
    assert ref["chars"] == TEXT_THRESHOLD + 1


def test_the_reference_carries_a_hash_size_and_first_line():
    value = "You are a senior estimator.\n" + "detail " * 200
    ref = make_text_ref(value)
    assert ref["$text"].startswith("sha256:")
    assert ref["chars"] == len(value)
    assert ref["lines"] == value.count("\n") + 1
    assert ref["preview"].startswith("You are a senior estimator.")


def test_the_preview_is_the_first_line_not_the_first_n_characters():
    """Prompts open with a role statement. Slicing blindly would cut mid-sentence and often land
    inside boilerplate on the second line."""
    ref = make_text_ref("Role: bid estimator\n" + "irrelevant " * 100)
    assert ref["preview"] == "Role: bid estimator"


def test_a_long_first_line_is_truncated_with_a_marker():
    ref = make_text_ref("z" * 500)
    assert len(ref["preview"]) <= PREVIEW_MAX
    assert ref["preview"].endswith("…")


def test_identical_text_hashes_identically():
    """This is what lets the model tell two nodes share a prompt without reading either."""
    big = "p" * 400
    assert make_text_ref(big)["$text"] == make_text_ref(big)["$text"]
    assert make_text_ref(big)["$text"] != make_text_ref("q" * 400)["$text"]


def test_nested_strings_are_virtualized_too():
    """Prompts are not always top-level — an agent's messages and a transformer's operations both
    nest them, and a top-level-only sweep would miss exactly the heaviest configs."""
    config = {"messages": [{"role": "system", "content": "s" * 400}], "model": "gpt-5.4"}
    out, count = virtualize_config(config)
    assert count == 1
    assert is_text_ref(out["messages"][0]["content"])
    assert out["model"] == "gpt-5.4"


def test_previews_compress_once_a_response_carries_many_references():
    """A per-field rule alone does not cover dozens of medium fields; without this, a wide request
    quietly becomes the thing this module exists to prevent."""
    nodes = [_node(f"n{i}", config={"system_prompt": f"Role {i}. " + "x" * 400}) for i in range(30)]
    view = build_composer_view(nodes, [])
    previews = [n["config"]["system_prompt"]["preview"] for n in view["nodes"]]
    assert max(len(p) for p in previews) < PREVIEW_MAX


# --------------------------------------------------------------------------------------
# Connections
# --------------------------------------------------------------------------------------

def test_a_single_plain_target_collapses_to_a_string():
    """The overwhelmingly common case. Wrapping it in an object would spend tokens saying nothing."""
    outline = build_outline([_node("a"), _node("b")], [_edge("a", "b")])
    assert outline["nodes"]["a"]["connects_to"] == "b"


def test_named_ports_stay_keyed_so_a_routing_node_reads_as_one():
    edges = [_edge("r", "s1", "route:support"), _edge("r", "s2", "route:sales")]
    outline = build_outline([_node("r", "llm_router"), _node("s1"), _node("s2")], edges)
    assert outline["nodes"]["r"]["connects_to"] == {"route:support": "s1", "route:sales": "s2"}


def test_two_edges_on_the_same_port_become_a_list():
    edges = [_edge("a", "b"), _edge("a", "c")]
    assert build_outline([_node("a")], edges)["nodes"]["a"]["connects_to"] == {"out": ["b", "c"]}


def test_a_terminal_node_has_no_connects_to_key_at_all():
    assert "connects_to" not in build_outline([_node("a")], [])["nodes"]["a"]


# --------------------------------------------------------------------------------------
# What the view drops
# --------------------------------------------------------------------------------------

def test_the_outline_carries_no_config():
    outline = build_outline([_node("a", config={"system_prompt": "x" * 900})], [])
    assert "config" not in outline["nodes"]["a"]


def test_geometry_and_defaults_never_reach_the_model():
    node = _node("a", position_x=100, position_y=200, port_orientation="horizontal",
                 render_height=140, enabled=True)
    view, _ = build_node_view(node, [])
    assert set(view) <= {"id", "type", "name", "description", "config", "connects_to"}


def test_a_disabled_node_says_so_because_that_is_not_the_default():
    view, _ = build_node_view(_node("a", enabled=False), [])
    assert view["enabled"] is False


def test_requesting_a_missing_node_reports_it_rather_than_silently_returning_less():
    view = build_composer_view([_node("a")], [], node_ids=["a", "ghost"])
    assert view["not_found"] == ["ghost"]


# --------------------------------------------------------------------------------------
# Reaching the hidden text
# --------------------------------------------------------------------------------------

_CFG = {"system_prompt": "line one\nline two\nline three\nline four"}


def test_reading_without_a_window_returns_the_whole_field():
    assert read_text(_CFG, "system_prompt")["text"] == _CFG["system_prompt"]


def test_line_offsets_are_one_based_to_match_every_error_message():
    """A model just told 'line 412' has to be able to use that number directly."""
    out = read_text(_CFG, "system_prompt", offset=2, limit=2)
    assert out["text"] == "line two\nline three"
    assert out["offset"] == 2


def test_search_returns_line_numbers_usable_by_read():
    """Discovery and retrieval share one coordinate system, so a match can be fed straight back."""
    hit = search_text(_CFG, "system_prompt", "three")["matches"][0]
    assert read_text(_CFG, "system_prompt", offset=hit["line"], limit=1)["text"] == "line three"


def test_a_nested_field_path_resolves():
    cfg = {"messages": [{"content": "deep value"}]}
    assert read_text(cfg, "messages.0.content")["text"] == "deep value"


def test_a_missing_field_is_an_error_not_an_empty_result():
    assert "error" in read_text(_CFG, "nope")
    assert "error" in search_text(_CFG, "nope", "x")
    assert "error" in patch_text(_CFG, "nope", "a", "b")


# --------------------------------------------------------------------------------------
# Patching — where being permissive would corrupt something nobody can see
# --------------------------------------------------------------------------------------

def test_patching_replaces_only_the_named_text():
    out = patch_text(_CFG, "system_prompt", "line two", "LINE 2")
    assert out["text"] == "line one\nLINE 2\nline three\nline four"


def test_an_ambiguous_patch_is_refused_rather_than_applied_first_wins():
    """MUTATION: replace the first occurrence anyway.

    The model cannot see the whole field, so it cannot know which occurrence it would hit. A silent
    wrong edit inside an unread 50,000-token prompt is close to undetectable — refusing costs one
    turn, guessing costs correctness.
    """
    cfg = {"p": "repeat\nrepeat\nrepeat"}
    out = patch_text(cfg, "p", "repeat", "changed")
    assert "error" in out and "3 times" in out["error"]


def test_a_patch_that_matches_nothing_is_refused():
    assert "error" in patch_text(_CFG, "system_prompt", "absent", "x")


def test_patch_reports_the_size_change_so_the_caller_can_see_the_effect():
    out = patch_text(_CFG, "system_prompt", "line two", "two")
    assert out["chars_after"] == out["chars_before"] - len("line two") + len("two")
