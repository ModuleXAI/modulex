"""Canvas geometry shared by the layout engine and the renderer.

Architecture v2 phase 5. A layout looks right for exactly one reason: the algorithm that computes
coordinates and the component that draws them agree on the same numbers. These constants are that
agreement, so the frontend mirrors this file rather than keeping its own copy — two copies drift,
and the symptom of drift is edges that arrive slightly off their ports, which reads as sloppiness
rather than as a bug anyone goes looking for.

The current implementation (`composer_tools.auto_layout_workflow`) has none of this: it places
nodes at `x = depth * 300` and centres each depth around `y = 0` with a fixed step, so it **ignores
node width** (a wide node overlaps the next column) and **ignores node height** (a tall node
overlaps its sibling — the known overlap bug), and it has no idea where a port sits.
"""
from __future__ import annotations

# --- Node box -------------------------------------------------------------------------
NODE_WIDTH = 250
# A node inside a container is drawn compact — same style, fewer rows — because a full-width box
# does not fit a body alongside its siblings and its padding. Only a FALLBACK: a measured width
# always wins, and this is what places a node the browser has not drawn yet, which for a
# composer-built workflow is every node at the moment it appears.
MEMBER_NODE_WIDTH = 180
NODE_MIN_HEIGHT = 100
NODE_MIN_WIDTH = 120
NODE_HEADER_HEIGHT = 40
NODE_ROW_HEIGHT = 29

# --- Ports ----------------------------------------------------------------------------
# Where a port sits on its node, in pixels from the node's top (except the error port, which is
# measured from the bottom because it must stay pinned there as the node grows).
PORT_DEFAULT_Y = 20
PORT_ERROR_FROM_BOTTOM = 17
PORT_BRANCH_START_Y = 59
PORT_BRANCH_ROW_STEP = 28
PORT_SUBFLOW_START_Y = 80

# --- Containers (loop bodies) ----------------------------------------------------------
CONTAINER_HEADER_HEIGHT = 50
CONTAINER_MIN_WIDTH = 400
CONTAINER_MIN_HEIGHT = 200
CONTAINER_PADDING_X = 180
CONTAINER_PADDING_Y = 100
# Extra room after a container so edges leaving it can route without crossing its siblings.
CONTAINER_CLEARANCE_Y = 120

# --- Spacing --------------------------------------------------------------------------
LAYER_SPACING_X = 180
NODE_SPACING_Y = 80
ROOT_PADDING_X = 150
ROOT_PADDING_Y = 150
OVERLAP_MARGIN = 30
MAX_OVERLAP_PASSES = 20

# --- Height estimation for a node that has never been rendered ------------------------
# A new node has no measured height, and waiting for the browser before it can be placed would
# make the composer's progressive build impossible.
EST_ROW_HEIGHT = 45
EST_BOTTOM_PADDING = 20
# Ceiling so a type that declares many conditionally-visible fields is not treated as a wall.
EST_MAX_HEIGHT = 350

# Node types excluded from graph ranking: an annotation is not an executable dependency, so it must
# not push the graph around. It is only moved when something else would land on top of it.
NON_GRAPH_NODE_TYPES = frozenset({"note"})

# Node types that hold children in their own coordinate space (phase 4).
CONTAINER_NODE_TYPES = frozenset({"loop"})


def estimate_height(visible_rows: int) -> int:
    """Deterministic height for a node with no measurement, from its visible row count."""
    raw = NODE_HEADER_HEIGHT + visible_rows * EST_ROW_HEIGHT + EST_BOTTOM_PADDING
    return max(NODE_MIN_HEIGHT, min(raw, EST_MAX_HEIGHT))


def spread_offset(index: int, count: int, extent: int) -> int:
    """Position of one port among `count` evenly spread along an edge of length `extent`.

    Even spacing rather than a fixed start plus a step, because it centres the group for free —
    and a single port, which is almost every node, lands exactly in the middle. That is the case
    that looked wrong: a lone input on a vertical node sat 20px from the left corner, because the
    only offset available was the horizontal one and 20px from the TOP is where an input belongs
    when the ports are on the side.
    """
    return int(round(extent * (index + 1) / (count + 1)))


def source_port_offset(
    port: str,
    node_height: int,
    branch_index: int = 0,
    *,
    orientation: str = "horizontal",
    node_width: int = NODE_WIDTH,
    port_count: int = 1,
) -> int:
    """Where an OUTGOING edge leaves its source node, as an offset ALONG the edge it sits on.

    Horizontal ports live on the node's right edge, so the offset runs from its TOP. Vertical ports
    live on the bottom edge, so it runs from its LEFT — a different axis, not a different number,
    which is why reusing the horizontal answer put every vertical port in the wrong place.

    This is what makes branch and error edges look intentional rather than merely connected: the
    layout places a target so its input lands on the actual pixel the edge departs from, which a
    generic centre-to-centre layout cannot do because it does not know a port exists.
    """
    if orientation == "vertical":
        # Along the bottom edge. Order is the same order the ports are declared in, so a branch
        # node reads left-to-right the way its rows read top-to-bottom.
        return spread_offset(branch_index, port_count, node_width)
    if port == "error":
        # Measured from the bottom, so it must follow the height the layout is actually using —
        # reading a stale stored height would put the error branch above or below its real port.
        return max(0, node_height - PORT_ERROR_FROM_BOTTOM)
    if port == "body":
        return PORT_SUBFLOW_START_Y
    if port in ("out", "exit", "in"):
        return PORT_DEFAULT_Y
    # Everything else is a branch/route row: branch-N, branch:key, route:key, default.
    return PORT_BRANCH_START_Y + branch_index * PORT_BRANCH_ROW_STEP


def target_port_offset(
    port: str = "in",
    *,
    orientation: str = "horizontal",
    node_width: int = NODE_WIDTH,
) -> int:
    """Where an INCOMING edge arrives, as an offset along the edge it sits on.

    A node has one input, so vertical means dead centre of the top edge. Kept as a function
    because a future multi-input node should not require touching every call site.
    """
    if orientation == "vertical":
        return spread_offset(0, 1, node_width)
    return PORT_DEFAULT_Y
