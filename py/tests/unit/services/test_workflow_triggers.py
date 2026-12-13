"""Triggers: the ways a run can begin, as a first-class node category.

The design note for this phase said non-fired triggers could simply be left unreachable, because
"our existing unreachable-node handling already covers this, no new mechanism". That is wrong, and
the failure is severe enough to be the first thing pinned here.

Two triggers pointing at the same first node give it TWO predecessors. The graph builder wraps a
multi-predecessor node in a fan-in guard that waits for ALL of them, and the trigger that did not
fire can never execute — so the workflow does not skip the unused entry point, it **hangs on its
first step**, forever, having emitted nothing. Pruning is what makes the predecessor map honest.

The second load-bearing decision is that a trigger does not declare a payload schema. It MAPS its
event onto the workflow's already-declared input parameters, so `set_workflow_input_parameters`
stays the single contract that Projects, the MCP server, deployments and the sub-workflow node all
read — and a caller cannot invent a state key by adding a field to their payload.
"""
from __future__ import annotations

import pytest

from app.models.workflow_schemas import TRIGGER_NODE_TYPES, WorkflowDefinition
from app.services.workflow_compile import compile_workflow
from app.services.workflow_triggers import (
    build_event_state,
    resolve_entry,
    select_trigger,
    trigger_nodes,
)


def _step(node_id):
    return {"id": node_id, "type": "transformer", "x": 0, "y": 0,
            "transformer_config": {"source": "{{payload}}", "operations": []}}


def _trigger(node_id, node_type="manual_trigger", **config):
    from app.models.workflow_schemas import NODE_TYPE_TO_CONFIG_FIELD

    return {"id": node_id, "type": node_type, "x": 0, "y": 0,
            NODE_TYPE_TO_CONFIG_FIELD[node_type]: config}


def _two_entry_schema():
    return {
        "nodes": [
            _trigger("t_manual"),
            _trigger("t_hook", "webhook_trigger"),
            _step("first"),
            _step("second"),
        ],
        "edges": [
            {"source": "t_manual", "target": "first"},
            {"source": "t_hook", "target": "first"},
            {"source": "first", "target": "second"},
        ],
    }


# --------------------------------------------------------------------------- the hang

def test_the_unfired_trigger_is_pruned_so_the_first_step_has_one_predecessor():
    """THE fix. Left in place, `first` waits for a predecessor that can never run and the workflow
    hangs at step one — which looks nothing like "an unused trigger was ignored"."""
    reduced, fired = resolve_entry(_two_entry_schema(), "t_hook")

    assert fired == "t_hook"
    incoming = [e for e in reduced["edges"] if e["target"] == "first"]
    assert len(incoming) == 1
    assert incoming[0]["source"] == "__start__"


def test_the_pruned_trigger_leaves_no_node_and_no_edge_behind():
    reduced, _ = resolve_entry(_two_entry_schema(), "t_hook")

    ids = {n["id"] for n in reduced["nodes"]}
    assert "t_manual" not in ids
    assert not [e for e in reduced["edges"] if "t_manual" in (e["source"], e["target"])]


def test_the_fired_trigger_collapses_into_the_virtual_start():
    """Rather than teaching the engine a second notion of where a run begins. Everything
    downstream — the START mapping, the predecessor map's special-casing, every stored `__start__`
    edge — keeps working untouched."""
    reduced, _ = resolve_entry(_two_entry_schema(), "t_manual")

    assert "t_manual" not in {n["id"] for n in reduced["nodes"]}
    assert {"source": "__start__", "target": "first"} in reduced["edges"]


def test_an_edge_drawn_into_a_trigger_is_dropped():
    """It is not a path a run takes, and keeping it would make the entry look like an ordinary
    node with an upstream."""
    schema = {
        "nodes": [_trigger("t"), _step("a")],
        "edges": [{"source": "t", "target": "a"}, {"source": "a", "target": "t"}],
    }
    reduced, _ = resolve_entry(schema, "t")
    assert not [e for e in reduced["edges"] if e["target"] == "t"]


# --------------------------------------------------------------------------- selection

def test_a_workflow_with_no_triggers_is_returned_untouched():
    """What makes this safe in front of every existing workflow: the virtual start is still the
    entry and nothing about the graph changes."""
    schema = {"nodes": [_step("a")], "edges": [{"source": "__start__", "target": "a"}]}
    reduced, fired = resolve_entry(schema)

    assert fired is None
    assert reduced == schema


def test_a_single_trigger_needs_no_naming():
    schema = {"nodes": [_trigger("only"), _step("a")],
              "edges": [{"source": "only", "target": "a"}]}
    assert select_trigger(schema)["id"] == "only"


def test_several_triggers_and_no_id_refuses_to_guess():
    """A run that began somewhere the author did not intend is worse than one that will not
    start."""
    assert select_trigger(_two_entry_schema()) is None


def test_a_disabled_trigger_is_not_selectable():
    schema = {"nodes": [_trigger("off", enabled=False), _step("a")],
              "edges": [{"source": "off", "target": "a"}]}
    assert select_trigger(schema) is None


def test_an_unknown_fired_id_selects_nothing_rather_than_falling_back():
    assert select_trigger(_two_entry_schema(), "does-not-exist") is None


# --------------------------------------------------------------------------- the mapping

def test_the_event_is_mapped_onto_declared_inputs():
    schema = {
        "nodes": [_trigger("t", "webhook_trigger",
                           input_mapping={"email": "{{event.body.email}}", "source": "webhook"})],
        "edges": [],
    }
    assert build_event_state(schema, "t", {"body": {"email": "a@b.c"}}) == {
        "email": "a@b.c", "source": "webhook"
    }


def test_an_unmapped_field_never_reaches_state():
    """The point of the adapter. A caller must not be able to invent a state key by adding a field
    to their payload — the workflow's inputs stay exactly what it declared."""
    schema = {
        "nodes": [_trigger("t", "webhook_trigger", input_mapping={"email": "{{event.body.email}}"})],
        "edges": [],
    }
    state = build_event_state(schema, "t", {"body": {"email": "a@b.c", "is_admin": True}})

    assert state == {"email": "a@b.c"}
    assert "is_admin" not in state


def test_a_trigger_with_no_mapping_contributes_nothing():
    schema = {"nodes": [_trigger("t")], "edges": []}
    assert build_event_state(schema, "t", {"anything": 1}) == {}


# --------------------------------------------------------------------------- compile

def test_the_authoring_view_keeps_every_trigger_and_flags_none_of_them():
    """The canvas must show all the ways in. Only one can be downstream of `__start__`, so
    reachability roots at the triggers too — otherwise every entry but one is reported broken."""
    compiled = compile_workflow(_two_entry_schema())

    assert set(compiled.trigger_ids) == {"t_manual", "t_hook"}
    assert compiled.fired_trigger_id is None
    unreachable = {d.node_id for d in compiled.diagnostics if d.code == "node.unreachable"}
    assert not unreachable & {"t_manual", "t_hook", "first", "second"}


def test_a_run_compiles_to_the_single_entry_it_fired_from():
    compiled = compile_workflow(_two_entry_schema(), fired_trigger_id="t_hook")

    assert compiled.fired_trigger_id == "t_hook"
    assert {n["id"] for n in compiled.nodes} == {"first", "second"}
    assert compiled.ok, [d.as_dict() for d in compiled.errors]


def test_a_trigger_workflow_still_validates_its_ordinary_nodes():
    schema = _two_entry_schema()
    schema["nodes"].append({"id": "broken", "type": "llm", "x": 0, "y": 0,
                            "llm_config": {"prompt": "x", "llm": {
                                "integration_name": "i", "provider_id": "p", "model_id": None}}})
    compiled = compile_workflow(schema)

    assert not compiled.ok
    assert {d.node_id for d in compiled.errors} == {"broken"}


@pytest.mark.parametrize("node_type", sorted(TRIGGER_NODE_TYPES))
def test_every_trigger_type_parses_and_is_recognised(node_type):
    schema = {"nodes": [_trigger("t", node_type, **_minimal_config(node_type))],
              "edges": []}
    WorkflowDefinition.model_validate({
        "metadata": {"name": "t"}, "state_schema": {"fields": {}}, **schema
    })
    assert [n["id"] for n in trigger_nodes(schema)] == ["t"]


def _minimal_config(node_type):
    if node_type == "schedule_trigger":
        return {"schedule_type": "interval", "interval_seconds": 300}
    return {}


# --------------------------------------------------------------------------- reaching the engine

@pytest.mark.asyncio
async def test_a_workflow_with_a_trigger_can_actually_be_built():
    """Regression for the shape this feature shipped in first: trigger nodes were authorable and
    every registry accepted them, but nothing on the run path resolved the entry — so the trigger
    reached the node factory and every workflow containing one failed with "Unsupported node
    type". The types existed and the feature did not."""
    from types import SimpleNamespace

    from app.services import checkpointer_service
    from app.services.workflow_compile import load_runnable_definition
    from app.services.workflow_engine import WorkflowBuilder

    async def _no_checkpointer(_bind):
        return None

    checkpointer_service.get_checkpointer = _no_checkpointer

    definition = load_runnable_definition({
        "metadata": {"name": "t"}, "state_schema": {"fields": {}},
        "nodes": [_trigger("t1"), _step("first")],
        "edges": [{"source": "t1", "target": "first"}],
    })
    builder = WorkflowBuilder(db=SimpleNamespace(bind=None), organization_id="o", user_id="u")
    graph = (await builder.build_workflow(definition)).builder

    assert "first" in graph.nodes
    assert "t1" not in graph.nodes


def test_the_run_gate_resolves_a_single_trigger_without_being_told():
    """A workflow with one way in should not require the caller to name it."""
    from app.services.workflow_compile import load_runnable_definition

    definition = load_runnable_definition({
        "metadata": {"name": "t"}, "state_schema": {"fields": {}},
        "nodes": [_trigger("only"), _step("first")],
        "edges": [{"source": "only", "target": "first"}],
    })

    assert [n.id for n in definition.nodes] == ["first"]
    assert [(e.source, e.target) for e in definition.edges] == [("__start__", "first")]


def test_the_run_gate_refuses_an_ambiguous_entry_and_names_the_choices():
    """Guessing would start the run somewhere the author did not intend. The message lists the
    actual ids, so it is answerable rather than merely correct."""
    from app.services.workflow_compile import WorkflowNotRunnable, load_runnable_definition

    with pytest.raises(WorkflowNotRunnable) as excinfo:
        load_runnable_definition({
            "metadata": {"name": "t"}, "state_schema": {"fields": {}},
            **_two_entry_schema(),
        })

    summary = excinfo.value.summary()
    assert "t_manual" in summary and "t_hook" in summary


def test_a_workflow_with_no_triggers_is_unaffected_by_the_gate():
    """Every workflow in production today. The gate must be invisible to them."""
    from app.services.workflow_compile import load_runnable_definition

    definition = load_runnable_definition({
        "metadata": {"name": "t"}, "state_schema": {"fields": {}},
        "nodes": [_step("a")],
        "edges": [{"source": "__start__", "target": "a"}],
    })
    assert [n.id for n in definition.nodes] == ["a"]


def test_a_trigger_is_not_advertised_as_a_referenceable_value():
    """Same reasoning as a note: it produces no output, so `{{t1}}` would resolve to nothing."""
    compiled = compile_workflow({
        "nodes": [_trigger("t1"), _step("a")],
        "edges": [{"source": "t1", "target": "a"}],
    })

    assert "a" in compiled.state_fields
    assert "t1" not in compiled.state_fields


def test_the_run_records_which_trigger_fired():
    """`trigger_type` says which CALLER started the run; it cannot say which of three webhooks
    did. Without this column a run history cannot answer the first question anyone asks of a
    workflow with more than one way in."""
    from app.models.workflow_run import WorkflowRun

    assert "trigger_node_id" in {c.name for c in WorkflowRun.__table__.columns}


# --------------------------------------------------------------------------- why it refused

# Four different mistakes used to arrive at one message — "the run did not say which one fired" —
# which was actively wrong for three of them. A caller who named a trigger DID say; an author who
# switched off their only entry point has a different problem entirely. The message decides where
# each of them looks next, so each case is pinned separately.

def _entry_failure(schema, fired_trigger_id=None):
    from app.services.workflow_compile import WorkflowNotRunnable, load_runnable_definition

    with pytest.raises(WorkflowNotRunnable) as excinfo:
        load_runnable_definition(
            {"metadata": {"name": "t"}, "state_schema": {"fields": {}}, **schema},
            fired_trigger_id,
        )
    return excinfo.value.diagnostics[0]


def test_naming_a_trigger_that_does_not_exist_says_so():
    diagnostic = _entry_failure(_two_entry_schema(), "t_nonexistent")

    assert diagnostic.code == "trigger.unknown_entry"
    assert "t_nonexistent" in diagnostic.message
    # The real ids, so the caller can see what they should have sent.
    assert "t_manual" in diagnostic.message and "t_hook" in diagnostic.message


def test_naming_a_trigger_that_is_switched_off_says_so_and_points_at_it():
    schema = {
        "nodes": [_trigger("t_manual"), _trigger("t_hook", "webhook_trigger", enabled=False),
                  _step("first")],
        "edges": [{"source": "t_manual", "target": "first"},
                  {"source": "t_hook", "target": "first"}],
    }
    diagnostic = _entry_failure(schema, "t_hook")

    assert diagnostic.code == "trigger.disabled_entry"
    # Named, so a canvas can highlight the node instead of printing a sentence about it.
    assert diagnostic.node_id == "t_hook"


def test_switching_off_the_only_way_in_is_reported_as_that_and_not_as_ambiguity():
    """The workflow has exactly one entry point, so "which one fired?" is a nonsense question to
    put to its author."""
    schema = {
        "nodes": [_trigger("only", enabled=False), _step("first")],
        "edges": [{"source": "only", "target": "first"}],
    }
    diagnostic = _entry_failure(schema)

    assert diagnostic.code == "trigger.disabled_entry"
    assert diagnostic.node_id == "only"
    assert "ambiguous" not in diagnostic.message.lower()


def test_several_live_entries_and_no_choice_is_still_ambiguity():
    diagnostic = _entry_failure(_two_entry_schema())

    assert diagnostic.code == "trigger.ambiguous_entry"
    assert "t_manual" in diagnostic.message and "t_hook" in diagnostic.message


def test_a_disabled_trigger_is_not_counted_among_the_choices():
    """It cannot fire, so offering it as an answer to "which one?" sends the reader to a node that
    would not have helped."""
    schema = {
        "nodes": [_trigger("a"), _trigger("b", "webhook_trigger"),
                  _trigger("c", "api_trigger", enabled=False), _step("first")],
        "edges": [{"source": "a", "target": "first"},
                  {"source": "b", "target": "first"},
                  {"source": "c", "target": "first"}],
    }
    diagnostic = _entry_failure(schema)

    assert diagnostic.code == "trigger.ambiguous_entry"
    assert "c" not in diagnostic.message.split("(", 1)[1].split(")", 1)[0].split(", ")


# --------------------------------------------------------------------------- recording the entry

def test_the_gate_hands_back_the_trigger_it_resolved():
    """A workflow with one trigger is entered without naming it, so the run row would otherwise
    have no way to record which node started it except by re-deriving the choice and hoping the
    two agree."""
    from app.services.workflow_compile import load_runnable_entry

    _definition, fired = load_runnable_entry({
        "metadata": {"name": "t"}, "state_schema": {"fields": {}},
        "nodes": [_trigger("only"), _step("first")],
        "edges": [{"source": "only", "target": "first"}],
    })

    assert fired == "only"


def test_a_workflow_with_no_triggers_resolves_to_no_entry():
    """Every workflow that exists today. It keeps the virtual `__start__` and records nothing,
    which is what makes the column safe to add in front of them."""
    from app.services.workflow_compile import load_runnable_entry

    _definition, fired = load_runnable_entry({
        "metadata": {"name": "t"}, "state_schema": {"fields": {}},
        "nodes": [_step("first")], "edges": [],
    })

    assert fired is None


# --------------------------------------------------------------------------- the mapping applies

# `input_mapping` is on the shared base, so the palette serves an editor for it on ALL FOUR
# triggers. For a long time exactly one path read it: a schedule or a manual run rendered the
# editor, accepted what the author typed, and dropped it. These pin that it is honoured wherever
# it is offered.

def test_an_empty_mapping_leaves_the_input_exactly_as_it_was():
    """The safety property. Every workflow in existence has no trigger at all, so this is the case
    that must not change."""
    from app.services.workflow_triggers import apply_trigger_mapping

    base = {"email": "a@b.c"}
    assert apply_trigger_mapping(None, None, {"anything": 1}, base) == base


def test_the_event_supplements_the_input_a_run_already_had():
    from app.services.workflow_triggers import apply_trigger_mapping

    schema = {"nodes": [_trigger("t", input_mapping={"who": "{{event.user_id}}"})], "edges": []}
    result = apply_trigger_mapping(schema, "t", {"user_id": "u-1"}, {"email": "a@b.c"})

    assert result == {"email": "a@b.c", "who": "u-1"}


def test_the_event_wins_a_collision_because_it_describes_this_firing():
    """A configured default describes every run; the event describes the one happening now."""
    from app.services.workflow_triggers import apply_trigger_mapping

    schema = {"nodes": [_trigger("t", input_mapping={"at": "{{event.fired_at}}"})], "edges": []}
    result = apply_trigger_mapping(schema, "t", {"fired_at": "now"}, {"at": "configured"})

    assert result["at"] == "now"


def test_an_unmapped_event_field_still_cannot_reach_state():
    """The adapter's whole point: a caller must not be able to invent a state key by adding a
    field to their payload."""
    from app.services.workflow_triggers import apply_trigger_mapping

    schema = {"nodes": [_trigger("t", input_mapping={"who": "{{event.user_id}}"})], "edges": []}
    result = apply_trigger_mapping(schema, "t", {"user_id": "u", "is_admin": True}, {})

    assert "is_admin" not in result


@pytest.mark.parametrize("module_path", [
    "app/api/workflows.py",                    # manual_trigger / api_trigger
    "app/workers/tasks/scheduler_tasks.py",    # schedule_trigger
])
def test_every_trigger_surface_applies_the_mapping(module_path):
    """The webhook builds its input from the mapping alone and so is checked by its own tests;
    these two already have input of their own and must layer the event over it."""
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[3]
    source = (root / module_path).read_text()

    assert "apply_trigger_mapping(" in source, (
        f"{module_path} renders an input_mapping editor it never reads"
    )
