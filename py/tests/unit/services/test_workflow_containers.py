"""Container membership: `loop` and `parallel` bodies declared by `parent_id`.

Architecture v2 phase 4. The body used to be named by its two ends — `body_target` and `body_end` —
with the nodes in between left as ordinary siblings. Membership was therefore a graph walk, and a
walk can disagree with the canvas, with the author, and with the other end of its own config.

Three defects came out of that, and each has a test here:

  * **`accumulate` read the wrong node.** It collected `state[body_target]` — the body's FIRST
    node — while the documented contract said the last. Identical ids for a one-node body, which
    is why it survived; silently wrong for every longer one.
  * **A branching body lost every branch but one.** `body_end` is a single id, so a loop
    containing an `if_else` wired one tail back to the controller and the other simply left the
    loop. Membership expresses every tail.
  * **Nothing could draw the boundary.** There was no relation saying a node was inside anything.

The legacy shape still has to run: an editing client that has not shipped the change writes
`body_target`/`body_end`, so both paths are pinned below. Production holds ZERO loops of either
shape (verified against all 211 workflows), so this compatibility protects clients, not data.
"""
from types import SimpleNamespace

import pytest

from app.models.workflow_schemas import LoopConfig, NodeDefinition, WorkflowDefinition
from app.services import checkpointer_service
from app.services.workflow_compile import compile_workflow
from app.services.workflow_containers import derive_containers
from app.services.workflow_engine import (
    WorkflowBuilder,
    loop_body_entry,
    loop_cycle_sources,
    resolve_containers,
)


# --- helpers -----------------------------------------------------------------

def _node(node_id, node_type, **extra):
    return {"id": node_id, "type": node_type, "x": 0, "y": 0, **extra}


def _passthrough(node_id, **extra):
    """A transformer that echoes `payload` so graphs build without a DB or a credential."""
    return _node(node_id, "transformer",
                 transformer_config={"source": "{{payload}}", "operations": []}, **extra)


def _branch_node(node_id, target, default, **extra):
    return _node(node_id, "if_else", if_else_config={
        "expression_branches": [{
            "id": "b1", "name": "hi", "source": "payload",
            "operator": "equals", "value": "yes", "target": target,
        }],
        "default_target": default,
    }, **extra)


def _workflow(nodes, edges):
    return WorkflowDefinition.model_validate({
        "metadata": {"name": "t"},
        "state_schema": {"fields": {"payload": {"type": "string"}}},
        "nodes": nodes,
        "edges": edges,
    })


async def _build(workflow_def, monkeypatch):
    async def _no_checkpointer(_bind):
        return None

    monkeypatch.setattr(checkpointer_service, "get_checkpointer", _no_checkpointer)
    builder = WorkflowBuilder(db=SimpleNamespace(bind=None), organization_id="o", user_id="u")
    compiled = await builder.build_workflow(workflow_def)
    return compiled.builder


def _loop_workflow_new_shape():
    """A loop whose body branches — the shape `body_end` structurally could not express."""
    return _workflow(
        nodes=[
            _node("L", "loop", loop_config={
                "loop_id": "L1", "mode": "for", "iterations": 3, "exit_target": "done",
            }),
            _passthrough("a", parent_id="L"),
            _branch_node("br", "p", "q", parent_id="L"),
            _passthrough("p", parent_id="L"),
            _passthrough("q", parent_id="L"),
            _passthrough("done"),
        ],
        edges=[
            {"source": "__start__", "target": "L"},
            {"source": "a", "target": "br"},
            {"source": "br", "target": "p"},
            {"source": "br", "target": "q"},
            {"source": "L", "target": "done"},
        ],
    )


# --- derivation --------------------------------------------------------------

def test_membership_yields_one_entry_and_every_tail():
    workflow = _loop_workflow_new_shape()
    container = resolve_containers(workflow.nodes, workflow.edges)["L"]

    assert container.members == ["a", "br", "p", "q"]
    assert container.entry == "a"
    assert sorted(container.exits) == ["p", "q"]
    assert container.explicit is True


def test_a_node_routing_out_of_the_body_is_a_break_not_a_tail():
    """Giving it the cycle edge as well would make the run take both paths at once."""
    workflow = _workflow(
        nodes=[
            _node("L", "loop", loop_config={
                "loop_id": "L1", "mode": "for", "iterations": 2, "exit_target": "done"}),
            _passthrough("a", parent_id="L"),
            _passthrough("escape", parent_id="L"),
            _passthrough("outside"),
            _passthrough("done"),
        ],
        edges=[
            {"source": "__start__", "target": "L"},
            {"source": "a", "target": "escape"},
            {"source": "escape", "target": "outside"},
            {"source": "L", "target": "done"},
        ],
    )
    container = resolve_containers(workflow.nodes, workflow.edges)["L"]
    assert container.breaks == ["escape"]
    assert container.exits == []


def test_an_edge_drawn_back_to_the_container_is_a_tail_not_a_break():
    """The hand-drawn cycle edge of the old shape is the same edge we now derive."""
    nodes = [
        _node("L", "loop", loop_config={"loop_id": "L1", "mode": "for", "iterations": 2}),
        _passthrough("a", parent_id="L"),
    ]
    edges = [{"source": "L", "target": "a"}, {"source": "a", "target": "L"}]
    container = derive_containers(nodes, edges)["L"]
    assert container.exits == ["a"]
    assert container.breaks == []


# --- legacy compatibility ----------------------------------------------------

def test_the_retired_endpoint_pair_still_describes_a_body():
    config = LoopConfig(loop_id="X", mode="for", iterations=2, body_target="a", body_end="b")
    assert loop_body_entry(None, config) == "a"
    assert loop_cycle_sources(None, config) == ["b"]


def test_a_single_node_body_needs_no_body_end():
    config = LoopConfig(loop_id="Y", mode="for", iterations=2, body_target="solo")
    assert loop_body_entry(None, config) == "solo"
    assert loop_cycle_sources(None, config) == ["solo"]


def test_a_legacy_document_is_read_as_a_container():
    """So every consumer downstream has one code path, not two."""
    nodes = [
        _node("L", "loop", loop_config={
            "loop_id": "L1", "mode": "for", "iterations": 2,
            "body_target": "a", "body_end": "b", "exit_target": "done"}),
        _passthrough("a"), _passthrough("b"), _passthrough("done"),
    ]
    edges = [{"source": "L", "target": "a"}, {"source": "a", "target": "b"},
             {"source": "b", "target": "L"}, {"source": "L", "target": "done"}]
    container = derive_containers(nodes, edges)["L"]

    assert container.members == ["a", "b"]
    assert container.entry == "a"
    assert container.exits == ["b"]
    assert container.explicit is False


# --- the graph the engine actually builds ------------------------------------

@pytest.mark.asyncio
async def test_every_branch_of_a_loop_body_cycles_back(monkeypatch):
    """THE bug fix. Under `body_end` only one of these two edges could ever exist, so the other
    branch ran once and left the loop for good — while the canvas still drew a loop."""
    graph = await _build(_loop_workflow_new_shape(), monkeypatch)

    assert ("p", "L") in graph.edges
    assert ("q", "L") in graph.edges


@pytest.mark.asyncio
async def test_a_loop_tail_is_not_also_wired_to_end(monkeypatch):
    """A tail's only outgoing edge is derived, so the terminal-node sweep must be told about it —
    otherwise the run ends in parallel with iterating."""
    graph = await _build(_loop_workflow_new_shape(), monkeypatch)

    assert ("p", "__end__") not in graph.edges
    assert ("q", "__end__") not in graph.edges


@pytest.mark.asyncio
async def test_the_loop_routes_into_the_derived_entry(monkeypatch):
    graph = await _build(_loop_workflow_new_shape(), monkeypatch)
    ends = set()
    for branch in graph.branches.get("L", {}).values():
        ends.update(branch.ends or {})
    assert "a" in ends
    assert "done" in ends


@pytest.mark.asyncio
async def test_a_loop_with_no_body_is_refused_by_name(monkeypatch):
    """It would otherwise compile into a node that looks like a loop and never iterates."""
    workflow = _workflow(
        nodes=[_node("L", "loop", loop_config={"loop_id": "L1", "mode": "for", "iterations": 2}),
               _passthrough("done")],
        edges=[{"source": "__start__", "target": "L"}],
    )
    with pytest.raises(ValueError, match="has no body"):
        await _build(workflow, monkeypatch)


# --- accumulate --------------------------------------------------------------

def _controller_accumulates(loop_config, tails, state):
    builder = WorkflowBuilder(db=SimpleNamespace(bind=None), organization_id="o", user_id="u")
    return builder._create_loop_controller_node(loop_config, tails), state


@pytest.mark.asyncio
async def test_accumulate_reads_the_bodys_last_node_not_its_first():
    """The defect this phase removes. `body_target` is the FIRST node; the contract says the
    last. A one-node body hides it because the two ids are equal."""
    builder = WorkflowBuilder(db=SimpleNamespace(bind=None), organization_id="o", user_id="u")
    config = LoopConfig(loop_id="L1", mode="for", iterations=3,
                        body_target="first", body_end="last")
    controller = builder._create_loop_controller_node(config, ["last"])

    result = await controller({
        "L1_iteration": 0, "L1_initialized": True,
        "first": "FIRST-OUTPUT", "last": "LAST-OUTPUT",
    })
    assert result["L1_results"] == "LAST-OUTPUT"


@pytest.mark.asyncio
async def test_a_branching_body_accumulates_nothing_rather_than_something_stale():
    """Only one branch ran this iteration, so any tail we picked by position could hold a value
    left over from an earlier one. Collecting nothing is the honest answer; a warning names it."""
    builder = WorkflowBuilder(db=SimpleNamespace(bind=None), organization_id="o", user_id="u")
    config = LoopConfig(loop_id="L1", mode="for", iterations=3)
    controller = builder._create_loop_controller_node(config, ["p", "q"])

    result = await controller({
        "L1_iteration": 0, "L1_initialized": True, "p": "STALE", "q": "FRESH",
    })
    assert "L1_results" not in result


@pytest.mark.asyncio
async def test_accumulate_from_still_wins_over_derivation():
    builder = WorkflowBuilder(db=SimpleNamespace(bind=None), organization_id="o", user_id="u")
    config = LoopConfig(loop_id="L1", mode="for", iterations=3, accumulate_from="{{chosen}}")
    controller = builder._create_loop_controller_node(config, ["p", "q"])

    result = await controller({
        "L1_iteration": 0, "L1_initialized": True, "chosen": "PICKED", "p": "x", "q": "y",
    })
    assert result["L1_results"] == "PICKED"


# --- diagnostics reach the author --------------------------------------------

def _codes(schema):
    return {d.code for d in compile_workflow(schema).diagnostics}


def test_a_loop_body_with_two_heads_is_named_at_compile():
    schema = {
        "nodes": [
            _node("L", "loop", loop_config={"loop_id": "L1", "mode": "for", "iterations": 1}),
            _passthrough("a", parent_id="L"), _passthrough("b", parent_id="L"),
        ],
        "edges": [{"source": "__start__", "target": "L"}],
    }
    assert "container.multiple_entries" in _codes(schema)


@pytest.mark.parametrize("parent,expected", [
    ("nope", "container.unknown_parent"),
    ("a", "container.self_parent"),
    ("plain", "container.parent_not_container"),
])
def test_bad_membership_is_named_with_the_node_and_the_field(parent, expected):
    schema = {
        "nodes": [_passthrough("a", parent_id=parent), _passthrough("plain")],
        "edges": [],
    }
    matching = [d for d in compile_workflow(schema).diagnostics if d.code == expected]
    assert matching, _codes(schema)
    assert matching[0].node_id == "a"
    assert matching[0].field == "parent_id"


def test_an_exit_inside_the_body_is_refused():
    schema = {
        "nodes": [
            _node("L", "loop", loop_config={
                "loop_id": "L1", "mode": "for", "iterations": 1, "exit_target": "a"}),
            _passthrough("a", parent_id="L"),
        ],
        "edges": [{"source": "__start__", "target": "L"}],
    }
    assert "container.exit_inside_body" in _codes(schema)


def test_the_legacy_shape_compiles_but_asks_to_be_migrated():
    schema = {
        "nodes": [
            _node("L", "loop", loop_config={
                "loop_id": "L1", "mode": "for", "iterations": 1,
                "body_target": "a", "exit_target": "done"}),
            _passthrough("a"), _passthrough("done"),
        ],
        "edges": [{"source": "__start__", "target": "L"}, {"source": "L", "target": "a"},
                  {"source": "a", "target": "L"}, {"source": "L", "target": "done"}],
    }
    compiled = compile_workflow(schema)
    assert compiled.ok, [d.as_dict() for d in compiled.errors]
    assert "container.legacy_body" in {d.code for d in compiled.warnings}


def test_a_loops_exit_is_reachable_without_anyone_drawing_the_edge():
    """Found by the canvas implementing this brief. It (correctly) refuses to author ANY edge out
    of a container, so unless `exit_target` is derived there is nothing to draw from a loop to
    whatever runs after it — and every well-formed loop reports its exit unreachable."""
    schema = {
        "nodes": [
            _node("L", "loop", loop_config={
                "loop_id": "L1", "mode": "for", "iterations": 1, "exit_target": "done"}),
            _passthrough("a", parent_id="L"), _passthrough("done"),
        ],
        "edges": [{"source": "__start__", "target": "L"}],
    }
    compiled = compile_workflow(schema)
    derived = {(e["source_node_id"], e["source_port"], e["target_node_id"])
               for e in compiled.edges if e.get("derived")}

    assert ("L", "exit", "done") in derived
    assert "done" not in {d.node_id for d in compiled.diagnostics if d.code == "node.unreachable"}


def test_an_exit_of_end_derives_no_edge():
    """`__end__` is the workflow terminating, not a node — there is nothing to point at."""
    schema = {
        "nodes": [
            _node("L", "loop", loop_config={"loop_id": "L1", "mode": "for", "iterations": 1}),
            _passthrough("a", parent_id="L"),
        ],
        "edges": [{"source": "__start__", "target": "L"}],
    }
    derived = [e for e in compile_workflow(schema).edges if e.get("derived")]
    assert not any(e["source_port"] == "exit" for e in derived)


def test_an_exit_edge_the_author_drew_is_not_duplicated():
    schema = {
        "nodes": [
            _node("L", "loop", loop_config={
                "loop_id": "L1", "mode": "for", "iterations": 1,
                "body_target": "a", "exit_target": "done"}),
            _passthrough("a"), _passthrough("done"),
        ],
        "edges": [{"source": "__start__", "target": "L"}, {"source": "L", "target": "a"},
                  {"source": "a", "target": "L"}, {"source": "L", "target": "done"}],
    }
    exits = [e for e in compile_workflow(schema).edges
             if e["source_node_id"] == "L" and e["target_node_id"] == "done"]
    assert len(exits) == 1


def test_a_body_node_is_reachable_through_its_container():
    """The entry edge is derived, not authored, so without it every member would be reported
    unreachable — which would make the new shape look broken the moment anyone adopted it."""
    schema = {
        "nodes": [
            _node("L", "loop", loop_config={
                "loop_id": "L1", "mode": "for", "iterations": 1, "exit_target": "done"}),
            _passthrough("a", parent_id="L"), _passthrough("done"),
        ],
        "edges": [{"source": "__start__", "target": "L"}, {"source": "L", "target": "done"}],
    }
    unreachable = {
        d.node_id for d in compile_workflow(schema).diagnostics if d.code == "node.unreachable"
    }
    assert "a" not in unreachable


# --- what replaced the parallel container ------------------------------------

# A `parallel` node type existed briefly and was removed, because neither of its modes added a
# capability. These pin the two things that already did the job, so nobody reintroduces it on the
# belief that concurrency needs a container.


@pytest.mark.asyncio
async def test_plain_edges_fan_out_and_converge_without_a_container(monkeypatch):
    """This is what `parallel` in branches mode compiled to — identically, edge for edge. A node
    with several outgoing edges puts all of them in one superstep, which IS concurrency in this
    execution model, and a node with several predecessors waits for all of them."""
    workflow = _workflow(
        nodes=[_passthrough("fan"), _passthrough("x"), _passthrough("y"), _passthrough("join")],
        edges=[
            {"source": "__start__", "target": "fan"},
            {"source": "fan", "target": "x"},
            {"source": "fan", "target": "y"},
            {"source": "x", "target": "join"},
            {"source": "y", "target": "join"},
        ],
    )
    graph = await _build(workflow, monkeypatch)

    assert ("fan", "x") in graph.edges and ("fan", "y") in graph.edges
    assert ("x", "join") in graph.edges and ("y", "join") in graph.edges


def test_a_foreach_loop_can_still_fan_out_over_a_collection():
    """The other half of what `parallel` offered — one body copy per item, concurrently — is a
    field on the loop and uses the same Send API the removed container did."""
    from app.models.workflow_schemas import LoopConfig

    config = LoopConfig(
        loop_id="each", mode="foreach", collection="{{payload}}", parallel=True,
        body_target="work", exit_target="done",
    )

    assert config.parallel is True


def test_no_container_type_other_than_loop_exists():
    """Reintroducing one means answering what it does that edges and a foreach loop do not — so
    the set is asserted rather than left to drift back."""
    from app.models.workflow_schemas import CONTAINER_NODE_TYPES
    from app.services.workflow_containers import CONTAINER_TYPES

    assert CONTAINER_TYPES == {"loop"} == set(CONTAINER_NODE_TYPES)
