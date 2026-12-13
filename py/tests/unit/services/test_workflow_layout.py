"""Layout engine (v2 phase 5).

The bar is the failure the current implementation has: `composer_tools.auto_layout_workflow`
places nodes at `x = depth * 300` and centres each depth around `y = 0` with a fixed step, so it
ignores node width AND node height. Every geometric test below is written so that reverting to a
fixed step fails it.
"""
import pytest

from app.services.workflow_layout import (
    layout_full,
    layout_impact,
    layout_incremental,
)
from app.services.workflow_layout_geometry import (
    LAYER_SPACING_X,
    NODE_SPACING_Y,
    NODE_WIDTH,
    PORT_BRANCH_ROW_STEP,
    PORT_BRANCH_START_Y,
    PORT_DEFAULT_Y,
    source_port_offset,
)


def _n(node_id, ntype="llm", height=None, x=None, y=None, **kw):
    return {
        "id": node_id,
        "type": ntype,
        "render_height": height,
        "position_x": x,
        "position_y": y,
        "config": {},
        **kw,
    }


def _e(src, tgt, port="out"):
    return {"source_node_id": src, "target_node_id": tgt, "source_port": port, "target_port": "in"}


def _boxes(nodes, positions):
    heights = {n["id"]: (n.get("render_height") or 100) for n in nodes}
    return {
        nid: (p["x"], p["y"], p["x"] + NODE_WIDTH, p["y"] + heights[nid])
        for nid, p in positions.items()
    }


def _overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


# --------------------------------------------------------------------------------------
# The bug the current implementation has
# --------------------------------------------------------------------------------------

def test_tall_siblings_do_not_overlap():
    """The known overlap bug. A fixed vertical step places two 400px nodes 150px apart."""
    nodes = [_n("root"), _n("tall1", height=400), _n("tall2", height=400)]
    edges = [_e("root", "tall1"), _e("root", "tall2")]
    boxes = _boxes(nodes, layout_full(nodes, edges))
    assert not _overlap(boxes["tall1"], boxes["tall2"])


def test_a_wide_column_pushes_the_next_column_clear():
    """MUTATION: use a fixed x step instead of cumulative layer widths.

    Then a column containing anything wider than the step overlaps the next one.
    """
    nodes = [_n("a"), _n("b"), _n("c")]
    positions = layout_full(nodes, [_e("a", "b"), _e("b", "c")])
    assert positions["b"]["x"] >= positions["a"]["x"] + NODE_WIDTH + LAYER_SPACING_X
    assert positions["c"]["x"] >= positions["b"]["x"] + NODE_WIDTH + LAYER_SPACING_X


def test_no_two_nodes_overlap_in_a_mixed_height_diamond():
    nodes = [_n("s"), _n("l", height=320), _n("r", height=120), _n("m", height=200)]
    edges = [_e("s", "l"), _e("s", "r"), _e("l", "m"), _e("r", "m")]
    boxes = _boxes(nodes, layout_full(nodes, edges))
    ids = list(boxes)
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            assert not _overlap(boxes[ids[i]], boxes[ids[j]]), f"{ids[i]} overlaps {ids[j]}"


# --------------------------------------------------------------------------------------
# Port-aware alignment — what a generic layout cannot do
# --------------------------------------------------------------------------------------

def test_a_plain_successor_aligns_its_input_to_the_source_port():
    nodes = [_n("a"), _n("b")]
    p = layout_full(nodes, [_e("a", "b")])
    # source port at a.y + PORT_DEFAULT_Y, target input at b.y + PORT_DEFAULT_Y -> same row.
    assert p["b"]["y"] == p["a"]["y"]


def test_branch_rows_step_down_the_source_node():
    """Each branch leaves at its own row, so its target should start lower than the previous one."""
    nodes = [_n("r", "if_else"), _n("t0"), _n("t1")]
    edges = [_e("r", "t0", "branch-0"), _e("r", "t1", "branch-1")]
    p = layout_full(nodes, edges)
    assert p["t1"]["y"] > p["t0"]["y"]


def test_branch_port_offsets_follow_the_declared_row_step():
    assert source_port_offset("branch-0", 100, 0) == PORT_BRANCH_START_Y
    assert source_port_offset("branch-1", 100, 1) == PORT_BRANCH_START_Y + PORT_BRANCH_ROW_STEP


def test_the_error_port_tracks_the_height_the_layout_is_actually_using():
    """It is measured from the bottom, so a stale height would put the error branch off its port."""
    assert source_port_offset("error", 400) > source_port_offset("error", 100)


def test_a_join_takes_the_lowest_incoming_port_not_the_highest():
    """MUTATION: pick the highest incoming port.

    Then a merge is dragged up through the lower branch it is supposed to sit under, and the two
    edges cross.
    """
    nodes = [_n("r", "if_else"), _n("hi"), _n("lo", height=300), _n("join")]
    edges = [
        _e("r", "hi", "branch-0"),
        _e("r", "lo", "branch-1"),
        _e("hi", "join"),
        _e("lo", "join"),
    ]
    p = layout_full(nodes, edges)
    assert p["join"]["y"] >= p["lo"]["y"]


# --------------------------------------------------------------------------------------
# It must always produce a canvas
# --------------------------------------------------------------------------------------

def test_a_cycle_still_produces_positions():
    """A layout that raises is worse than one that is imperfect: the user loses the ability to SEE
    the malformed graph they need to fix."""
    nodes = [_n("a"), _n("b")]
    p = layout_full(nodes, [_e("a", "b"), _e("b", "a")])
    assert set(p) == {"a", "b"}


def test_an_isolated_node_is_still_placed():
    p = layout_full([_n("a"), _n("lonely")], [])
    assert "lonely" in p


def test_notes_keep_their_position_and_do_not_rank_the_graph():
    """An annotation is not a dependency. Letting it into layering would let a note push real
    nodes around."""
    nodes = [_n("a"), _n("note1", "note", x=999, y=999)]
    p = layout_full(nodes, [])
    assert p["note1"] == {"x": 999, "y": 999}


@pytest.mark.parametrize("nodes,edges", [([], []), ([_n("a")], [])])
def test_degenerate_graphs_do_not_raise(nodes, edges):
    layout_full(nodes, edges)


# --------------------------------------------------------------------------------------
# Incremental
# --------------------------------------------------------------------------------------

def test_a_new_node_at_the_origin_needs_placement():
    before = [_n("a", x=100, y=100)]
    after = before + [_n("new", x=0, y=0)]
    impact = layout_impact(before, [], after, [_e("a", "new")])
    assert "new" in impact["place"]


def test_an_existing_node_at_the_origin_is_left_alone():
    """MUTATION: treat (0,0) as unplaced for existing nodes too.

    Then a node the user deliberately put at the canvas origin is relocated on every edit — a bug
    nobody reports, because it just looks like the canvas being unhelpful.
    """
    before = [_n("a", x=0, y=0)]
    after = [_n("a", x=0, y=0), _n("b", x=50, y=50)]
    assert "a" not in layout_impact(before, [], after, [])["place"]


def test_a_new_edge_into_an_anchored_node_shifts_from_the_source_instead_of_moving_it():
    before = [_n("a", x=100, y=100), _n("b", x=500, y=100)]
    impact = layout_impact(before, [], before, [_e("a", "b")])
    assert impact["shift_from"] == {"a"}
    assert "b" not in impact["place"]


def test_incremental_moves_only_what_the_edit_disturbed():
    nodes = [_n("a", x=100, y=100), _n("b", x=500, y=100), _n("new", x=0, y=0)]
    edges = [_e("a", "b"), _e("b", "new")]
    moved = layout_incremental(nodes, edges, {"place": {"new"}})
    assert set(moved) >= {"new"}
    assert "a" not in moved


def test_incremental_places_the_new_node_near_the_existing_canvas_not_at_the_ideal_origin():
    """The anchor translation. Without it, a node added to a canvas the user dragged far from the
    origin would appear hundreds of pixels away from its neighbours."""
    nodes = [_n("a", x=2000, y=1500), _n("new", x=0, y=0)]
    moved = layout_incremental(nodes, [_e("a", "new")], {"place": {"new"}})
    assert abs(moved["new"]["x"] - 2000) < 1000
    assert abs(moved["new"]["y"] - 1500) < 1000


def test_nothing_to_place_is_a_no_op():
    nodes = [_n("a", x=1, y=1)]
    assert layout_incremental(nodes, [], {"place": set()}) == {}


# --- container members are narrower ------------------------------------------

# A node inside a container is drawn compact — same style, fewer rows — because a full-width box
# does not fit a body alongside its siblings and its padding. The engine has to agree, or it sizes
# every container for boxes that were never that wide and reserves space nothing occupies.

def test_a_container_member_defaults_to_the_compact_width():
    from app.services.workflow_layout import _width_of
    from app.services.workflow_layout_geometry import MEMBER_NODE_WIDTH

    assert _width_of(_n("a", parent_id="P")) == MEMBER_NODE_WIDTH
    assert _width_of(_n("a")) == NODE_WIDTH
    assert MEMBER_NODE_WIDTH < NODE_WIDTH


def test_a_measured_width_beats_the_default_either_way():
    """The default only places a node the browser has not drawn yet. Once it has, the measurement
    is the truth — and for a workflow the composer is building live, every node starts unmeasured
    and becomes measured a moment later."""
    from app.services.workflow_layout import _width_of

    assert _width_of(_n("a", parent_id="P", measured_width=300)) == 300
    assert _width_of(_n("a", measured_width=140)) == 140


def test_a_nonsense_measurement_cannot_collapse_a_node():
    from app.services.workflow_layout import _width_of
    from app.services.workflow_layout_geometry import NODE_MIN_WIDTH

    assert _width_of(_n("a", measured_width=1)) == NODE_MIN_WIDTH


def test_a_container_is_not_sized_for_boxes_wider_than_its_members():
    """The point of the whole change: with members assumed full-width, a body reserves horizontal
    space nothing in it occupies, which is what made a parallel look like its contents did not
    fit."""
    from app.services.workflow_layout import layout_with_sizes

    nodes = [
        _n("P", "parallel"),
        _n("x", parent_id="P"),
        _n("y", parent_id="P"),
    ]
    edges = [_e("x", "y")]
    _positions, sizes = layout_with_sizes(nodes, edges)

    compact_width = sizes["P"]["width"]

    wide = [dict(n, measured_width=NODE_WIDTH) if n.get("parent_id") else n for n in nodes]
    _p2, sizes_wide = layout_with_sizes(wide, edges)

    assert compact_width < sizes_wide["P"]["width"]


def test_a_container_member_is_estimated_as_the_compact_card_it_will_be():
    """Estimating a member from its config counts rows the canvas never draws, which spaces
    members hundreds of pixels apart and makes the container tall enough for a node nobody
    rendered. Observed: three members landed at y=50/370/690 needing a 980px box."""
    from app.services.workflow_layout import _height_of

    config = {"prompt": "x", "system_prompt": "y", "llm": {"model_id": "m"}}
    member = _n("a", parent_id="P", **{"config": config})
    plain = _n("b", **{"config": config})

    assert _height_of(member) < _height_of(plain)


def test_a_measured_member_height_still_wins():
    """Once the browser has drawn the compact card, its real height is the truth — the estimate
    only ever covers the moment before that."""
    from app.services.workflow_layout import _height_of

    assert _height_of(_n("a", parent_id="P", height=260, **{"config": {}})) == 260


def test_compact_members_make_a_shorter_container():
    from app.services.workflow_layout import layout_with_sizes

    config = {"prompt": "x", "system_prompt": "y", "llm": {"model_id": "m"}}
    nodes = [_n("P", "parallel")] + [
        _n(i, parent_id="P", **{"config": config}) for i in ("x", "y", "z")
    ]
    _pos, sizes = layout_with_sizes(nodes, [])
    compact_height = sizes["P"]["height"]

    measured_full = [
        dict(n, measured_height=195) if n.get("parent_id") else n for n in nodes
    ]
    _p2, sizes_full = layout_with_sizes(measured_full, [])

    assert compact_height < sizes_full["P"]["height"]


# --- vertical ports ----------------------------------------------------------

# A vertical node's ports sit on its TOP and BOTTOM edges, so their offset runs along the WIDTH.
# The geometry only ever had a horizontal answer, so the canvas applied that answer to the other
# axis: a lone input landed 20px from the left corner instead of centred, and a branch port was
# placed at an x derived from the node's HEIGHT.

def test_a_vertical_input_sits_in_the_middle_of_the_top_edge():
    from app.services.workflow_layout_geometry import target_port_offset

    assert target_port_offset(orientation="vertical") == NODE_WIDTH // 2
    # The horizontal answer is unchanged — it is a different edge, not a different node.
    assert target_port_offset() == PORT_DEFAULT_Y


def test_a_lone_vertical_output_is_centred_too():
    assert source_port_offset("out", 200, orientation="vertical") == NODE_WIDTH // 2


def test_several_vertical_ports_spread_evenly_and_stay_centred_as_a_group():
    """Even spacing rather than a fixed start plus a step: it centres the group for free, and the
    single-port case — almost every node — falls out of the same formula."""
    xs = [
        source_port_offset(f"branch-{i}", 200, i, orientation="vertical", port_count=3)
        for i in range(3)
    ]

    assert xs == sorted(xs), "ports must read left-to-right in declaration order"
    assert xs[1] == NODE_WIDTH // 2, "the middle port of three is the centre"
    assert xs[0] + xs[2] == NODE_WIDTH, "symmetric about the centre"


def test_a_vertical_port_never_depends_on_the_nodes_height():
    """The bug in one line: an x computed from the height. Two nodes of different heights must put
    the same port at the same x."""
    assert source_port_offset("out", 100, orientation="vertical") == source_port_offset(
        "out", 340, orientation="vertical"
    )


def test_the_horizontal_geometry_is_untouched():
    """Every existing node is horizontal, so this change has to be invisible to them."""
    assert source_port_offset("out", 200) == PORT_DEFAULT_Y
    assert source_port_offset("branch-1", 200, 1) == PORT_BRANCH_START_Y + PORT_BRANCH_ROW_STEP
    assert source_port_offset("error", 200) == 200 - 17
