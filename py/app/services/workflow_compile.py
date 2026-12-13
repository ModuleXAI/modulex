"""The compile boundary: one place where a stored workflow record is validated.

Architecture v2 phase 2. Typed validation moves off the write path and onto this one, which is what
lets an engine change reinterpret stored records instead of migrating them. The `conditional` split
cost a data migration, a back-compat normalizer, a two-PR rollout and verification against 89 legacy
nodes — all of it because the stored form was validated the moment it was written.

Write time now WARNS. Compile time GATES: a record that does not compile cannot run or deploy.

Why per-node instead of per-document
------------------------------------
`WorkflowDefinition(**schema)` validates the whole document and raises on the first problem, so one
bad field kills everything. That is not hypothetical: **12 of 211 production workflows cannot be
parsed by our own schema right now** — 11 because a single `llm.model_id` is null, 1 because a
legacy `conditional_config` lacks its discriminator. The run path parses the same way, so those 12
are currently unrunnable, unsaveable, and report a Pydantic path instead of a sentence.

Validating each node on its own turns that into: this node is broken, here is which field, the rest
of the graph is still readable. The workflow still cannot run — a broken node is a broken node — but
it can be inspected, edited and repaired, and the composer can say what is wrong.
"""
from __future__ import annotations

from dataclasses import dataclass, field as dc_field
from typing import Any, Dict, List, Optional, Set, Tuple

from app.models.workflow_schemas import NON_EXECUTING_NODE_TYPES, TRIGGER_NODE_TYPES
from app.services.workflow_containers import (
    CONTAINER_TYPES,
    Container,
    derive_containers,
)
from app.services.workflow_graph_projection import (
    START_NODE_ID,
    edge_identity,
    project_schema,
)
from app.services.workflow_triggers import (
    explain_entry_failure,
    resolve_entry,
    trigger_nodes,
)
from app.services.workflow_state_derivation import (
    derive_state_fields,
    extract_state_overrides,
    stored_state_fields,
)

# Severity names are part of the contract with the composer and the canvas, which render them
# differently — an error blocks the run, a warning is advice.
ERROR = "error"
WARNING = "warning"


@dataclass
class Diagnostic:
    """One problem, addressed to whoever can fix it.

    `node_id` and `field` exist so a caller can point at the offending node on the canvas instead
    of printing a path and hoping the reader can decode it.
    """

    severity: str
    code: str
    message: str
    node_id: Optional[str] = None
    field: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
            "node_id": self.node_id,
            "field": self.field,
        }


@dataclass
class CompiledWorkflow:
    """The result of compiling a stored record."""

    nodes: List[Dict[str, Any]] = dc_field(default_factory=list)
    edges: List[Dict[str, Any]] = dc_field(default_factory=list)
    state_fields: Dict[str, Any] = dc_field(default_factory=dict)
    entry_point: str = START_NODE_ID
    diagnostics: List[Diagnostic] = dc_field(default_factory=list)
    # Resolved container bodies, keyed by container node id. The graph builder reads entry and
    # exits from here instead of re-deriving them, so the canvas, the layout engine and the
    # executor all act on one answer rather than three walks that can disagree.
    containers: Dict[str, Container] = dc_field(default_factory=dict)
    # Which trigger this compilation was rooted at, and every trigger the document declares. The
    # run records the first so its history can say how it started; the canvas reads the second.
    fired_trigger_id: Optional[str] = None
    trigger_ids: List[str] = dc_field(default_factory=list)

    @property
    def errors(self) -> List[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == ERROR]

    @property
    def warnings(self) -> List[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == WARNING]

    @property
    def ok(self) -> bool:
        """Whether this record can be run or deployed."""
        return not self.errors


# Node types whose configuration decides where the run goes next. For these a missing config is not
# a half-filled form — it produces a graph that cannot be built at all.
_ROUTING_TYPES = {"if_else", "llm_router", "loop"}


def compile_workflow(
    schema: Optional[Dict[str, Any]], fired_trigger_id: Optional[str] = None
) -> CompiledWorkflow:
    """Validate a stored record and produce what the graph builder needs.

    Never raises on the record's content: a malformed workflow comes back as diagnostics, because
    the caller almost always wants to show the author what is wrong rather than catch an exception.

    `fired_trigger_id` roots the graph at the trigger a run entered through. Omitting it is the
    AUTHORING view: every trigger is kept, so the canvas shows all the ways in and none of them is
    reported unreachable. A run passes it, and the document is reduced to that single entry — see
    `workflow_triggers.resolve_entry` for why the other triggers must be pruned rather than left
    unreachable.
    """
    schema = schema or {}
    triggers = trigger_nodes(schema)
    if triggers and fired_trigger_id:
        schema, fired_trigger_id = resolve_entry(schema, fired_trigger_id)

    result = CompiledWorkflow(entry_point=schema.get("entry_point") or START_NODE_ID)
    result.fired_trigger_id = fired_trigger_id
    result.trigger_ids = [t.get("id") for t in triggers if t.get("id")]

    node_rows, edge_rows = project_schema(schema)
    result.nodes = node_rows
    result.edges = edge_rows

    known_ids: Set[str] = {row["id"] for row in node_rows}
    raw_by_id = {
        n.get("id"): n for n in (schema.get("nodes") or []) if isinstance(n, dict) and n.get("id")
    }

    result.containers = derive_containers(node_rows, edge_rows)

    _validate_nodes(raw_by_id, result)
    _validate_edges(edge_rows, known_ids, result)
    _validate_containers(node_rows, result.containers, known_ids, result)
    # Derived BEFORE reachability: a body node is reached through its container, and that edge is
    # not one the author writes.
    result.edges = edge_rows + _container_edges(
        result.containers, edge_rows, {row["id"]: row for row in node_rows}
    )
    # Rooted at every trigger as well as `__start__` in the authoring view: a workflow whose only
    # entry is a trigger would otherwise report EVERY node unreachable, which is the same noise the
    # note exclusion above exists to avoid. A run has already been reduced to one entry, so its
    # roots collapse back to `__start__` alone.
    _flag_unreachable(node_rows, result.edges, result, roots=[START_NODE_ID] + result.trigger_ids)

    stored = stored_state_fields(schema)
    result.state_fields = derive_state_fields(
        # Nodes that produce no output are excluded, or a state field named after one would
        # advertise `{{myNote}}` / `{{myTrigger}}` as referenceable to both the canvas and the
        # composer, and every reference to it would resolve to nothing. Triggers matter here only
        # in the authoring view — a run has already pruned them.
        node_ids=[
            row["id"] for row in node_rows
            if (row.get("type") or "") not in NON_EXECUTING_NODE_TYPES | TRIGGER_NODE_TYPES
        ],
        input_parameters={k: v for k, v in stored.items() if k not in known_ids},
        state_overrides=extract_state_overrides(schema, known_ids),
    )
    return result


class WorkflowNotRunnable(Exception):
    """A stored record that cannot be run or deployed, with the reasons attached.

    Exists so the compile boundary can be the gate the module docstring claims it is. Before this,
    `compile_workflow` was reachable only from the composer's write path: every run — the run
    endpoint, the scheduler, the MCP gateway, a project's runtime — parsed the whole document with
    `WorkflowDefinition(**schema)` and surfaced whatever Pydantic said first.

    That is why the 12 production workflows which cannot be parsed report a location like
    `nodes.3.llm_config.llm.model_id` instead of naming the node. The acceptance set is identical
    either way — compile rejects exactly the same records — so this changes nothing about WHAT
    runs, only about whether the author can act on the answer.
    """

    def __init__(self, diagnostics: List[Diagnostic]):
        self.diagnostics = diagnostics
        super().__init__(self.summary())

    def summary(self) -> str:
        if not self.diagnostics:
            return "This workflow cannot run."
        lines = []
        for diagnostic in self.diagnostics:
            where = diagnostic.node_id or "workflow"
            if diagnostic.field:
                where = f"{where}.{diagnostic.field}"
            lines.append(f"{where}: {diagnostic.message}")
        return "This workflow cannot run. " + " | ".join(lines)

    def as_dict(self) -> Dict[str, Any]:
        return {"error": self.summary(), "diagnostics": [d.as_dict() for d in self.diagnostics]}


def load_runnable_definition(
    schema: Optional[Dict[str, Any]], fired_trigger_id: Optional[str] = None
):
    """Gate a stored record and hand back the typed definition, discarding the resolved entry.

    The common case: a caller that does not write a run row does not care which trigger was
    selected. Use :func:`load_runnable_entry` when it does.
    """
    definition, _ = load_runnable_entry(schema, fired_trigger_id)
    return definition


def load_runnable_entry(
    schema: Optional[Dict[str, Any]], fired_trigger_id: Optional[str] = None
) -> Tuple[Any, Optional[str]]:
    """Gate a stored record, then hand back the typed definition the engine consumes.

    Compile first so the failure is a sentence naming a node and a field; parse second so the
    caller still receives exactly the `WorkflowDefinition` it received before. The second step
    cannot realistically fail once the first passed — per-node validation runs the same
    `NodeDefinition` constructor — but it is not asserted to be impossible: anything document-level
    that only the whole-document parse checks still raises from here, unchanged.

    This is also where a trigger is resolved, because it is the one seam every run already passes
    through. The engine is then never handed a trigger node at all: the fired one has collapsed
    into `__start__` and the rest are gone. Doing it anywhere else would mean every run path
    remembering to, and a path that forgot would fail with "Unsupported node type" three layers
    down from the thing it forgot.

    The resolved id comes back with the definition because a caller cannot otherwise learn it: a
    workflow with one trigger is entered without naming it, so the run row would have no way to
    record which node started it except by re-deriving the selection and hoping the two agree.
    """
    from app.models.workflow_schemas import WorkflowDefinition

    schema = schema or {}
    triggers = trigger_nodes(schema)
    if triggers:
        requested = fired_trigger_id
        schema, fired_trigger_id = resolve_entry(schema, fired_trigger_id)
        if fired_trigger_id is None:
            # No entry could be resolved. Guessing would start the run somewhere the author did not
            # intend, which is worse than refusing — and `explain_entry_failure` can say which of
            # the four causes this was, so the answer is actionable rather than merely correct.
            code, message, node_id = explain_entry_failure(schema, requested)
            raise WorkflowNotRunnable([Diagnostic(ERROR, code, message, node_id=node_id)])

    compiled = compile_workflow(schema, fired_trigger_id=fired_trigger_id)
    if not compiled.ok:
        raise WorkflowNotRunnable(compiled.errors)
    return WorkflowDefinition(**schema), fired_trigger_id


def _validate_nodes(raw_by_id: Dict[str, Dict[str, Any]], result: CompiledWorkflow) -> None:
    """Type-check each node independently so one bad node cannot hide the rest."""
    from app.models.workflow_schemas import NodeDefinition

    for node_id, raw in raw_by_id.items():
        node_type = raw.get("type")
        if not node_type:
            result.diagnostics.append(
                Diagnostic(ERROR, "node.missing_type", "Node has no type.", node_id=node_id)
            )
            continue
        try:
            NodeDefinition(**raw)
        except Exception as exc:
            for detail in _pydantic_details(exc):
                result.diagnostics.append(
                    Diagnostic(
                        ERROR,
                        "node.invalid_config",
                        detail["message"],
                        node_id=node_id,
                        field=detail["field"],
                    )
                )


def _validate_edges(
    edge_rows: List[Dict[str, Any]], known_ids: Set[str], result: CompiledWorkflow
) -> None:
    for edge in edge_rows:
        for role, key in (("source", "source_node_id"), ("target", "target_node_id")):
            ref = edge[key]
            if ref == START_NODE_ID or ref in known_ids:
                continue
            result.diagnostics.append(
                Diagnostic(
                    ERROR,
                    "edge.unknown_node",
                    f"Edge {role} {ref!r} is not a node in this workflow.",
                    node_id=edge["source_node_id"],
                )
            )


def _validate_containers(
    node_rows: List[Dict[str, Any]],
    containers: Dict[str, Container],
    known_ids: Set[str],
    result: CompiledWorkflow,
) -> None:
    """Check what membership can get wrong that a pair of endpoint ids could not.

    The old shape had one failure mode — an id that names the wrong node — and it failed silently.
    Membership has more failure modes and every one of them is nameable, which is the trade this
    phase is making: a louder, earlier error in exchange for a class of bug that used to surface
    as "the loop ran once and stopped".
    """
    by_id = {row["id"]: row for row in node_rows}

    for row in node_rows:
        parent = row.get("parent_id")
        if not parent:
            continue
        node_id = row["id"]
        if parent == node_id:
            result.diagnostics.append(
                Diagnostic(
                    ERROR, "container.self_parent",
                    "Node is its own container.", node_id=node_id, field="parent_id",
                )
            )
        elif parent not in known_ids:
            result.diagnostics.append(
                Diagnostic(
                    ERROR, "container.unknown_parent",
                    f"Container {parent!r} is not a node in this workflow.",
                    node_id=node_id, field="parent_id",
                )
            )
        elif (by_id[parent].get("type") or "") not in CONTAINER_TYPES:
            result.diagnostics.append(
                Diagnostic(
                    ERROR, "container.parent_not_container",
                    f"Node {parent!r} is a {by_id[parent].get('type') or 'typeless'} node and "
                    "cannot contain other nodes.",
                    node_id=node_id, field="parent_id",
                )
            )

    _flag_nesting_cycles(node_rows, known_ids, result)

    for container in containers.values():
        node = by_id.get(container.id, {})
        config = node.get("config") or {}

        if container.is_empty:
            result.diagnostics.append(
                Diagnostic(
                    ERROR, "container.empty",
                    f"{container.type} node has no body. Give its body nodes "
                    f"parent_id={container.id!r}.",
                    node_id=container.id,
                )
            )
            continue

        # A loop routes to exactly one node per iteration, so a body with two heads has no
        # defined start.
        if container.extra_entries:
            heads = ", ".join(repr(h) for h in [container.entry] + container.extra_entries)
            result.diagnostics.append(
                Diagnostic(
                    ERROR, "container.multiple_entries",
                    f"{container.type} body starts at more than one node ({heads}). Connect them "
                    "in sequence, or move all but one out of the container.",
                    node_id=container.id,
                )
            )

        exit_target = config.get("exit_target")
        if exit_target and exit_target in set(container.members):
            result.diagnostics.append(
                Diagnostic(
                    ERROR, "container.exit_inside_body",
                    f"exit_target {exit_target!r} is inside this {container.type}'s own body, so "
                    "leaving would re-enter it.",
                    node_id=container.id, field="exit_target",
                )
            )

        for member in container.breaks:
            result.diagnostics.append(
                Diagnostic(
                    WARNING, "container.break_edge",
                    f"Node {member!r} routes out of the {container.type} directly. It will not "
                    f"return to {container.id!r}, so iteration state stops updating there.",
                    node_id=member,
                )
            )

        if not container.explicit and container.members:
            result.diagnostics.append(
                Diagnostic(
                    WARNING, "container.legacy_body",
                    f"{container.type} body is inferred from body_target/body_end. Set "
                    f"parent_id={container.id!r} on its body nodes instead.",
                    node_id=container.id,
                )
            )


def _flag_nesting_cycles(
    node_rows: List[Dict[str, Any]], known_ids: Set[str], result: CompiledWorkflow
) -> None:
    """A parent chain that loops would make "what is inside this container" unanswerable.

    Not reachable through the editor today, but a cycle here is the difference between a
    diagnostic and an infinite loop in every consumer that walks membership.
    """
    parent_of = {
        row["id"]: row["parent_id"]
        for row in node_rows
        if row.get("parent_id") and row["parent_id"] in known_ids and row["parent_id"] != row["id"]
    }
    for start in parent_of:
        seen: Set[str] = set()
        current: Optional[str] = start
        while current in parent_of:
            if current in seen:
                result.diagnostics.append(
                    Diagnostic(
                        ERROR, "container.nesting_cycle",
                        "Container nesting forms a cycle.", node_id=start, field="parent_id",
                    )
                )
                break
            seen.add(current)
            current = parent_of[current]


def _container_edges(
    containers: Dict[str, Container],
    declared: List[Dict[str, Any]],
    by_id: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """The edges a container implies but nobody writes.

    Deriving these is the point of the phase. The cycle edge in particular was authored by hand
    before, which is why a body with two tails could only ever wire one of them — the author had a
    single `body_end` field to say it with.

    `exit_target` is derived here too:

      loop — the controller decides each pass, so the exit leaves the CONTAINER (`exit` port).

    Without this a canvas that (correctly) refuses to author container edges has nothing to draw
    from a loop to whatever runs after it, and the exit target is reported unreachable on every
    well-formed container.
    """
    existing = {
        (e["source_node_id"], e.get("source_port") or "out", e["target_node_id"]) for e in declared
    }
    derived: List[Dict[str, Any]] = []

    def add(source: str, port: str, target: str) -> None:
        if (source, port, target) in existing:
            return  # the author drew it; deriving it again would duplicate the edge
        existing.add((source, port, target))
        derived.append(
            {
                "id": edge_identity(source, port, target),
                "source_node_id": source,
                "source_port": port,
                "target_node_id": target,
                "target_port": "in",
                "derived": True,
            }
        )

    for container in containers.values():
        heads = [h for h in [container.entry] + container.extra_entries if h]
        for head in heads:
            add(container.id, "body", head)

        exit_target = (by_id.get(container.id, {}).get("config") or {}).get("exit_target")
        # `__end__` is the workflow terminating, not a node — there is nothing to point at.
        reachable_exit = exit_target if exit_target and exit_target in by_id else None

        if container.type == "loop":
            for tail in container.exits:
                add(tail, "out", container.id)
            if reachable_exit:
                add(container.id, "exit", reachable_exit)
        elif reachable_exit:
            for tail in container.exits:
                add(tail, "out", reachable_exit)
    return derived


def _flag_unreachable(
    node_rows: List[Dict[str, Any]],
    edge_rows: List[Dict[str, Any]],
    result: CompiledWorkflow,
    roots: Optional[List[str]] = None,
) -> None:
    """A node with no path from the entry point never runs.

    A WARNING, not an error, and deliberately so: building the destinations before the routing node
    that wires them is the documented authoring order, so a half-built workflow is briefly full of
    unreachable nodes. Failing there would make the correct order impossible to follow.
    """
    if not node_rows:
        return
    adjacency: Dict[str, List[str]] = {}
    for edge in edge_rows:
        adjacency.setdefault(edge["source_node_id"], []).append(edge["target_node_id"])

    reachable: Set[str] = set()
    stack = list(roots or [START_NODE_ID])
    while stack:
        current = stack.pop()
        for nxt in adjacency.get(current, []):
            if nxt not in reachable:
                reachable.add(nxt)
                stack.append(nxt)

    for row in node_rows:
        node_type = row.get("type") or ""
        if node_type in NON_EXECUTING_NODE_TYPES:
            # An annotation has no path from anywhere by design. Reporting it as unreachable would
            # make every commented workflow permanently warn about its own comments.
            continue
        if node_type in TRIGGER_NODE_TYPES:
            # A trigger IS an entry point. In the authoring view every trigger is kept, and only
            # one of them can be downstream of `__start__`, so this would flag the rest.
            continue
        if row["id"] not in reachable:
            result.diagnostics.append(
                Diagnostic(
                    WARNING,
                    "node.unreachable",
                    f"Node {row['name'] or row['id']!r} has no path from the workflow start.",
                    node_id=row["id"],
                )
            )


def _pydantic_details(exc: Exception) -> List[Dict[str, str]]:
    """Turn a Pydantic ValidationError into one readable diagnostic per underlying problem.

    Falls back to the raw string for anything that is not a ValidationError, so an unexpected
    exception type still reaches the author rather than being swallowed.
    """
    errors = getattr(exc, "errors", None)
    if not callable(errors):
        return [{"field": None, "message": str(exc)}]
    details = []
    for err in errors():
        location = ".".join(str(part) for part in err.get("loc", ()))
        details.append({"field": location or None, "message": err.get("msg") or str(exc)})
    return details or [{"field": None, "message": str(exc)}]
