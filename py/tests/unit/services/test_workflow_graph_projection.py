"""Projection from the stored workflow document to normalized graph rows (v2 phase 1).

The projection is a derived read-model, so the properties that matter are: it must not lose a
workflow the engine can still load, and it must be STABLE — an unchanged edge has to keep its
identity across a rebuild, or phase 6's realtime layer sees every reprojection as "everything
deleted and recreated".
"""
import pytest

from app.services.workflow_graph_projection import (
    CONFIG_FIELD_BY_TYPE,
    CONTAINER_NODE_TYPES,
    canonical_hash,
    derive_source_port,
    edge_identity,
    node_config,
    project_schema,
)


def _wf(nodes, edges):
    return {"nodes": nodes, "edges": edges}


# --------------------------------------------------------------------------------------
# Port derivation — the server-derived handle identity
# --------------------------------------------------------------------------------------

def test_ordinary_node_uses_the_default_port():
    assert derive_source_port({"type": "llm", "llm_config": {}}, "n2") == "out"


def test_if_else_ports_are_positional_and_default_is_named():
    node = {
        "type": "if_else",
        "if_else_config": {
            "expression_branches": [
                {"source": "{{a.score}}", "operator": "greater_than", "value": "7", "target": "hi"},
                {"source": "{{a.score}}", "operator": "greater_than", "value": "3", "target": "mid"},
            ],
            "default_target": "lo",
        },
    }
    assert derive_source_port(node, "hi") == "branch-0"
    assert derive_source_port(node, "mid") == "branch-1"
    assert derive_source_port(node, "lo") == "default"
    # Position matters: the first matching branch wins at run time, so branch-0 must be the FIRST
    # entry and not, say, whichever target sorts first.
    assert derive_source_port(node, "nowhere") == "out"


def test_llm_router_ports_carry_the_route_key():
    node = {
        "type": "llm_router",
        "llm_router_config": {
            "routes": {"support": "s1", "sales": "s2"},
            "default_target": "s3",
        },
    }
    assert derive_source_port(node, "s1") == "route:support"
    assert derive_source_port(node, "s2") == "route:sales"
    assert derive_source_port(node, "s3") == "default"


def test_loop_exposes_body_and_exit_but_not_body_end():
    node = {
        "type": "loop",
        "loop_config": {"body_target": "b1", "body_end": "b9", "exit_target": "after"},
    }
    assert derive_source_port(node, "b1") == "body"
    assert derive_source_port(node, "after") == "exit"
    # body_end points BACK at the loop — an incoming edge, so it is not a port of this node.
    assert derive_source_port(node, "b9") == "out"


def test_legacy_if_else_routes_map_still_resolves():
    """Stored graphs predating expression_branches keep an `expression` + `routes` pair. Refusing
    to project them would make the read-model less available than the engine that still runs them."""
    node = {"type": "if_else", "if_else_config": {"routes": {"yes": "n2"}, "default_target": "n3"}}
    assert derive_source_port(node, "n2") == "branch:yes"
    assert derive_source_port(node, "n3") == "default"


def test_legacy_routes_holding_labels_instead_of_node_ids_stay_on_the_default_port():
    """This LOOKS like a missed branch and is not. Verified real production shape (24 edges).

    Some legacy rows store semantic labels as route values rather than node ids. At run time
    `resolve_route_target` hands that value back as a target id, the graph builder cannot resolve
    it, and drops it — so nothing branches at that node and both edges flow unconditionally.
    Labelling them `branch:*` would make the canvas draw routing the run does not perform, and
    would put the read-model and the engine into disagreement.

    Reverting to a positional guess (first edge -> first route key) fails here, which is the point.
    """
    node = {
        "type": "if_else",
        "if_else_config": {
            "routes": {"true": "returning_visitor", "false": "new_visitor"},
            "expression": "len(state.get('9TEbBoF4NMJ7p6tsJSYI-', {}).get('data', [])) > 0",
        },
    }
    assert derive_source_port(node, "ful0Upu9qHenSG8Y7Jgn-") == "out"
    assert derive_source_port(node, "O4TVCx4c7SlPm8N8YoEp-") == "out"


def test_the_same_field_resolves_when_it_really_does_hold_node_ids():
    """The other half of the previous test: identical config FIELD, different stored meaning.
    Whether a port is named must follow the data, not the node type."""
    node = {"type": "if_else", "if_else_config": {"routes": {"true": "n2", "false": "n3"}}}
    assert derive_source_port(node, "n2") == "branch:true"
    assert derive_source_port(node, "n3") == "branch:false"


# --------------------------------------------------------------------------------------
# The three stored config shapes
# --------------------------------------------------------------------------------------

@pytest.mark.parametrize(
    "node",
    [
        {"type": "llm", "llm_config": {"model_id": "x"}},                      # root level
        {"type": "llm", "config": {"llm_config": {"model_id": "x"}}},          # nested
        {"type": "llm", "config": {"model_id": "x"}},                          # flat
    ],
)
def test_all_three_stored_config_shapes_resolve(node):
    assert node_config(node) == {"model_id": "x"}


def test_unknown_node_type_still_projects_its_config():
    """A type the projection has never heard of must not lose its configuration — that is the
    whole premise of storing loosely and validating at compile time."""
    nodes, _ = project_schema(_wf([{"id": "n1", "type": "future_type", "config": {"k": 1}}], []))
    assert nodes[0]["config"] == {"k": 1}
    assert nodes[0]["type"] == "future_type"


# --------------------------------------------------------------------------------------
# Edge identity and stability
# --------------------------------------------------------------------------------------

def test_edge_id_is_stable_across_rebuilds():
    assert edge_identity("a", "out", "b") == edge_identity("a", "out", "b")


def test_edge_id_changes_when_the_port_changes():
    """An edge IS its endpoints plus its port. Rewiring a branch to a different output must be a
    different edge, or the canvas would keep rendering it on the old handle."""
    assert edge_identity("a", "branch-0", "b") != edge_identity("a", "branch-1", "b")


def test_reprojecting_the_same_document_produces_identical_rows():
    schema = _wf(
        [{"id": "n1", "type": "llm", "x": 0, "y": 0}, {"id": "n2", "type": "tool", "x": 300, "y": 0}],
        [{"source": "__start__", "target": "n1"}, {"source": "n1", "target": "n2"}],
    )
    assert project_schema(schema) == project_schema(schema)


def test_duplicate_edges_collapse_to_one_row():
    nodes, edges = project_schema(
        _wf([{"id": "n1", "type": "llm"}], [{"source": "n1", "target": "n2"}] * 3)
    )
    assert len(edges) == 1


def test_targetless_edge_is_dropped_not_projected_as_a_broken_row():
    """A cascade delete leaves `{"source": x, "target": ""}` behind in production. It is not a
    graph edge and the engine ignores it; projecting it would create a row pointing at nothing."""
    _, edges = project_schema(
        _wf([{"id": "n1", "type": "llm"}], [{"source": "n1", "target": ""}, {"source": "n1"}])
    )
    assert edges == []


def test_start_node_survives_as_an_edge_source_without_a_node_row():
    nodes, edges = project_schema(
        _wf([{"id": "n1", "type": "llm"}], [{"source": "__start__", "target": "n1"}])
    )
    assert [n["id"] for n in nodes] == ["n1"]
    assert edges[0]["source_node_id"] == "__start__"


# --------------------------------------------------------------------------------------
# Node row fields
# --------------------------------------------------------------------------------------

def test_geometry_is_lifted_out_of_the_node_body():
    nodes, _ = project_schema(_wf([{"id": "n1", "type": "llm", "x": 42, "y": -7}], []))
    assert (nodes[0]["position_x"], nodes[0]["position_y"]) == (42, -7)
    assert "x" not in nodes[0]["config"]


def test_enabled_defaults_true_and_only_explicit_false_disables():
    nodes, _ = project_schema(
        _wf(
            [
                {"id": "a", "type": "llm"},
                {"id": "b", "type": "llm", "enabled": None},
                {"id": "c", "type": "llm", "enabled": False},
            ],
            [],
        )
    )
    assert [n["enabled"] for n in nodes] == [True, True, False]


def test_nodes_without_an_id_are_skipped_rather_than_crashing():
    nodes, _ = project_schema(_wf([{"type": "llm"}, {"id": "ok", "type": "llm"}], []))
    assert [n["id"] for n in nodes] == ["ok"]


# --------------------------------------------------------------------------------------
# Hash
# --------------------------------------------------------------------------------------

def test_hash_ignores_key_order():
    """A client that reorders JSON must not look like an edit, or every round-trip would force a
    pointless full rebuild."""
    assert canonical_hash({"a": 1, "b": 2}) == canonical_hash({"b": 2, "a": 1})


def test_hash_changes_when_content_changes():
    assert canonical_hash({"nodes": []}) != canonical_hash({"nodes": [{"id": "n1"}]})


def test_empty_and_none_hash_the_same():
    assert canonical_hash(None) == canonical_hash({})


# --------------------------------------------------------------------------------------
# Registry agreement
# --------------------------------------------------------------------------------------

def test_config_field_map_agrees_with_the_pydantic_registry():
    """CONFIG_FIELD_BY_TYPE is duplicated from workflow_schemas on purpose — a tolerant projection
    must not import a strict validator. Duplication is only safe while something checks it."""
    from app.models.workflow_schemas import NODE_TYPE_TO_CONFIG_FIELD

    assert CONFIG_FIELD_BY_TYPE == NODE_TYPE_TO_CONFIG_FIELD


def test_container_type_sets_agree_across_all_three_copies():
    """The same reason, one layer down. `derive_source_port` labels a container's edges from
    membership, so a type missing from this module's copy would silently get `out` ports and the
    canvas would draw a loop body as ordinary downstream nodes.

    Three copies exist because each has to stay importable without the others: the projection
    cannot import the container logic (which reads `node_config` from it), and the geometry
    contract is mirrored by the frontend.
    """
    from app.models.workflow_schemas import CONTAINER_NODE_TYPES as SCHEMA_TYPES
    from app.services.workflow_containers import CONTAINER_TYPES
    from app.services.workflow_layout_geometry import CONTAINER_NODE_TYPES as GEOMETRY_TYPES

    assert CONTAINER_NODE_TYPES == CONTAINER_TYPES == SCHEMA_TYPES == GEOMETRY_TYPES


def test_every_container_type_is_a_real_node_type():
    """A container type that is not a node type would produce a `parent_id` nobody can point at."""
    from app.models.workflow_schemas import NodeType

    assert CONTAINER_NODE_TYPES <= {member.value for member in NodeType}
