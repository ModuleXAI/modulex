"""Layout engine: assign canvas coordinates to a workflow graph.

Architecture v2 phase 5. Two modes:

  - **full** — the user asked for the whole graph to be reorganised.
  - **incremental** — the composer edited something. Existing nodes are anchors; only what the
    edit actually affected moves. A full relayout after every AI edit would destroy a canvas the
    user has arranged, and it would also make the build un-animatable: when every node jumps, there
    is no meaningful delta to tween.

The quality of the output comes from three things a generic graph layout cannot know:

  1. **Cumulative layer widths** decide X, so a wide node stops overlapping the next column.
  2. **Actual port offsets** decide Y: a target is placed so its input lands on the pixel the edge
     departs from, which is why branch and error edges read as intentional.
  3. **Overlaps are resolved per layer BEFORE the next layer is placed**, so successors derive Y
     from resolved positions and each branch keeps a stable row instead of re-breaking ties.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from app.services.workflow_graph_projection import START_NODE_ID
from app.services.workflow_layout_geometry import (
    CONTAINER_HEADER_HEIGHT,
    CONTAINER_MIN_HEIGHT,
    CONTAINER_MIN_WIDTH,
    CONTAINER_PADDING_X,
    CONTAINER_PADDING_Y,
    LAYER_SPACING_X,
    MAX_OVERLAP_PASSES,
    NODE_MIN_HEIGHT,
    NODE_SPACING_Y,
    MEMBER_NODE_WIDTH,
    NODE_MIN_WIDTH,
    NODE_WIDTH,
    NON_GRAPH_NODE_TYPES,
    ROOT_PADDING_X,
    ROOT_PADDING_Y,
    estimate_height,
    source_port_offset,
    target_port_offset,
)

_BRANCH_INDEX = re.compile(r"^branch-(\d+)$")


class _Node:
    __slots__ = ("id", "type", "width", "height", "layer", "x", "y", "incoming", "outgoing")

    def __init__(self, row: Dict[str, Any]):
        self.id = row["id"]
        self.type = row.get("type") or ""
        self.width = _width_of(row)
        self.height = _height_of(row)
        self.layer = 0
        self.x = float(row.get("position_x") or 0)
        self.y = float(row.get("position_y") or 0)
        self.incoming: Set[str] = set()
        self.outgoing: Set[str] = set()


def _height_of(row: Dict[str, Any]) -> int:
    """Measured height wins, then persisted, then a deterministic estimate.

    The estimate exists so a node that has never been rendered can still be placed — otherwise the
    composer could not position anything until the browser had drawn it, and the progressive build
    would collapse into one jump at the end.
    """
    measured = row.get("measured_height") or row.get("render_height")
    if measured:
        return max(NODE_MIN_HEIGHT, int(measured))
    if row.get("parent_id"):
        # A node inside a container is drawn compact: badge, name, handles — and none of its
        # config rows. Estimating it from its config counts rows the canvas will not draw, which
        # spaces members hundreds of pixels apart and makes the container tall enough to hold a
        # node nobody rendered. Zero rows is not a special case here, it is the truth about what
        # a compact card shows, so the ordinary estimator gives the right answer.
        return estimate_height(0)
    config = row.get("config") or {}
    visible_rows = len([k for k, v in config.items() if v not in (None, "", [], {})])
    return estimate_height(visible_rows)


def _width_of(row: Dict[str, Any]) -> int:
    """Measured width wins, then the default for where the node sits.

    Mirrors `_height_of`, and for the same reason: a node inside a container is drawn compact, so
    assuming the full width sizes its container for boxes that were never that wide. The fallback
    is only consulted before the browser has measured anything — which, for a workflow the composer
    is building in front of the user, is every node at the moment it first appears.
    """
    measured = row.get("measured_width") or row.get("render_width")
    if measured:
        return max(NODE_MIN_WIDTH, int(measured))
    return MEMBER_NODE_WIDTH if row.get("parent_id") else NODE_WIDTH


def _port_indices(edges: Iterable[Dict[str, Any]]) -> Dict[Tuple[str, str], int]:
    """Row position of each named port, per node.

    `branch-N` carries its index; other named ports (`branch:key`, `route:key`) do not, so they take
    first-seen order — which is the order the stored config declares them in, because the projection
    walks the document's edges. `default` is forced last: it is the fall-through and belongs under
    every real branch.
    """
    ordered: Dict[str, List[str]] = defaultdict(list)
    for edge in edges:
        port = edge.get("source_port") or "out"
        if port in ("out", "error", "body", "exit"):
            continue
        seen = ordered[edge["source_node_id"]]
        if port not in seen:
            seen.append(port)

    indices: Dict[Tuple[str, str], int] = {}
    for node_id, ports in ordered.items():
        explicit = sorted(
            (p for p in ports if _BRANCH_INDEX.match(p)),
            key=lambda p: int(_BRANCH_INDEX.match(p).group(1)),
        )
        implicit = [p for p in ports if not _BRANCH_INDEX.match(p) and p != "default"]
        tail = [p for p in ports if p == "default"]
        for index, port in enumerate(explicit + implicit + tail):
            indices[(node_id, port)] = index
    return indices


def _build(
    nodes: List[Dict[str, Any]],
    edges: List[Dict[str, Any]],
    sizes: Optional[Dict[str, Tuple[int, int]]] = None,
) -> Tuple[Dict[str, _Node], List[Dict[str, Any]]]:
    graph = {
        row["id"]: _Node(row) for row in nodes if (row.get("type") or "") not in NON_GRAPH_NODE_TYPES
    }
    # A container is as big as the body it holds. Without this the outer layout would treat it as
    # an ordinary 250×N box and place the next column straight through its body.
    for node_id, (width, height) in (sizes or {}).items():
        node = graph.get(node_id)
        if node is not None:
            node.width, node.height = width, height
    live = []
    for edge in edges:
        src, tgt = edge["source_node_id"], edge["target_node_id"]
        if tgt not in graph:
            continue
        if src in graph:
            graph[src].outgoing.add(tgt)
            graph[tgt].incoming.add(src)
        elif src == START_NODE_ID:
            # The virtual entry point is not a node, so a node fed only by it is a root.
            pass
        else:
            continue
        live.append(edge)
    return graph, live


def assign_layers(graph: Dict[str, _Node]) -> None:
    """Topological layering. A node's layer is one past its deepest predecessor.

    Two deliberate fallbacks keep this from ever refusing to produce a canvas: a cyclic graph with
    no root takes an arbitrary starter, and anything the traversal cannot reach lands in layer 0.
    A layout that raises is worse than a layout that is merely imperfect — the user loses the
    ability to SEE the malformed graph they need to fix.
    """
    starters = [n for n in graph.values() if not n.incoming]
    if not starters and graph:
        starters = [next(iter(graph.values()))]

    in_degree = {n.id: len(n.incoming) for n in graph.values()}
    queue = [n.id for n in starters]
    processed: Set[str] = set()

    while queue:
        node_id = queue.pop(0)
        node = graph[node_id]
        processed.add(node_id)
        if node.incoming:
            node.layer = max(graph[p].layer for p in node.incoming if p in graph) + 1
        for target in node.outgoing:
            in_degree[target] -= 1
            if in_degree[target] == 0 and target not in processed:
                queue.append(target)

    for node in graph.values():
        if node.id not in processed:
            node.layer = 0


def _resolve_layer_overlaps(layer_nodes: List[_Node]) -> None:
    """Push lower nodes down until nothing in this layer overlaps.

    Run before the NEXT layer is placed, so successors align against final positions. Doing it
    after everything would let a branch drift row by row down the graph.
    """
    for i in range(len(layer_nodes) - 1):
        upper, lower = layer_nodes[i], layer_nodes[i + 1]
        required = upper.y + upper.height + NODE_SPACING_Y
        if lower.y < required:
            lower.y = required


def calculate_positions(graph: Dict[str, _Node], edges: List[Dict[str, Any]]) -> None:
    by_layer: Dict[int, List[_Node]] = defaultdict(list)
    for node in graph.values():
        by_layer[node.layer].append(node)

    # X from cumulative maximum widths, not from a fixed step — this is what stops a wide node
    # overlapping the next column.
    layer_x: Dict[int, float] = {}
    cursor = float(ROOT_PADDING_X)
    for layer in sorted(by_layer):
        layer_x[layer] = cursor
        cursor += max(n.width for n in by_layer[layer]) + LAYER_SPACING_X

    incoming: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for edge in edges:
        incoming[edge["target_node_id"]].append(edge)
    port_index = _port_indices(edges)

    for layer in sorted(by_layer):
        nodes_here = by_layer[layer]
        x = layer_x[layer]

        if layer == 0:
            # More branches first: a starter that fans out needs room beneath it.
            nodes_here.sort(key=lambda n: (-len(n.outgoing), n.id))
            y = float(ROOT_PADDING_Y)
            for node in nodes_here:
                node.x, node.y = x, y
                y += node.height + NODE_SPACING_Y
            continue

        for node in nodes_here:
            best = None
            for edge in incoming[node.id]:
                predecessor = graph.get(edge["source_node_id"])
                if predecessor is None:
                    continue
                port = edge.get("source_port") or "out"
                offset = source_port_offset(
                    port, predecessor.height, port_index.get((predecessor.id, port), 0)
                )
                candidate = predecessor.y + offset
                # LOWEST incoming port, not highest: it gives a join downward room and stops an
                # upper branch dragging a merge up through a lower one.
                if best is None or candidate > best:
                    best = candidate
            if best is None:
                best = ROOT_PADDING_Y + target_port_offset()
            node.x = x
            node.y = best - target_port_offset()

        nodes_here.sort(key=lambda n: n.y)
        _resolve_layer_overlaps(nodes_here)


def _normalise(graph: Dict[str, _Node]) -> None:
    if not graph:
        return
    min_x = min(n.x for n in graph.values())
    min_y = min(n.y for n in graph.values())
    dx, dy = ROOT_PADDING_X - min_x, ROOT_PADDING_Y - min_y
    for node in graph.values():
        node.x += dx
        node.y += dy


def layout_full(
    nodes: List[Dict[str, Any]], edges: List[Dict[str, Any]]
) -> Dict[str, Dict[str, int]]:
    """Reorganise the entire graph. Returns ``{node_id: {"x": .., "y": ..}}``.

    Nodes excluded from graph ranking (notes) keep their current position — an annotation is not a
    dependency and must not be dragged around by a relayout it had no part in.

    Containers are laid out as ONE box at the outer level and their bodies laid out separately in
    the container's own coordinate space, which is how the renderer nests them. Doing it in one
    pass instead would let a body node take a layer from the outer graph and drift outside the box
    that is supposed to hold it.
    """
    return layout_with_sizes(nodes, edges)[0]


def layout_with_sizes(
    nodes: List[Dict[str, Any]], edges: List[Dict[str, Any]]
) -> Tuple[Dict[str, Dict[str, int]], Dict[str, Dict[str, int]]]:
    """``layout_full`` plus the box each container needs to hold its body.

    Split out because the renderer cannot derive the size itself: a container's height depends on
    where the layout decided to put its members, so measuring it in the browser after the fact
    would produce one frame of a container smaller than its contents.
    """
    members_by_parent: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    outer: List[Dict[str, Any]] = []
    for row in nodes:
        parent = row.get("parent_id")
        if parent and parent != row["id"]:
            members_by_parent[parent].append(row)
        else:
            outer.append(row)

    result: Dict[str, Dict[str, int]] = {}
    sizes: Dict[str, Tuple[int, int]] = {}
    for container_id, members in members_by_parent.items():
        inner, size = _layout_body(container_id, members, edges)
        result.update(inner)
        sizes[container_id] = size

    graph, live_edges = _build(outer, edges, sizes)
    if graph:
        assign_layers(graph)
        calculate_positions(graph, live_edges)
        _normalise(graph)
        result.update({n.id: {"x": int(round(n.x)), "y": int(round(n.y))} for n in graph.values()})

    for row in nodes:
        if row["id"] not in result:
            result[row["id"]] = {
                "x": int(row.get("position_x") or 0),
                "y": int(row.get("position_y") or 0),
            }
    return result, {cid: {"width": w, "height": h} for cid, (w, h) in sizes.items()}


def _layout_body(
    container_id: str, members: List[Dict[str, Any]], edges: List[Dict[str, Any]]
) -> Tuple[Dict[str, Dict[str, int]], Tuple[int, int]]:
    """Lay a container's body out in the container's own frame, and measure the box it needs.

    Only edges BETWEEN members are used. An edge leaving the body says nothing about where a node
    belongs inside it, and feeding it in would rank an outside node into the body's layers.
    """
    member_ids = {m["id"] for m in members}
    inner_edges = [
        e
        for e in edges
        if e["source_node_id"] in member_ids and e["target_node_id"] in member_ids
    ]
    graph, live = _build(members, inner_edges)
    if not graph:
        return {}, (CONTAINER_MIN_WIDTH, CONTAINER_MIN_HEIGHT)

    assign_layers(graph)
    calculate_positions(graph, live)

    # Origin at the header, so the body starts below the container's title bar rather than under
    # it. Normalising to ROOT_PADDING would push every body down by the canvas margin instead.
    min_x = min(n.x for n in graph.values())
    min_y = min(n.y for n in graph.values())
    dx = CONTAINER_PADDING_X / 2 - min_x
    dy = CONTAINER_HEADER_HEIGHT - min_y
    placed = {}
    for node in graph.values():
        node.x += dx
        node.y += dy
        placed[node.id] = {"x": int(round(node.x)), "y": int(round(node.y))}

    width = max(
        CONTAINER_MIN_WIDTH,
        int(max(n.x + n.width for n in graph.values()) + CONTAINER_PADDING_X / 2),
    )
    height = max(
        CONTAINER_MIN_HEIGHT,
        int(max(n.y + n.height for n in graph.values()) + CONTAINER_PADDING_Y / 2),
    )
    return placed, (width, height)


# --------------------------------------------------------------------------------------
# Incremental
# --------------------------------------------------------------------------------------

def layout_impact(
    before_nodes: List[Dict[str, Any]],
    before_edges: List[Dict[str, Any]],
    after_nodes: List[Dict[str, Any]],
    after_edges: List[Dict[str, Any]],
) -> Dict[str, Set[str]]:
    """What an edit actually disturbed.

    Three sets, because not every change is a request to move something:

      place       needs a position (new, missing/invalid coordinates, or reparented)
      resize      keeps its position but may push neighbours
      shift_from  source of a new edge; may push frozen successors without relocating them

    ``(0, 0)`` counts as "needs placement" only for a NEW node. For an existing one it is a
    position the user may have chosen deliberately, and repeatedly relocating it would be the kind
    of bug nobody reports because it looks like the canvas being unhelpful.
    """
    before_by_id = {n["id"]: n for n in before_nodes}
    after_by_id = {n["id"]: n for n in after_nodes}

    place: Set[str] = set()
    resize: Set[str] = set()
    for node_id, node in after_by_id.items():
        previous = before_by_id.get(node_id)
        x, y = node.get("position_x"), node.get("position_y")
        unplaced = x is None or y is None or (x == 0 and y == 0)
        if previous is None:
            if unplaced:
                place.add(node_id)
        else:
            if node.get("parent_id") != previous.get("parent_id"):
                place.add(node_id)
            elif _height_of(node) != _height_of(previous):
                resize.add(node_id)

    def signature(edge: Dict[str, Any]) -> Tuple[str, str, str]:
        return (edge["source_node_id"], edge.get("source_port") or "out", edge["target_node_id"])

    added = {signature(e) for e in after_edges} - {signature(e) for e in before_edges}
    shift_from: Set[str] = set()
    for source, _port, target in added:
        # A new relationship into an already-anchored node moves the SOURCE's neighbourhood rather
        # than the target: relocating a node the user placed, because something new points at it,
        # is exactly the disruption incremental layout exists to avoid.
        if target in place or target not in before_by_id:
            place.add(target)
        else:
            shift_from.add(source)

    return {"place": place, "resize": resize, "shift_from": shift_from}


def layout_incremental(
    nodes: List[Dict[str, Any]],
    edges: List[Dict[str, Any]],
    impact: Dict[str, Set[str]],
) -> Dict[str, Dict[str, int]]:
    """Place only what the edit disturbed, in the coordinate frame of the existing canvas.

    Computes the ideal layout for the whole graph, then translates it by the offset of a FROZEN
    anchor so the new nodes land next to the user's actual arrangement rather than at the ideal
    origin. The anchor prefers an upstream predecessor of a changed node: inserting a node before a
    frozen successor changes that successor's ideal layer, so anchoring on it would drag everything.
    """
    place = set(impact.get("place") or ())
    if not place:
        return {}

    ideal = layout_full(nodes, edges)
    current = {
        n["id"]: (n.get("position_x"), n.get("position_y"))
        for n in nodes
        if n.get("position_x") is not None and n.get("position_y") is not None
    }

    predecessors: Dict[str, List[str]] = defaultdict(list)
    for edge in edges:
        predecessors[edge["target_node_id"]].append(edge["source_node_id"])

    anchor = None
    for node_id in sorted(place):
        for candidate in predecessors.get(node_id, []):
            if candidate in current and candidate not in place and candidate in ideal:
                anchor = candidate
                break
        if anchor:
            break
    if anchor is None:
        anchor = next(
            (nid for nid in sorted(current) if nid not in place and nid in ideal), None
        )

    if anchor is None:
        return {nid: ideal[nid] for nid in place if nid in ideal}

    dx = current[anchor][0] - ideal[anchor]["x"]
    dy = current[anchor][1] - ideal[anchor]["y"]
    moved = {
        nid: {"x": ideal[nid]["x"] + dx, "y": ideal[nid]["y"] + dy}
        for nid in place
        if nid in ideal
    }

    _shift_downstream(nodes, edges, moved, current, place)
    return moved


def _shift_downstream(
    nodes: List[Dict[str, Any]],
    edges: List[Dict[str, Any]],
    moved: Dict[str, Dict[str, int]],
    current: Dict[str, Tuple[Optional[int], Optional[int]]],
    place: Set[str],
) -> None:
    """Push frozen successors right until a newly placed node no longer sits on top of them.

    Breadth-first and re-queuing, so a displacement cascades instead of merely relocating the
    collision one layer further along.
    """
    successors: Dict[str, List[str]] = defaultdict(list)
    for edge in edges:
        successors[edge["source_node_id"]].append(edge["target_node_id"])

    queue = list(moved)
    passes = 0
    while queue and passes < MAX_OVERLAP_PASSES:
        passes += 1
        node_id = queue.pop(0)
        source_x = moved.get(node_id, {}).get("x", current.get(node_id, (0, 0))[0] or 0)
        right_edge = source_x + NODE_WIDTH + LAYER_SPACING_X
        for target in successors.get(node_id, []):
            if target in place:
                continue
            target_x = moved.get(target, {}).get("x") or (current.get(target, (None, None))[0])
            if target_x is None or target_x >= right_edge:
                continue
            target_y = moved.get(target, {}).get("y") or (current.get(target, (0, 0))[1] or 0)
            moved[target] = {"x": right_edge, "y": target_y}
            queue.append(target)
