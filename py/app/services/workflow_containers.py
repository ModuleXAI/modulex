"""Container membership: which nodes live inside a `loop`.

Architecture v2 phase 4. Pure functions, no I/O, so the rule can be unit-tested against every shape
production has ever stored.

Why this module exists
----------------------
A loop used to name its body by its two ends — `body_target` (first) and `body_end` (last) — and the
nodes in between were ordinary siblings in the node list. "Which nodes are in this loop" was
therefore a graph walk, and a walk can disagree with what the canvas draws, with what the author
believes, and with the other end of the same config. It did:

  * the canvas had no membership to draw a boundary around, so a loop looked like three unrelated
    nodes with a suspicious edge going backwards;
  * `accumulate` read `state.get(body_target)` — the FIRST body node — while the documented
    contract said the last. Identical for a one-node body, silently wrong for any other;
  * `body_end` is a single id, so a body containing an `if_else` has two tails and only one of them
    could ever cycle back. The other branch fell out of the loop.

Membership becomes a stored fact: a body node carries `parent_id = <container id>`. Everything else
— where the body starts, where it ends, what cycles back — is DERIVED from membership plus the
edges, so the two ends can no longer drift apart because there is only one end being authored.

Reading the old shape
---------------------
`legacy_members` walks `body_target` → `body_end` and reports the same membership the old config
implied. It exists so every consumer downstream (engine, layout, canvas, composer) has exactly one
code path. A document stored before this phase is a container too — it just has to be asked
differently. Production has zero loops, so this bridge serves the editing clients that still write
the old shape, not stored data.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field as dc_field
from typing import Any, Dict, Iterable, List, Optional, Set

from app.services.workflow_graph_projection import node_config

# Types that own a body. Both are containers in exactly the same sense — a set of member nodes with
# a derived entry and derived exits — and differ only in how the container node routes into them.
CONTAINER_TYPES = frozenset({"loop"})


@dataclass
class Container:
    """A container node and the body derived for it.

    `entry` and `exits` are computed, never authored. That is the whole point: an author states
    membership, and the shape of the body follows from the edges they drew.
    """

    id: str
    type: str
    members: List[str] = dc_field(default_factory=list)
    entry: Optional[str] = None
    exits: List[str] = dc_field(default_factory=list)
    # Members with more than one entry candidate. A loop routes to a single node per pass, so this
    # is an error — but it is recorded rather than raised, so the caller decides the severity and a
    # container type that legitimately wants several heads would not need this code changed.
    extra_entries: List[str] = dc_field(default_factory=list)
    # Members that route out of the container on their own — a `break`. They are NOT given the
    # synthetic cycle edge, because a node with both would take both paths.
    breaks: List[str] = dc_field(default_factory=list)
    # True when membership came from `parent_id`, False when it was reconstructed from the legacy
    # `body_target`/`body_end` pair. Callers that must not trust a walk check this.
    explicit: bool = True

    @property
    def is_empty(self) -> bool:
        return not self.members


def membership(nodes: Iterable[Dict[str, Any]]) -> Dict[str, str]:
    """`{member_id: parent_id}` for every node that declares a parent.

    Reads `parent_id` from the node dict directly rather than from a projected row, so this works
    on a raw stored document as well as on normalized rows.
    """
    result: Dict[str, str] = {}
    for node in nodes:
        if not isinstance(node, dict):
            continue
        node_id = node.get("id")
        parent = node.get("parent_id")
        if node_id and parent and isinstance(parent, str):
            result[node_id] = parent
    return result


def legacy_members(
    container: Dict[str, Any], adjacency: Dict[str, List[str]], known: Set[str]
) -> List[str]:
    """Reconstruct a loop body from the retired `body_target` / `body_end` pair.

    Walks forward from `body_target`, collecting nodes until it reaches `body_end` (inclusive) or
    runs out of graph. Deliberately conservative at every fork: the walk stops at the container
    itself and at anything already visited, and it is bounded by the node count, because an
    unbounded walk over a document that may contain a cycle is exactly the failure mode this phase
    is removing.

    Returns `[]` when there is no `body_target` — an unconfigured loop has no body, which is a
    diagnostic for the caller, not an exception here.
    """
    cfg = node_config(container)
    start = cfg.get("body_target")
    if not start or start not in known:
        return []
    end = cfg.get("body_end") or start
    exit_target = cfg.get("exit_target")

    members: List[str] = []
    seen: Set[str] = set()
    queue: List[str] = [start]
    while queue and len(members) <= len(known):
        current = queue.pop(0)
        if current in seen or current not in known:
            continue
        if current == container.get("id") or current == exit_target:
            # Leaving the body: the cycle edge back to the controller and the exit edge are both
            # boundaries, not body members.
            continue
        seen.add(current)
        members.append(current)
        if current == end:
            # `body_end` terminates this path. Other paths already queued still run, so a body that
            # forks and rejoins at `body_end` is collected in full.
            continue
        queue.extend(adjacency.get(current, []))
    return members


def derive_containers(
    nodes: List[Dict[str, Any]], edges: List[Dict[str, Any]]
) -> Dict[str, Container]:
    """Every container in the document, with its body resolved.

    Explicit `parent_id` membership wins whenever ANY node declares it for a given container. A
    document being edited mid-rollout can hold both shapes at once — one loop migrated, another
    not — so the choice is made per container rather than per document.
    """
    by_id = {n["id"]: n for n in nodes if isinstance(n, dict) and n.get("id")}
    known = set(by_id)

    adjacency: Dict[str, List[str]] = defaultdict(list)
    reverse: Dict[str, List[str]] = defaultdict(list)
    for edge in edges:
        source = edge.get("source_node_id") or edge.get("source")
        target = edge.get("target_node_id") or edge.get("target")
        if not source or not target:
            continue
        adjacency[source].append(target)
        reverse[target].append(source)

    declared = membership(nodes)
    explicit_members: Dict[str, List[str]] = defaultdict(list)
    for node in nodes:
        node_id = node.get("id") if isinstance(node, dict) else None
        if node_id and node_id in declared:
            explicit_members[declared[node_id]].append(node_id)

    containers: Dict[str, Container] = {}
    for node_id, node in by_id.items():
        ntype = node.get("type") or ""
        if ntype not in CONTAINER_TYPES:
            continue
        if node_id in explicit_members:
            members, explicit = explicit_members[node_id], True
        else:
            members, explicit = legacy_members(node, adjacency, known), False
        containers[node_id] = _resolve(
            node_id, ntype, members, explicit, adjacency, reverse, node
        )
    return containers


def _resolve(
    container_id: str,
    container_type: str,
    members: List[str],
    explicit: bool,
    adjacency: Dict[str, List[str]],
    reverse: Dict[str, List[str]],
    container_node: Dict[str, Any],
) -> Container:
    """Turn a member set into entry + exits.

    entry — the member no sibling points at. That is what "the body starts here" means once
            membership is a fact rather than a field.
    exits — members that reach no sibling and route nowhere outside. There can be several, and
            that is the capability `body_end` could not express: an `if_else` inside a loop has
            one tail per branch, and each of them must cycle back or that branch leaves the loop
            forever.
    breaks — members that reach no sibling but DO route somewhere outside. They already have a
            destination, so giving them the cycle edge as well would make the run take both.
    """
    member_set = set(members)
    entries = [m for m in members if not (set(reverse.get(m, ())) & member_set)]

    exits: List[str] = []
    breaks: List[str] = []
    for member in members:
        successors = set(adjacency.get(member, ()))
        if successors & member_set:
            continue  # still inside the body — neither a tail nor a break
        # An edge drawn back to the container is the cycle the author wrote by hand under the old
        # shape. It is the same edge this function synthesises, so it marks a tail, not a break.
        if successors - {container_id}:
            breaks.append(member)
        else:
            exits.append(member)

    if not entries and members:
        # Every member has a sibling predecessor, so the body is a closed cycle with no head. Take
        # the node the container itself points at; failing that, document order. A body that cannot
        # name its own start still has to be renderable and reportable.
        cfg = node_config(container_node)
        preferred = cfg.get("body_target")
        entries = [preferred] if preferred in member_set else [members[0]]

    if not exits and members and not breaks:
        # Same reasoning from the other end: with no tail and nothing routing out, cycling back
        # from the entry keeps the loop finite rather than leaving it with no path to the
        # controller at all. Skipped when a break exists — that body already has a way out.
        exits = [entries[0]]

    return Container(
        id=container_id,
        type=container_type,
        members=members,
        entry=entries[0] if entries else None,
        exits=exits,
        extra_entries=entries[1:],
        breaks=breaks,
        explicit=explicit,
    )


def container_of(containers: Dict[str, Container]) -> Dict[str, str]:
    """`{member_id: container_id}`, resolved rather than declared.

    Built from the containers themselves so legacy bodies — which declare nothing — are covered
    identically to explicit ones.
    """
    result: Dict[str, str] = {}
    for container in containers.values():
        for member in container.members:
            result[member] = container.id
    return result


def descendants(containers: Dict[str, Container], container_id: str) -> Set[str]:
    """Members of a container plus the members of any container nested inside it.

    Nesting is not yet authorable, but the layout engine and the canvas both size a container from
    everything it visually holds, and that is a transitive question. Cycle-safe by construction:
    a container already on the stack is never expanded twice.
    """
    result: Set[str] = set()
    stack = [container_id]
    seen: Set[str] = set()
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        for member in containers.get(current, Container(current, "")).members:
            result.add(member)
            if member in containers:
                stack.append(member)
    return result
