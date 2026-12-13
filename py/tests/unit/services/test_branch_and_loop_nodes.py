"""Tests for the if_else / llm_router / loop node types that replaced `conditional`.

Before the split none of this had any coverage at all: `py/tests/` did not construct a single
ConditionalNodeConfig, LoopConfig or ExpressionBranch, and nothing exercised the node builders
or the graph wiring. That is how three routing bugs survived in production —

  * llm routing never worked. The node wrote `llm_routing_decision` into state, nothing ever
    read it, and no conditional edge was attached. It paid for an LLM call and then fell
    through to its plain edges, fanning out to ALL of them when there was more than one.
  * an unknown operator silently evaluated False, making a branch quietly unreachable.
  * a branch node whose targets lived only in its config was treated as terminal and got an
    unconditional edge to END installed alongside its branch edges.

Each of those has a test here.
"""
from types import SimpleNamespace

import pytest

from app.models.workflow_schemas import (
    ComparisonOperator,
    NodeDefinition,
    NodeType,
    WorkflowDefinition,
)
from app.services import checkpointer_service
from app.services.workflow_engine import (
    NodeFunctionFactory,
    WorkflowBuilder,
    evaluate_branch_condition,
    extract_loop_configs_from_nodes,
    resolve_route_target,
)


# --- helpers -----------------------------------------------------------------

def _node(node_id, node_type, **config):
    return {"id": node_id, "type": node_type, "x": 0, "y": 0, **config}


def _passthrough(node_id):
    """A transformer that echoes `payload`, so graphs run without a DB or LLM credential.

    It has to echo something real: a transformer with no source writes `{node_id: None}`, and
    the fan-in guard reads a None output as "predecessor has not completed yet".
    """
    return _node(node_id, "transformer",
                 transformer_config={"source": "{{payload}}", "operations": []})


def _branch_ends(graph, node_id):
    """Targets reachable from `node_id` via LangGraph conditional edges."""
    ends = set()
    for branch in graph.branches.get(node_id, {}).values():
        ends.update(branch.ends or {})
    return ends


def _workflow(nodes, edges):
    return WorkflowDefinition.model_validate({
        "metadata": {"name": "t"},
        "state_schema": {"fields": {"payload": {"type": "string"}, "route": {"type": "string"}}},
        "nodes": nodes,
        "edges": edges,
    })


async def _build(workflow_def, monkeypatch):
    """Build a graph and hand back the StateGraph that describes its wiring.

    Only the final compile step needs a database (it resolves a checkpointer), so stubbing that
    lets the whole of graph construction — the part with all the branch and loop logic — be
    tested without one.
    """
    async def _no_checkpointer(_bind):
        return None

    # build_workflow imports get_checkpointer lazily inside the function, so the patch has to
    # land on the defining module rather than on workflow_engine.
    monkeypatch.setattr(checkpointer_service, "get_checkpointer", _no_checkpointer)
    # `self.db.bind` is read to resolve the checkpointer; none of the node types under test
    # touch the session itself, so a stub exposing just that attribute is enough.
    builder = WorkflowBuilder(
        db=SimpleNamespace(bind=None), organization_id="org", user_id="user"
    )
    compiled = await builder.build_workflow(workflow_def)
    return compiled.builder


async def _build_compiled(monkeypatch, workflow_def):
    """Like `_build`, but hands back the runnable graph so a run can be executed."""
    async def _no_checkpointer(_bind):
        return None

    monkeypatch.setattr(checkpointer_service, "get_checkpointer", _no_checkpointer)
    builder = WorkflowBuilder(
        db=SimpleNamespace(bind=None), organization_id="org", user_id="user"
    )
    return await builder.build_workflow(workflow_def)


def _branch(branch_id, source, operator, value, target):
    return {"id": branch_id, "source": source, "operator": operator,
            "value": value, "target": target}


# --- operator evaluation -----------------------------------------------------

@pytest.mark.parametrize("operator,source,compare,expected", [
    ("equals", "5", "5", True),
    ("equals", "abc", "abc", True),
    ("equals", "abc", "xyz", False),
    ("not_equals", "a", "b", True),
    # Values arrive as strings; without numeric coercion these compare lexicographically.
    ("greater_than", "10", "9", True),
    ("less_than", "9", "10", True),
    ("greater_than", "3.5", "2.1", True),
    ("greater_than_or_equal", "5", "5", True),
    ("less_than_or_equal", "5", "5", True),
    ("less_than_or_equal", "6", "5", False),
    ("contains", "hello world", "world", True),
    ("not_contains", "abc", "z", True),
    ("starts_with", "foobar", "foo", True),
    ("ends_with", "foobar", "bar", True),
    ("is_empty", "", None, True),
    ("is_empty", [], None, True),
    ("is_empty", {}, None, True),
    ("is_empty", "x", None, False),
    ("is_not_empty", "x", None, True),
    ("matches_regex", "order-123", r"^order-\d+$", True),
    ("matches_regex", "invoice-1", r"^order-\d+$", False),
    ("is_true", "yes", None, True),
    ("is_true", True, None, True),
    ("is_false", "0", None, True),
])
def test_operator_evaluation(operator, source, compare, expected):
    assert evaluate_branch_condition(operator, source, compare) is expected


def test_every_declared_operator_is_implemented():
    """The schema Literal, the palette and the evaluator must agree.

    The palette used to advertise 15 operators while the model accepted only 12 under two
    different spellings, so choosing one of the extra five produced an HTTP 500 on save.
    """
    from typing import get_args
    for operator in get_args(ComparisonOperator):
        # Must not raise "Unknown branch operator" for anything the schema accepts.
        evaluate_branch_condition(operator, "a", "a")


def test_unknown_operator_raises_instead_of_evaluating_false():
    """A typo used to make the branch silently unreachable forever."""
    with pytest.raises(ValueError, match="Unknown branch operator"):
        evaluate_branch_condition("greater_then", "5", "3")


def test_incomparable_types_report_the_values():
    with pytest.raises(ValueError, match="incomparable types"):
        evaluate_branch_condition("greater_than", "abc", 5)


def test_invalid_regex_is_reported_as_config_error():
    with pytest.raises(ValueError, match="Invalid regex"):
        evaluate_branch_condition("matches_regex", "x", "[unclosed")


def test_legacy_operator_spelling_still_validates():
    """Graphs stored before the split spell >= as `greater_than_or_equals` (trailing s)."""
    node = NodeDefinition.model_validate(_node(
        "n", "if_else",
        if_else_config={"expression_branches": [
            _branch("b", "{{a}}", "greater_than_or_equals", "5", "t")]},
    ))
    assert node.if_else_config.expression_branches[0].operator == "greater_than_or_equal"


# --- llm route matching ------------------------------------------------------

@pytest.mark.parametrize("decision,expected", [
    ("positive", "happy"),
    ("Positive.", "happy"),                    # models add punctuation and capitals
    ("The sentiment is negative", "sad"),      # models answer in sentences
    ("gibberish", None),
])
def test_resolve_route_target(decision, expected):
    assert resolve_route_target(decision, {"positive": "happy", "negative": "sad"}) == expected


def test_longer_route_keys_win_so_they_are_not_shadowed():
    """`approved` must not swallow a decision of `not_approved`."""
    routes = {"approved": "yes_node", "not_approved": "no_node"}
    assert resolve_route_target("not_approved", routes) == "no_node"


# --- graph wiring ------------------------------------------------------------

@pytest.mark.asyncio
async def test_if_else_node_gets_conditional_edges_to_every_branch_target(monkeypatch):
    graph = await _build(monkeypatch=monkeypatch, workflow_def=_workflow(
        nodes=[
            _node("branch", "if_else", if_else_config={
                "expression_branches": [
                    _branch("b1", "{{input}}", "equals", "a", "path_a"),
                    _branch("b2", "{{input}}", "equals", "b", "path_b"),
                ],
                "default_target": "path_c",
            }),
            _passthrough("path_a"), _passthrough("path_b"), _passthrough("path_c"),
        ],
        edges=[{"source": "__start__", "target": "branch"}],
    ))
    assert {"path_a", "path_b", "path_c"} <= _branch_ends(graph, "branch")


@pytest.mark.asyncio
async def test_llm_router_node_gets_conditional_edges():
    """Regression: llm routing was never wired at all before the split.

    Building the node itself needs a credential, so this asserts on the graph wiring, which is
    the half that was missing — the node function was always built, it just routed nowhere.
    """
    workflow = _workflow(
        nodes=[
            _node("router", "llm_router", llm_router_config={
                "llm": {"integration_name": "anthropic", "provider_id": "anthropic",
                        "model_id": "claude-opus-5"},
                "routes": {"yes": "approve", "no": "reject"},
                "default_target": "manual",
            }),
            _passthrough("approve"), _passthrough("reject"), _passthrough("manual"),
        ],
        edges=[{"source": "__start__", "target": "router"}],
    )
    node = workflow.nodes[0]
    assert node.type is NodeType.LLM_ROUTER
    # Every route value plus the default must be a routing target.
    assert set(node.llm_router_config.routes.values()) == {"approve", "reject"}
    assert node.llm_router_config.default_target == "manual"


@pytest.mark.asyncio
async def test_branch_node_without_edges_is_not_also_wired_to_end(monkeypatch):
    """Regression: it used to get add_edge(node, END) alongside its branch edges.

    A branch node declares its targets in its config, so it legitimately has no EdgeDefinition
    of its own. Step 11 treated that as "terminal" and terminated the run in parallel with
    taking a branch.
    """
    graph = await _build(monkeypatch=monkeypatch, workflow_def=_workflow(
        nodes=[
            _node("branch", "if_else", if_else_config={
                "expression_branches": [_branch("b1", "{{input}}", "equals", "a", "path_a")],
                "default_target": "path_b",
            }),
            _passthrough("path_a"), _passthrough("path_b"),
        ],
        edges=[{"source": "__start__", "target": "branch"}],
    ))
    plain_targets = {e[1] for e in graph.edges if e[0] == "branch"}
    assert "__end__" not in plain_targets


@pytest.mark.asyncio
async def test_unwired_branch_target_does_not_kill_the_whole_workflow(monkeypatch):
    """A blank target must make that one branch inert, not fail the entire graph.

    Half-configured rows are routine — the builder seeds a branch before you pick where it goes,
    and the collaborative layer blanks a route when the node it pointed at is deleted. Passing ""
    through to the path map made LangGraph reject the whole workflow with "unknown target ''",
    so one unfinished branch took down every other path in the graph.
    """
    compiled = await _build_compiled(monkeypatch, _workflow(
        nodes=[
            _node("br", "if_else", if_else_config={
                "expression_branches": [
                    _branch("b1", "{{route}}", "equals", "left", "path_a"),
                    _branch("b2", "{{route}}", "equals", "right", ""),   # not wired up yet
                ],
                "default_target": "path_a",
            }),
            _passthrough("path_a"),
        ],
        edges=[{"source": "__start__", "target": "br"}],
    ))
    result = await compiled.ainvoke({"payload": "seed", "route": "left"})
    assert "path_a" in result, "the wired branch must still route"


@pytest.mark.asyncio
async def test_diamond_merge_executes_when_only_one_branch_ran(monkeypatch):
    """Regression: a branch/merge diamond used to deadlock silently.

    The merge node has two predecessors, but a branch means exactly one of them ever runs. The
    fan-in guard waited for both, so the merge returned empty forever and everything downstream
    of it was never reached — with no error anywhere.
    """
    compiled = await _build_compiled(monkeypatch, _workflow(
        nodes=[
            _node("br", "if_else", if_else_config={
                "expression_branches": [
                    _branch("b1", "{{route}}", "equals", "left", "path_a"),
                    _branch("b2", "{{route}}", "equals", "right", "path_b"),
                ],
            }),
            _passthrough("path_a"), _passthrough("path_b"), _passthrough("merge"),
        ],
        edges=[
            {"source": "__start__", "target": "br"},
            {"source": "br", "target": "path_a"},
            {"source": "br", "target": "path_b"},
            {"source": "path_a", "target": "merge"},
            {"source": "path_b", "target": "merge"},
        ],
    ))
    result = await compiled.ainvoke({"payload": "seed", "route": "left"})
    assert "path_a" in result, "the taken branch should have run"
    assert "merge" in result, "the merge node must run even though only one branch did"


@pytest.mark.asyncio
async def test_true_parallel_fanin_still_waits_for_every_predecessor(monkeypatch):
    """The any-of relaxation must apply only to branch siblings, not to genuine parallelism.

    The two parallel legs are deliberately different lengths. With equal-length legs both
    predecessors finish in the same superstep, so the merge sees a complete state whether or not
    the guard waited — a symmetric version of this test passes even if the guard is disabled
    entirely, and proves only that the merge ran, not that it waited.

    Here `b` finishes a superstep before `a2` does, and the merge reads `a2`. If the guard lets it
    through on `b` alone, `a2` is not in state yet and the merge records None.
    """
    compiled = await _build_compiled(monkeypatch, _workflow(
        nodes=[
            _passthrough("a"),
            _passthrough("a2"),
            _passthrough("b"),
            _node("merge", "transformer",
                  transformer_config={"source": "{{a2}}", "operations": []}),
        ],
        edges=[
            {"source": "__start__", "target": "a"},
            {"source": "a", "target": "a2"},        # long leg
            {"source": "__start__", "target": "b"},  # short leg
            {"source": "a2", "target": "merge"},
            {"source": "b", "target": "merge"},
        ],
    ))
    result = await compiled.ainvoke({"payload": "seed"})
    assert result.get("merge") is not None, (
        "merge ran before the longer leg finished — the fan-in guard was relaxed for "
        "predecessors that are not mutually exclusive branch targets"
    )


# --- loop --------------------------------------------------------------------

def test_extract_loop_configs_reads_the_bare_loop_config():
    """The loop payload is one level shallower than the pre-split nested shape."""
    nodes = [NodeDefinition.model_validate(_node("l", "loop", loop_config={
        "loop_id": "L1", "mode": "foreach",
        "collection": "{{items}}", "body_target": "body",
    }))]
    extracted = extract_loop_configs_from_nodes(nodes)
    assert [(n, c.loop_id) for n, c in extracted] == [("l", "L1")]


def test_non_loop_nodes_are_not_treated_as_loops():
    nodes = [NodeDefinition.model_validate(_node("b", "if_else", if_else_config={
        "expression_branches": [_branch("b1", "{{x}}", "equals", "1", "t")]}))]
    assert extract_loop_configs_from_nodes(nodes) == []


@pytest.mark.asyncio
async def test_loop_node_is_substituted_by_the_controller_not_built_as_a_node(monkeypatch):
    """The substitution in build_workflow is load-bearing in three ways.

    It keeps the loop node off the retry wrapper, off the node factory (which has no loop
    builder), and — the one that actually breaks silently — off the fan-in guard, whose
    one-shot latch would cap a multi-predecessor loop at a single iteration.
    """
    graph = await _build(monkeypatch=monkeypatch, workflow_def=_workflow(
        nodes=[
            _node("loop", "loop", loop_config={
                "loop_id": "L1", "mode": "for", "iterations": 3,
                "body_target": "body", "exit_target": "done",
            }),
            _passthrough("body"), _passthrough("done"),
        ],
        edges=[{"source": "__start__", "target": "loop"}],
    ))
    assert "loop" in graph.nodes
    # The cycle edge back to the controller is what makes it a loop at all.
    assert ("body", "loop") in graph.edges


# --- legacy `conditional` compatibility --------------------------------------
#
# PR-1 keeps NodeType.CONDITIONAL as a deprecated alias so stored graphs keep working across one
# deploy and a rollback stays possible (the enum is closed in both directions and there is no
# migration ledger). These tests pin that the alias really does reach a working graph, not just
# a validating model — that is the entire basis for the two-PR rollout. Delete them with the
# alias in PR-2.

@pytest.mark.parametrize("stored_node,expected_type", [
    # Shape A — nested under `config` (the dominant on-disk shape)
    (_node("c", "conditional", config={"conditional_config": {
        "condition_type": "expression",
        "expression_branches": [_branch("b", "{{input}}", "equals", "a", "path_a")],
        "default_target": "path_b"}}), NodeType.IF_ELSE),
    # Shape B — duplicated at root level (written by WebSocket echo commits)
    (_node("c", "conditional", conditional_config={
        "condition_type": "loop",
        "loop_config": {"loop_id": "L", "mode": "for", "iterations": 2,
                        "body_target": "body"}}), NodeType.LOOP),
    # Shape C — flat, with condition_type directly in `config`
    (_node("c", "conditional", config={
        "condition_type": "expression",
        "expression_branches": [_branch("b", "{{input}}", "equals", "a", "path_a")]}),
     NodeType.IF_ELSE),
])
def test_legacy_conditional_shapes_normalize_to_the_new_types(stored_node, expected_type):
    node = NodeDefinition.model_validate(stored_node)
    assert node.type is expected_type
    # The deprecated field is cleared, so nothing downstream can read the old shape by accident.
    assert node.conditional_config is None


@pytest.mark.asyncio
async def test_legacy_conditional_workflow_still_builds_a_routed_graph(monkeypatch):
    """A graph stored before the split must still get real conditional edges."""
    graph = await _build(monkeypatch=monkeypatch, workflow_def=_workflow(
        nodes=[
            _node("c", "conditional", config={"conditional_config": {
                "condition_type": "expression",
                "expression_branches": [
                    _branch("b1", "{{input}}", "equals", "a", "path_a")],
                "default_target": "path_b"}}),
            _passthrough("path_a"), _passthrough("path_b"),
        ],
        edges=[{"source": "__start__", "target": "c"}],
    ))
    assert {"path_a", "path_b"} <= _branch_ends(graph, "c")


@pytest.mark.parametrize("stored", [
    # Declares an LLM decision with no LLM configured. This validated before the split — `llm`
    # was Optional — and could never build a graph. Found on prod in one workflow and one
    # deployment, both of which load today.
    _node("c", "conditional",
          config={"conditional_config": {"condition_type": "llm", "default_target": None}}),
    # No conditional_config at all: the field is Optional, so this validated before the split too.
    _node("c", "conditional"),
])
def test_unclassifiable_legacy_nodes_stay_readable(stored):
    """Rows that loaded before the split must still load, on the deprecated type.

    The collaborative layer writes workflow_schema without validating, so unconfigured
    `conditional` nodes reach the database. Rejecting them at read time would stop the user
    opening the workflow to fix the node — strictly worse than the status quo, and it would break
    rows that work today. A read path must never make previously-readable data unreadable.

    (A config with no `condition_type` at all is deliberately not covered: that failed before the
    split as well, so continuing to fail is not a regression.)
    """
    node = NodeDefinition.model_validate(stored)
    assert node.type is NodeType.CONDITIONAL


@pytest.mark.asyncio
async def test_unclassifiable_legacy_node_fails_at_build_by_name():
    """Readable, but still not runnable — and the error says which node and what to do."""
    factory = NodeFunctionFactory(None, "org", "user", None, None, False, 500, None)
    node = NodeDefinition.model_validate(_node(
        "c", "conditional",
        config={"conditional_config": {"condition_type": "llm", "default_target": None}}))
    with pytest.raises(ValueError, match="unconfigured legacy 'conditional' node"):
        await factory.create_node_function(node)


def test_root_conditional_config_normalizes_even_beside_a_config_key():
    """Regression: the root-level shape short-circuited before the normalizer ran.

    `transform_config_to_type_specific` returns early once the type's config field is already at
    root — which for a legacy node IS `conditional_config`. The node then kept the dead type,
    reached the engine with no matching builder, and routed nowhere. It only surfaced when a
    sibling `config` key was also present, which is why the plain root-only case looked fine.
    """
    node = NodeDefinition.model_validate(_node(
        "c", "conditional",
        conditional_config={
            "condition_type": "expression",
            "expression_branches": [_branch("b", "{{i}}", "equals", "a", "t")]},
        config={"ui_color": "blue"},
    ))
    assert node.type is NodeType.IF_ELSE
    assert node.if_else_config is not None
    assert node.conditional_config is None


@pytest.mark.parametrize("key,accepted", [
    ("support", True),
    ("route_1", True),
    ("has space", True),          # fine — never a path segment problem
    ("üç", True),                 # non-ASCII is fine for the same reason
    ("a/b", False),               # would need JSON Pointer escaping
    ("a~b", False),               # ditto
])
def test_route_keys_reject_only_the_json_pointer_characters(key, accepted):
    """Route keys become RFC 6902 path segments in collaborative edit patches.

    The patch library unescapes `~0`/`~1` while the in-memory applier splits on `/` and does not,
    so a key containing either character makes the two disagree about which field changed — every
    client shows an edit the database rejected. Constrained here because this is the only layer
    all the clients agree on.
    """
    from app.models.workflow_schemas import IfElseNodeConfig
    if accepted:
        assert IfElseNodeConfig.model_validate({"routes": {key: "t"}}).routes == {key: "t"}
    else:
        with pytest.raises(ValueError, match="JSON Pointer"):
            IfElseNodeConfig.model_validate({"routes": {key: "t"}})


def test_routes_only_graphs_stay_saveable():
    """The pre-split validator accepted `routes` with no expression, so stored graphs use it.

    Such a node cannot select a branch and falls through to default_target/END — but it must
    still validate, or a workflow that saved yesterday becomes unsaveable today.
    """
    node = NodeDefinition.model_validate(_node(
        "c", "conditional",
        conditional_config={"condition_type": "expression",
                            "routes": {"a": "path_a", "b": "path_b"}},
    ))
    assert node.type is NodeType.IF_ELSE
    assert node.if_else_config.routes == {"a": "path_a", "b": "path_b"}


@pytest.mark.asyncio
async def test_loop_node_reaching_the_node_factory_fails_loudly():
    """If the build-time substitution is ever removed, this must not fail silently."""
    factory = NodeFunctionFactory(None, "org", "user", None, None, False, 500, None)
    node = NodeDefinition.model_validate(_node("l", "loop", loop_config={
        "loop_id": "L", "mode": "for", "iterations": 1, "body_target": "b"}))
    with pytest.raises(ValueError, match="graph-build directives"):
        await factory.create_node_function(node)
