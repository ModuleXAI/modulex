"""
Composer Tools for DeepAgent

Tools for workflow analysis, modification, and validation.
These tools are used by the main composer agent and its subagents.
"""
import asyncio
import copy
import json
import logging
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Literal, get_args
from pydantic import ValidationError
import uuid
import secrets
import string
import jsonpatch  # RFC 6902 JSON Patch

from ..ai_knowledge import get_ai_knowledge_service
from ...models.workflow_schemas import (
    CONTAINER_NODE_TYPES,
    LEGACY_CONDITIONAL_NODE_TYPE,
    NODE_TYPE_TO_CONFIG_FIELD,
    ROUTING_NODE_TYPES,
    UNARY_OPERATORS,
    ComparisonOperator,
    WorkflowDefinition,
)

logger = logging.getLogger(__name__)

# Per-workflow asyncio locks — serialize all write tool calls for a given
# workflow within the same event loop.  LangGraph's ToolNode may run
# parallel tool calls from one LLM response concurrently.  Without
# serialization, concurrent read-modify-write cycles on the same JSONB
# column cause lost updates (the last writer overwrites earlier writes).
#
# A plain asyncio.Lock is correct here because no write function calls
# another write function anymore (_add_node_with_config was rewritten as
# a single-transaction operation).
_workflow_write_locks: Dict[str, asyncio.Lock] = {}


def _get_write_lock(wf_id: str) -> asyncio.Lock:
    """Return (creating if needed) the asyncio.Lock for a workflow."""
    if wf_id not in _workflow_write_locks:
        _workflow_write_locks[wf_id] = asyncio.Lock()
    return _workflow_write_locks[wf_id]


# Node ID format matching frontend canvas (nanoid-like)
_NODE_ID_ALPHABET = string.ascii_letters + string.digits
_NODE_ID_LENGTH = 20

# The types a workflow input parameter may declare, and the value each starts at.
#
# Module level, not function level. These were locals inside the v1 tool that declared input
# parameters, while the tool that VALIDATES them lives elsewhere and read them anyway — legal
# Python only because the two happened to sit in one closure. Retiring the v1 tool deleted the
# definitions and left the reads, which Python resolves at call time: the module imported fine, the
# tool bound fine, and every attempt to set an input parameter died with a NameError.
_INPUT_PARAM_ALLOWED_TYPES = {
    "string", "integer", "number", "boolean", "array", "object",
}
_INPUT_PARAM_EMPTY_DEFAULTS: Dict[str, Any] = {
    "string": "",
    "integer": 0,
    "number": 0,
    "boolean": False,
    "array": [],
    "object": {},
}


def generate_node_id() -> str:
    """
    Generate a unique node ID matching the frontend canvas format.

    Format: 20 alphanumeric characters + trailing dash
    Example: jxoRENN2kyvNBYmpwZ5y-

    This matches the IDs generated when nodes are added via drag-drop on canvas.
    """
    return ''.join(secrets.choice(_NODE_ID_ALPHABET) for _ in range(_NODE_ID_LENGTH)) + '-'


def is_valid_node_id(node_id: str) -> bool:
    """
    Check if a node ID is in the correct format (nanoid-like).

    Valid format: 20 alphanumeric chars + dash at end
    Invalid: snake_case like 'research_node', 'analyze_data'
    """
    if not node_id or len(node_id) != 21:
        return False
    if not node_id.endswith('-'):
        return False
    prefix = node_id[:-1]
    return all(c in _NODE_ID_ALPHABET for c in prefix)


# Root-level config keys that should ONLY exist inside node["config"].
# If found at root level of a node, they are duplicates created by
# WS echo commits and must be stripped.
# Which inputs each Files-node operation actually uses. Module-level rather than buried in the
# add_files_node closure so it can be tested directly against FilesNodeConfig — the two MUST agree,
# or the agent builds nodes that are rejected when the workflow is saved.
FILES_NODE_REQUIRED_FIELDS = {
    "read": ["file_id"],
    "list": [],  # discovery — both of its inputs are optional
    "get_content": ["file_id"],
    "write": ["file_name", "content"],
    "append": ["file_id", "content"],
}


def build_files_node_config(
    operation: str,
    *,
    file_id: Optional[str] = None,
    file_name: Optional[str] = None,
    content: Optional[str] = None,
    folder_id: Optional[str] = None,
    limit: Optional[str] = None,
) -> Dict[str, Any]:
    """Assemble a files_config carrying ONLY the keys this operation uses.

    A stray `file_name` on a read would be ignored by the executor but would sit in the saved
    schema looking meaningful — and would show up in the canvas config panel as if it mattered.
    """
    supplied = {"file_id": file_id, "file_name": file_name, "content": content}
    config: Dict[str, Any] = {"operation": operation}
    for key in FILES_NODE_REQUIRED_FIELDS[operation]:
        config[key] = supplied[key]
    if operation in ("write", "list") and folder_id:
        config["folder_id"] = folder_id
    if operation == "list" and limit is not None:
        config["limit"] = str(limit)
    return config


def missing_files_node_fields(
    operation: str,
    *,
    file_id: Optional[str] = None,
    file_name: Optional[str] = None,
    content: Optional[str] = None,
) -> List[str]:
    """Which required inputs this operation is missing.

    `content` only has to be PRESENT — "" is a legitimate value (write an empty file), and
    rejecting it would confuse an empty upstream result with an unconfigured node. Identifiers
    must be non-blank.
    """
    supplied = {"file_id": file_id, "file_name": file_name, "content": content}
    return [
        key for key in FILES_NODE_REQUIRED_FIELDS[operation]
        if (supplied[key] is None) or (key != "content" and not str(supplied[key]).strip())
    ]


# Derived, not enumerated. The hand-written version silently went stale the moment a type was
# added: its config was the only one served at the root while every other type was normalised to
# nested — which is precisely the divergence _sanitize_node_configs exists to remove. A list that
# must be edited in lockstep with a registry should just be read from the registry.
_CONFIG_KEYS_TO_STRIP = set(NODE_TYPE_TO_CONFIG_FIELD.values())


def _sanitize_node_configs(schema: Dict[str, Any]) -> Dict[str, Any]:
    """
    Remove root-level config keys from nodes.

    The correct format is node["config"]["llm_config"] (nested).
    WS echo commits sometimes duplicate these at node["llm_config"] (root).
    This function strips the root-level duplicates.
    """
    for node in schema.get("nodes", []):
        for key in _CONFIG_KEYS_TO_STRIP:
            if key in node:
                del node[key]
    return schema


# The comparison operators an if_else branch may use, read straight off the schema Literal so
# the tool can never advertise a value the node validator rejects. These two lists drifted
# apart once already — the palette offered five operators the schema refused, and picking one
# was an HTTP 500 on save (see ComparisonOperator's history note in workflow_schemas.py).
COMPARISON_OPERATORS = list(get_args(ComparisonOperator))


def routing_node_targets(node_type: str, config: Dict[str, Any]) -> List[str]:
    """Every node a routing node can hand control to, in declaration order.

    The ONE place that knows how each routing type spells its targets. `add_*_node` turns this
    into real outgoing edges and `remove_node_safely` uses it to re-derive them, so the canvas
    and the compiled graph cannot disagree about where a branch goes.

    Why edges at all, when the graph builder reads the targets out of the config? Because
    nothing else does: without an outgoing edge the node is auto-detected as terminal and wired
    to END, the canvas draws no branch, and auto-layout treats every target as unreachable.

    '__end__' and blanks are dropped — termination is inferred from the ABSENCE of an outgoing
    edge, and an explicit '__end__' edge is rejected by validate_workflow_schema.
    """
    targets: List[Optional[str]] = []
    if node_type == "if_else":
        for branch in config.get("expression_branches") or []:
            if isinstance(branch, dict):
                targets.append(branch.get("target"))
        targets.extend((config.get("routes") or {}).values())
        targets.append(config.get("default_target"))
    elif node_type == "llm_router":
        targets.extend((config.get("routes") or {}).values())
        targets.append(config.get("default_target"))
    elif node_type == "loop":
        # body_end is NOT an outgoing edge of the loop node — it is the SOURCE of the cycle
        # edge back into it, added separately by add_loop_node.
        targets.append(config.get("body_target"))
        targets.append(config.get("exit_target"))
    else:
        return []
    # dict.fromkeys = order-preserving dedupe; two branches may share one target.
    return [t for t in dict.fromkeys(targets) if t and t != "__end__"]


def _node_routing_configs(node: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every stored copy of `node`'s routing config, or [] if it is not a routing node.

    Canonically the config lives at node["config"][<key>], but WS echo commits duplicate it at
    the root. Both are returned so a scrub mutates every copy — fixing one and leaving the
    other is how two competing sources of truth get created.
    """
    node_type = node.get("type")
    if node_type not in ROUTING_NODE_TYPES:
        return []
    key = NODE_TYPE_TO_CONFIG_FIELD[node_type]
    holders = [node, node.get("config")]
    return [
        h[key] for h in holders
        if isinstance(h, dict) and isinstance(h.get(key), dict)
    ]


def _scrubbable_configs(node: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every config dict on `node` that can name another node as a target.

    Covers the deprecated `conditional` type as well as the three that replaced it: stored
    graphs still carry it for the compat window, and a dangling target inside one is just as
    fatal. Its loop payload sits one level deeper (conditional_config.loop_config), so that
    inner dict is returned too — the scrub matches on key names, not on shape.
    """
    node_type = node.get("type")
    if node_type in ROUTING_NODE_TYPES:
        return _node_routing_configs(node)
    if node_type != LEGACY_CONDITIONAL_NODE_TYPE:
        return []

    configs: List[Dict[str, Any]] = []
    for holder in (node, node.get("config")):
        if not isinstance(holder, dict) or not isinstance(holder.get("conditional_config"), dict):
            continue
        legacy = holder["conditional_config"]
        configs.append(legacy)
        if isinstance(legacy.get("loop_config"), dict):
            configs.append(legacy["loop_config"])
    return configs


def loop_nodes_bodied_by(schema: Dict[str, Any], node_id: str) -> List[str]:
    """IDs of loop nodes whose `body_target` is `node_id`.

    Deleting the first node of a loop body has no safe automatic repair: body_target is
    required and nothing else in the config implies a replacement. Callers refuse the deletion
    and name the loop instead of writing a config that points at a node that no longer exists.

    No type filter is needed — `body_target` only ever appears in a loop's config, bare or
    nested inside a legacy conditional.
    """
    return [
        node.get("id")
        for node in schema.get("nodes", [])
        if any(c.get("body_target") == node_id for c in _scrubbable_configs(node))
    ]


def scrub_routing_references(schema: Dict[str, Any], node_id: str) -> List[str]:
    """Drop every branch / route / loop target that points at `node_id`.

    Called when a node is deleted. A dangling target is invisible to schema validation (which
    only checks EDGES) and only surfaces as a LangGraph compile error on the next run, so it
    has to be cleaned up here.

    Deliberately does NOT invent replacements: an if_else left with no branches, or an
    llm_router left with no routes, fails its own validator on the way out — which is the
    honest answer, because you cannot delete a branch's only destination and still have a
    branch. `exit_target` is the one exception: '__end__' is its documented default and means
    "the run stops here", which is exactly what losing the exit node implies.
    """
    changes: List[str] = []
    for node in schema.get("nodes", []):
        for config in _scrubbable_configs(node):
            label = f"{node.get('type')} node {node.get('id')}"

            branches = config.get("expression_branches")
            if isinstance(branches, list):
                kept = [
                    b for b in branches
                    if not (isinstance(b, dict) and b.get("target") == node_id)
                ]
                if len(kept) != len(branches):
                    config["expression_branches"] = kept
                    changes.append(
                        f"Removed {len(branches) - len(kept)} branch(es) targeting "
                        f"{node_id} from {label}"
                    )

            routes = config.get("routes")
            if isinstance(routes, dict):
                kept_routes = {k: v for k, v in routes.items() if v != node_id}
                if len(kept_routes) != len(routes):
                    config["routes"] = kept_routes
                    changes.append(f"Removed route(s) targeting {node_id} from {label}")

            if config.get("default_target") == node_id:
                config.pop("default_target", None)
                changes.append(f"Cleared default_target on {label}")

            if config.get("body_end") == node_id:
                # body_end is optional and falls back to body_target. That fallback is only
                # right for a one- or two-node body; with a longer chain the loop silently
                # stops cycling from the end of the body and starts cycling from its first
                # node, so the message names the new cycle point instead of just saying the
                # field was cleared.
                config.pop("body_end", None)
                changes.append(
                    f"Cleared body_end on {label} — the loop now cycles back from "
                    f"{config.get('body_target')}; set body_end again if the body has more "
                    f"than one node"
                )

            if config.get("exit_target") == node_id:
                config["exit_target"] = "__end__"
                changes.append(f"Reset exit_target to __end__ on {label}")

    return changes


def realign_routing_edges(schema: Dict[str, Any], node_ids: set) -> List[str]:
    """Make the listed routing nodes' outgoing edges match their configs exactly.

    The config is the authority for a routing node's topology — the graph builder reads the
    branch targets from it and ignores plain edges leaving the node. An edge the config no
    longer declares is therefore drawn on the canvas but never taken at runtime, which is
    exactly what remove_node_safely's bypass reconnection leaves behind after a branch target
    is deleted.

    Only the three post-split types are realigned. A stored `conditional` node keeps its plain
    edges: its targets are only knowable after normalization rewrites it, and deleting edges on
    a guess would be worse than leaving one that the graph builder ignores anyway.
    """
    allowed: Dict[str, set] = {}
    for node in schema.get("nodes", []):
        if node.get("id") not in node_ids:
            continue
        configs = _node_routing_configs(node)
        if not configs:
            continue
        targets: set = set()
        for config in configs:
            targets.update(routing_node_targets(node.get("type"), config))
        allowed[node["id"]] = targets

    if not allowed:
        return []

    original = schema.get("edges", [])
    kept = [
        e for e in original
        if e.get("source") not in allowed or e.get("target") in allowed[e.get("source")]
    ]
    if len(kept) == len(original):
        return []
    schema["edges"] = kept
    return [
        f"Dropped {len(original) - len(kept)} edge(s) no longer declared by a routing config"
    ]


# X distance the virtual start node sits to the LEFT of the leftmost real node.
# MUST stay in sync with the frontend `calculateStartPosition` (workflow-canvas.tsx),
# so a composer-set start position and an FE-derived one land in the same spot.
_START_X_OFFSET = 200


def _ensure_start_position(schema: Dict[str, Any], *, recompute: bool = False) -> None:
    """Set ``schema['start_position']`` from the leftmost real node.

    The START node (``__start__``) is virtual and never lives in ``nodes[]``, so
    its canvas position is stored as a flat, optional ``start_position`` field on
    the workflow schema. Writing it here keeps composer-built workflows from
    "forgetting" the start position (it would otherwise only be derived
    client-side and jump around).

    - ``recompute=False`` (default): set ONLY if absent — a user's manual drag
      always wins and is never clobbered by a later node edit.
    - ``recompute=True``: overwrite (used by auto_layout, an explicit re-tidy).

    Formula mirrors the frontend: x = leftmost.x - _START_X_OFFSET, y = leftmost.y;
    default {x: 100, y: 200} when there are no real nodes yet.
    """
    if not recompute and schema.get("start_position"):
        return
    nodes = [n for n in schema.get("nodes", []) if n.get("id") != "__start__"]
    if not nodes:
        schema["start_position"] = {"x": 100, "y": 200}
        return
    leftmost = min(nodes, key=lambda n: n.get("x", 0) or 0)
    schema["start_position"] = {
        "x": int(leftmost.get("x", 0) or 0) - _START_X_OFFSET,
        "y": int(leftmost.get("y", 0) or 0),
    }


def create_composer_tools(
    organization_id: str,
    user_id: str,
    workflow_id: str,
    db_session_maker: Any,
    composer_chat_id: Optional[str] = None,
    profile: str = "composer",
) -> List:
    """
    Create tools for the composer agent.

    Tools are closures that capture the context (org, user, workflow).

    Args:
        organization_id: Organization context
        user_id: User context
        workflow_id: Target workflow ID
        db_session_maker: Async session factory
        profile: Agent surface. "composer" (default) = full workflow-builder
            toolset. "assistant" = the standard chat: discovery + credentials +
            HITL only, with ALL workflow-CRUD/run tools hard-excluded (not just
            prompt-refused) so a prompt can never make it discover-and-run a
            workflow. Direct integration execution + knowledge search are added
            to the assistant profile in later PRs.

    Returns:
        List of tool functions
    """

    def get_node_type_schema(
        node_type: Literal[
            "llm", "tool", "agent", "function", "if_else", "llm_router", "loop",
            "note", "response", "evaluator", "wait", "memory", "workflow",
            "manual_trigger", "schedule_trigger", "webhook_trigger", "api_trigger",
            "interrupt", "transformer", "guardrails",
            "knowledge", "files"
        ]
    ) -> Dict[str, Any]:
        """
        Get the detailed configuration schema for a specific node type.

        Call this BEFORE adding a node with apply_workflow_edit, to learn which
        config fields it requires.

        Args:
            node_type: One of "llm", "tool", "agent", "function", "if_else",
                       "llm_router", "loop", "note", "response",
                       "interrupt", "transformer", "guardrails", "knowledge", "files"

        Returns:
            - config_key: The config key name (e.g., "llm_config")
            - required_fields: Fields that must be provided
            - optional_fields: Fields that can optionally be set
            - config_schema: Detailed schema for each field (type, description, required)
            - usage_examples: Example use cases
            - when_to_use: Guidance on when to choose this node type
            - when_not_to_use: Guidance on when NOT to choose this node type
            - container: present for "loop" — it owns a body, and body
              nodes declare membership with parent_id, not with edges.

        Also returns transformer_operations if node_type is "transformer".
        """
        service = get_ai_knowledge_service()
        all_types = service.get_node_types()

        for nt in all_types:
            if nt.get("type") == node_type:
                result = {
                    "node_type": nt["type"],
                    "description": nt.get("description", ""),
                    "config_key": nt.get("config_key", ""),
                    "required_fields": nt.get("required_fields", []),
                    "optional_fields": nt.get("optional_fields", []),
                    "config_schema": nt.get("config_schema", {}),
                    "usage_examples": nt.get("usage_examples", []),
                    "when_to_use": nt.get("when_to_use", ""),
                    "when_not_to_use": nt.get("when_not_to_use", ""),
                }

                # Was `add_{node_type}_node` — a per-type tool that no longer exists. The batch
                # editor replaced all twelve of them, so the old value named a tool the model
                # would have called and been told did not exist.
                if node_type in CONTAINER_NODE_TYPES:
                    result["container"] = {
                        "how_to_add_body": (
                            f"Add the body nodes with parent_id='<the {node_type} node id>'. "
                            "Connect them to each other normally. Do NOT draw an edge from the "
                            f"{node_type} to its first body node, and do NOT draw one back — both "
                            "are derived from membership."
                        ),
                        "derived": ["body entry", "cycle back to the loop"]
                        if node_type == "loop"
                        else ["body entry", "convergence on exit_target"],
                    }

                # Only node types that document their output carry this. Knowing a node's
                # INPUTS is not enough to build a working graph — the agent also has to know
                # what {{nodeId.path}} the next node can reference, and an unresolvable
                # reference fails silently (it is left in place as literal text).
                if nt.get("output_schema"):
                    result["output_schema"] = nt["output_schema"]

                if node_type == "transformer":
                    result["transformer_operations"] = (
                        service.get_transformer_operations()
                    )

                return result

        return {
            "error": (
                f"Unknown node type: {node_type}. Valid types: "
                # Derived, so a new type cannot be added without appearing here. The hand-written
                # list this replaces had already gone stale once.
                + ", ".join(
                    sorted(set(NODE_TYPE_TO_CONFIG_FIELD) - {LEGACY_CONDITIONAL_NODE_TYPE})
                )
            )
        }

    async def get_available_integrations(
        integration_type: Literal["tools", "llm_providers", "all"] = "all",
        query: Optional[str] = None,
    ) -> Dict[str, Any]:
        """STEP 1: discover integrations — compact catalog (action NAMES only,
        no param schemas; nothing is hidden by truncation). Use `query` to
        filter by name/description/category/action (case-insensitive substring).

        STEP 2: once you've chosen an integration, call
        get_integration_details(name[, action]) for its parameter schemas.

        Args:
            integration_type: "tools", "llm_providers", or "all".
            query: optional case-insensitive substring filter.

        Returns:
            Compact catalog. Call get_integration_details for action params.
        """
        service = get_ai_knowledge_service()
        q = query.lower().strip() if query else None
        result = {}

        def _text_match(*fields: Any) -> bool:
            """True if q is None, or appears in any of the given text fields
            (strings or lists of strings)."""
            if q is None:
                return True
            for f in fields:
                if isinstance(f, str) and q in f.lower():
                    return True
                if isinstance(f, (list, tuple)) and any(
                    isinstance(x, str) and q in x.lower() for x in f
                ):
                    return True
            return False

        if integration_type in ("tools", "all"):
            tools = await service.get_tools()
            items = []
            for t in tools:
                action_names = [
                    a.get("name") for a in t.get("actions", []) if a.get("name")
                ]
                entry = {
                    "name": t.get("name"),
                    "display_name": t.get("display_name"),
                    "description": (t.get("description", "") or "")[:100],
                    "categories": t.get("categories", []),
                    # Action NAMES only — call get_integration_details(name)
                    # for descriptions + parameter schemas.
                    "actions": action_names,
                }
                if _text_match(
                    entry["name"], entry["display_name"], entry["description"],
                    entry["categories"], action_names,
                ):
                    items.append(entry)
            result["tools"] = items

        if integration_type in ("llm_providers", "all"):
            providers = await service.get_llm_providers()
            items = []
            for p in providers:
                entry = {
                    "name": p.get("name"),
                    "display_name": p.get("display_name"),
                    "description": (p.get("description", "") or "")[:150],
                    "models": [
                        {
                            "id": m.get("id"),
                            "display_name": m.get("display_name"),
                            "max_output_tokens": m.get("max_output_tokens"),
                        }
                        for m in p.get("models", [])
                    ],
                }
                if _text_match(
                    entry["name"], entry["display_name"], entry["description"],
                ):
                    items.append(entry)
            result["llm_providers"] = items

        result["_usage"] = (
            "Compact catalog — action NAMES only. After choosing an "
            "integration, call get_integration_details(name[, action]) for "
            "action descriptions and parameter schemas. Pass `query` to filter "
            "(e.g. query='slack') and keep the response small."
        )
        return result

    async def get_integration_details(
        integration_name: str,
        action_name: Optional[str] = None
    ) -> Dict[str, Any]:
        """STEP 2: parameter schemas for ONE integration, after you chose it via
        get_available_integrations. `action_name` narrows to a single action.

        Args:
            integration_name: the integration name (e.g. "tavily", "firecrawl").
            action_name: optional — limit to one action (smaller response).

        Returns:
            Tools: action params (name, type, required, description, enum).
            LLM providers: model details.
        """
        service = get_ai_knowledge_service()
        details = await service.get_integration_details(integration_name)

        if not details:
            return {"error": f"Integration '{integration_name}' not found"}

        result = {
            "name": details.get("name"),
            "integration_type": details.get("integration_type"),
        }

        # For tools - return action parameters
        if details.get("actions"):
            actions_to_process = details["actions"]

            # Filter to specific action if requested
            if action_name:
                actions_to_process = [
                    a for a in actions_to_process
                    if a.get("name") == action_name
                ]
                if not actions_to_process:
                    return {"error": f"Action '{action_name}' not found in {integration_name}"}

            result["actions"] = []
            for action in actions_to_process:
                action_data = {
                    "name": action.get("name"),
                    # Description lives here (the catalog returns action NAMES
                    # only), so the agent gets the full action semantics at the
                    # detail step where it actually picks an action.
                    "description": (action.get("description", "") or "")[:300],
                    "parameters": []
                }
                params = action.get("parameters", {})
                if isinstance(params, dict):
                    for param_name, param_schema in params.items():
                        param_info = {
                            "name": param_name,
                            "type": param_schema.get("type", "string"),
                            "required": param_schema.get("required", False),
                            "description": param_schema.get("description", "")[:150]
                        }
                        # Include enum values if present (important for selection)
                        if "enum" in param_schema:
                            param_info["enum"] = param_schema["enum"]
                        # Include default if present
                        if "default" in param_schema:
                            param_info["default"] = param_schema["default"]
                        action_data["parameters"].append(param_info)
                result["actions"].append(action_data)

        # For LLM providers - return model details
        if details.get("models"):
            result["models"] = [
                {
                    "id": m.get("id"),
                    "display_name": m.get("display_name"),
                    "max_output_tokens": m.get("max_output_tokens"),
                    "supports_vision": m.get("supports_vision", False)
                }
                for m in details["models"]
            ]

        return result

    async def get_organization_credentials(
        integration_name: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Get credentials available to this organization.

        Returns list of credentials with:
        - credential_id
        - integration_name
        - display_name
        - auth_type
        - is_default

        These can be used when configuring tool/LLM nodes.

        Args:
            integration_name: optional — return only credentials for this
                integration (e.g. "slack"). Pass it when you already know which
                integration you need so the response stays small instead of
                listing every credential in the org.
        """
        from ...services.credential_service import CredentialService

        async with db_session_maker() as db:
            service = CredentialService(db)
            credentials = await service.list_credentials(
                organization_id=organization_id,
                limit=100
            )
            # Return only safe fields (no secrets)
            results = [
                {
                    "credential_id": str(cred.get("credential_id", cred.get("id"))),
                    "integration_name": cred.get("integration_name"),
                    "display_name": cred.get("display_name"),
                    "auth_type": cred.get("auth_type"),
                    "is_default": cred.get("is_default", False),
                    "is_valid": cred.get("is_valid", True)
                }
                for cred in credentials
            ]
            if integration_name:
                target = integration_name.lower().strip()
                results = [
                    c for c in results
                    if (c.get("integration_name") or "").lower() == target
                ]
            return results

    # ===== Modification Tools =====

    async def set_workflow_input_parameters(
        parameters: Dict[str, Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Define / replace the workflow's runtime input parameters.

        Use this tool to declare the inputs a user must provide when running
        the workflow (e.g., a research_topic for a research workflow).

        This writes to BOTH locations the rest of the system reads from:
        - workflow_schema.state_schema.fields[<key>] — flat top-level field
          with {type, description, required} for the runtime engine and the
          canvas Run dialog.
        - workflows.input column — default values in {<key>: {value, type}}
          shape, which the canvas Start Node form renders.

        Calling this tool REPLACES the input parameter set:
        - Keys present in `parameters` are added or updated.
        - Keys that were previously declared as inputs but are missing from
          `parameters` are removed from BOTH locations.
        - Node-output state fields (keyed by node ID) are NEVER touched.

        Reference these inputs in node prompts/configs as `{{<key>}}` —
        e.g., `{{research_topic}}`. Do NOT use `{{input.<key>}}`.

        Args:
            parameters: Dict mapping parameter name → definition. Each
                definition is a dict with:
                - type: one of "string", "integer", "number", "boolean",
                  "array", "object" (defaults to "string")
                - description: human-readable description (auto-generated
                  if omitted)
                - default: default value (type-appropriate empty value if
                  omitted; preserves existing user-entered value when the
                  same key is re-declared)
                - required: bool (defaults to True; the canvas Run dialog
                  only renders required fields)

        Example — define one string input:
            set_workflow_input_parameters({
                "research_topic": {
                    "type": "string",
                    "description": "The topic to research",
                }
            })

        Example — define multiple inputs with defaults:
            set_workflow_input_parameters({
                "research_topic": {
                    "type": "string",
                    "description": "The topic to research",
                },
                "max_sources": {
                    "type": "integer",
                    "description": "Maximum number of sources",
                    "default": 5,
                },
            })

        Returns:
            Result with success flag, list of changes, and the resulting
            input parameter keys.
        """
        # ---- Input validation ----
        if not isinstance(parameters, dict):
            return {
                "success": False,
                "error": (
                    "parameters must be a dict mapping input names to "
                    "definitions."
                ),
                "suggestion": (
                    'Pass parameters like {"research_topic": '
                    '{"type": "string", "description": "..."}}'
                ),
            }

        normalized: Dict[str, Dict[str, Any]] = {}
        for key, definition in parameters.items():
            if not isinstance(key, str) or not key:
                return {
                    "success": False,
                    "error": (
                        f"Invalid parameter name: {key!r} — must be a "
                        "non-empty string."
                    ),
                }
            if "." in key or "/" in key or key.startswith("__"):
                return {
                    "success": False,
                    "error": (
                        f"Parameter name {key!r} is invalid — must be a "
                        "simple identifier without '.', '/', or leading "
                        "'__'."
                    ),
                }
            if not isinstance(definition, dict):
                return {
                    "success": False,
                    "error": (
                        f"Parameter {key!r} definition must be a dict, "
                        f"got {type(definition).__name__}."
                    ),
                }
            ptype = definition.get("type", "string")
            if ptype not in _INPUT_PARAM_ALLOWED_TYPES:
                return {
                    "success": False,
                    "error": (
                        f"Parameter {key!r} type {ptype!r} is invalid."
                    ),
                    "suggestion": (
                        f"Use one of: "
                        f"{sorted(_INPUT_PARAM_ALLOWED_TYPES)}"
                    ),
                }
            normalized[key] = {
                "type": ptype,
                "description": (
                    definition.get("description")
                    or f"Input parameter: {key}"
                ),
                "default": definition.get(
                    "default", _INPUT_PARAM_EMPTY_DEFAULTS[ptype]
                ),
                "required": bool(definition.get("required", True)),
            }

        # ---- Apply ----
        async with _get_write_lock(workflow_id):
            from sqlalchemy import select
            from sqlalchemy.orm.attributes import flag_modified
            from ...models.workflow import Workflow

            workflow_uuid = (
                workflow_id if isinstance(workflow_id, uuid.UUID)
                else uuid.UUID(str(workflow_id))
            )
            user_uuid = (
                user_id if isinstance(user_id, uuid.UUID)
                else uuid.UUID(str(user_id))
            )

            async with db_session_maker() as db:
                stmt = (
                    select(Workflow)
                    .where(Workflow.id == workflow_uuid)
                    .with_for_update()
                )
                result = await db.execute(stmt)
                workflow = result.scalar_one_or_none()

                if not workflow:
                    return {
                        "success": False,
                        "error": f"Workflow {workflow_id} not found.",
                    }

                old_schema = workflow.workflow_schema
                schema = copy.deepcopy(workflow.workflow_schema)
                _sanitize_node_configs(schema)
                current_input = copy.deepcopy(workflow.input or {})

                # ---- Compute new workflow.input column ----
                # Frontend / WS contract: {<key>: {value, type}}.
                # Preserve existing user-entered values when re-declaring
                # the same key.
                new_input: Dict[str, Dict[str, Any]] = {}
                for key, definition in normalized.items():
                    existing = current_input.get(key)
                    if (
                        isinstance(existing, dict)
                        and "value" in existing
                    ):
                        value = existing["value"]
                    else:
                        value = definition["default"]
                    new_input[key] = {
                        "value": value,
                        "type": definition["type"],
                    }

                state_fields = (
                    schema.setdefault("state_schema", {})
                    .setdefault("fields", {})
                )

                changes_made: List[str] = []

                # ---- Drop legacy nested 'input' field if present ----
                # (Old composer shape: state_schema.fields.input =
                # {type:"object", properties:{...}})
                legacy_input = state_fields.get("input")
                if (
                    isinstance(legacy_input, dict)
                    and legacy_input.get("type") == "object"
                    and "properties" in legacy_input
                    and "input" not in normalized  # don't drop a real input
                ):
                    del state_fields["input"]
                    changes_made.append(
                        "Removed legacy nested 'input' field from "
                        "state_schema (migrated to flat top-level fields)"
                    )

                # ---- Remove dropped input-param keys ----
                # Use the OLD workflow.input column as source-of-truth for
                # which keys were previously input parameters (vs. node
                # outputs, which are tracked under node-id keys only).
                removed_keys: List[str] = []
                for old_key in list(current_input.keys()):
                    if old_key not in normalized:
                        if old_key in state_fields:
                            del state_fields[old_key]
                        removed_keys.append(old_key)
                if removed_keys:
                    changes_made.append(
                        f"Removed input parameter(s): {removed_keys}"
                    )

                # ---- Add / update flat fields ----
                added_keys: List[str] = []
                updated_keys: List[str] = []
                for key, definition in normalized.items():
                    field_def = {
                        "type": definition["type"],
                        "description": definition["description"],
                        "required": definition["required"],
                    }
                    if key in state_fields:
                        if state_fields[key] != field_def:
                            updated_keys.append(key)
                    else:
                        added_keys.append(key)
                    state_fields[key] = field_def
                if added_keys:
                    changes_made.append(
                        f"Added input parameter(s): {added_keys}"
                    )
                if updated_keys:
                    changes_made.append(
                        f"Updated input parameter(s): {updated_keys}"
                    )

                # ---- No-op short-circuit ----
                if (
                    schema == old_schema
                    and new_input == current_input
                    and not changes_made
                ):
                    logger.info(
                        "set_workflow_input_parameters: no effective "
                        "changes for workflow %s (version stays %s)",
                        workflow_id, workflow.edit_version,
                    )
                    return {
                        "success": True,
                        "changes_made": ["No effective changes"],
                        "input_parameters": list(normalized.keys()),
                        "edit_version": workflow.edit_version or 0,
                    }

                # ---- Persist ----
                workflow.workflow_schema = schema
                workflow.input = new_input
                workflow.updated_at = datetime.now(timezone.utc)

                new_version = (workflow.edit_version or 0) + 1
                workflow.edit_version = new_version
                workflow.last_edited_by = user_uuid
                workflow.last_edited_at = datetime.now(timezone.utc)

                flag_modified(workflow, "workflow_schema")
                flag_modified(workflow, "input")

                await db.commit()

                logger.info(
                    "set_workflow_input_parameters: COMMITTED — "
                    "workflow=%s, version=%d, params=%s, changes=%s",
                    workflow_id, new_version,
                    list(normalized.keys()), changes_made,
                )

        # ---- Edit history (separate session) ----
        try:
            from ...models.workflow_edit_history import WorkflowEditHistory
            patches = jsonpatch.make_patch(old_schema, schema).patch
            if patches:
                async with db_session_maker() as db2:
                    history_record = WorkflowEditHistory(
                        workflow_id=workflow_uuid,
                        user_id=user_uuid,
                        edit_version=new_version,
                        patches=patches,
                    )
                    db2.add(history_record)
                    await db2.commit()
        except Exception as e:
            logger.warning(
                f"set_workflow_input_parameters: failed to record "
                f"edit history: {e}"
            )

        # ---- Notify WS via Redis pub/sub ----
        # Mirrors apply_workflow_changes' publish so WS sees the schema
        # diff. The 'input' field is included so WS can also broadcast
        # the new default values to live frontend sessions (requires
        # corresponding handling in modulex-ws — see Task #4).
        try:
            from ..redis_event_service import get_redis_service
            redis_service = await get_redis_service()
            await redis_service._redis.publish(
                f"workflow:{workflow_id}:changes",
                json.dumps({
                    "type": "workflow_updated",
                    "workflow_id": workflow_id,
                    "edit_version": new_version,
                    "changes_made": changes_made,
                    "input": new_input,
                    "edited_by": str(user_id),
                    "source": "composer",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })
            )
        except Exception as e:
            logger.warning(
                f"set_workflow_input_parameters: failed to publish "
                f"workflow change: {e}"
            )

        return {
            "success": True,
            "changes_made": changes_made,
            "input_parameters": list(normalized.keys()),
            "edit_version": new_version,
            "_usage_hint": (
                "Reference these inputs in node configs as {{<key>}} — "
                "e.g., {{research_topic}}. Do NOT use {{input.<key>}}."
            ),
        }

    async def preflight_credentials() -> Dict[str, Any]:
        """Check whether this organization has every credential the CURRENT
        workflow's tool and model nodes need — BEFORE test-running it. Cheap (no run,
        no tokens). Check every configured provider before running.

        Call this before suggesting a test run, and again right after the user
        adds a credential. Returns
        {"success": True, "all_satisfied": bool, "missing": [
            {"integration_name", "auth_options", "nodes": [...]}]}.
        If `missing` is non-empty, ask the user to add EACH via
        request_credential, then call preflight_credentials again.
        """
        if not workflow_id:
            return {"success": False, "error": "No workflow is focused. Ask the user to focus a workflow first."}
        import uuid as _uuid
        from sqlalchemy import select
        from ...models.workflow import Workflow
        from .composer_preflight import find_missing_credentials
        async with db_session_maker() as db:
            workflow = (await db.execute(
                select(Workflow).where(Workflow.id == _uuid.UUID(workflow_id))
            )).scalar_one_or_none()
            if not workflow:
                return {"success": False, "error": f"Workflow {workflow_id} not found."}
            missing = await find_missing_credentials(workflow.workflow_schema, organization_id, db)
        return {"success": True, "all_satisfied": len(missing) == 0, "missing": missing}

    async def test_run_workflow(input_overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Execute the CURRENT workflow as a REAL test run and return the outcome.

        WARNING: this performs REAL actions — tool nodes actually fire (a real
        Slack message, a real GitHub issue, etc.). ONLY call this AFTER:
          1. preflight_credentials returned all_satisfied=True, AND
          2. you asked the user with ask_user_yes_no and they approved.

        Provide `input_overrides` to set test input. If the saved workflow
        input is empty, synthesize sensible test input for the workflow's
        purpose and pass it as input_overrides.

        Returns {"success", "status", "output_summary", "error", "run_id"}.
        status is one of: succeeded | failed | cancelled | interrupted.
        `interrupted` means the workflow paused on a human-input node a test
        run cannot answer — report it as paused, NOT as success.
        """
        if not workflow_id:
            return {"success": False, "error": "No workflow is focused. Ask the user to focus a workflow first."}
        import uuid as _uuid
        from sqlalchemy import select
        from ...models.workflow import Workflow
        from ...models.workflow_schemas import WorkflowDefinition
        from ..workflow_executor_service import execute_workflow_in_background
        from ..workflow_run_service import get_run_by_run_id

        async with db_session_maker() as db:
            workflow = (await db.execute(
                select(Workflow).where(Workflow.id == _uuid.UUID(workflow_id))
            )).scalar_one_or_none()
            if not workflow:
                return {"success": False, "error": f"Workflow {workflow_id} not found."}
            try:
                workflow_def = WorkflowDefinition(**workflow.workflow_schema)
            except Exception as e:
                return {"success": False, "status": "invalid",
                        "error": f"Workflow schema is invalid, cannot test-run: {e}"}
            raw_input = workflow.input or {}

        # Flatten value-bag input ({k:{type,value}} -> {k:value}); merge overrides.
        test_input: Dict[str, Any] = {}
        if isinstance(raw_input, dict):
            for k, v in raw_input.items():
                test_input[k] = (
                    v["value"] if isinstance(v, dict) and "value" in v and "type" in v else v
                )
        if input_overrides:
            test_input.update(input_overrides)

        test_run_id = str(_uuid.uuid4())
        test_thread_id = str(_uuid.uuid4())   # isolate from the composer thread
        config = {
            "configurable": {"thread_id": test_thread_id},
            "recursion_limit": workflow_def.config.recursion_limit,
        }
        TEST_RUN_TIMEOUT = 240  # synchronous wait budget for a composer test-run; the
        # run still executes async past this — a timeout here means "didn't finish in
        # time", not "failed". Raised 120->240 to cut false timeouts on realistic
        # (search + multi-LLM) workflows. Real fix is async test-run (return run_id + poll).

        try:
            await execute_workflow_in_background(
                workflow_def=workflow_def, input_data=test_input, config=config,
                run_id=test_run_id, thread_id=test_thread_id,
                organization_id=organization_id, user_id=user_id,
                db_session_maker=db_session_maker, timeout=TEST_RUN_TIMEOUT,
                trigger_type="composer", is_ad_hoc=True,
                workflow_id=workflow_id, composer_chat_id=composer_chat_id,
            )
        except Exception as e:  # executor self-persists failures; backstop only
            logger.warning("test_run_workflow: executor raised for %s: %s", test_run_id, e)

        async with db_session_maker() as db:
            row = await get_run_by_run_id(db, organization_id=organization_id, run_id=test_run_id)
        if not row:
            return {"success": False, "status": "unknown", "run_id": test_run_id,
                    "error": "Test run produced no durable record (it may still be running or timed out)."}
        return {
            "success": True,
            "status": row.get("status"),
            "output_summary": row.get("output_summary"),
            "error": row.get("error_message"),
            "run_id": test_run_id,
        }

    async def get_workflow_run(run_id: str) -> Dict[str, Any]:
        """Read a durable workflow run's details (Trigger B — diagnose a failure).

        Use when the user references a failed run (e.g. "my run <id> failed").
        Accepts EITHER the executor run_id (the id returned when the run
        started — what the FE/user naturally has) OR the workflow_runs row id.
        Returns status, error_message, input_snapshot, output_summary so you can
        diagnose the failure and propose a fix to the workflow.
        """
        from ..workflow_run_service import get_run, get_run_by_run_id
        row = None
        try:
            async with db_session_maker() as db:
                # Prefer the executor run_id; fall back to the workflow_runs PK id.
                row = await get_run_by_run_id(db, organization_id=organization_id, run_id=run_id)
                if not row:
                    try:
                        row = await get_run(db, organization_id=organization_id, run_pk=run_id)
                    except Exception:
                        row = None
        except Exception as e:
            return {"success": False, "error": f"Could not read run '{run_id}': {e}"}
        if not row:
            return {"success": False, "error": f"Run {run_id} not found in this organization."}
        return {
            "success": True,
            "run_id": str(row.get("run_id")),
            "status": row.get("status"),
            "error_message": row.get("error_message"),
            "input_snapshot": row.get("input_snapshot"),
            "output_summary": row.get("output_summary"),
            "workflow_id": str(row["workflow_id"]) if row.get("workflow_id") else None,
            "is_ad_hoc": row.get("is_ad_hoc"),
        }

    # Build tool list. Phase 0 may append a dev-only interrupt-test
    # tool below; main composer agent + subagents see the union.
    tools = [
        # Discovery — bound in both tiers; inspecting is never restricted.
        get_node_type_schema,
        get_available_integrations,
        get_integration_details,
        get_organization_credentials,
        # Test-run + credential pre-flight (read/run-only)
        preflight_credentials,
        test_run_workflow,
        get_workflow_run,
        # Input parameters (canonical tool — writes both schema and value bag)
        set_workflow_input_parameters,
    ]

    # Graph read/write. These replaced the v1 surface: an outline instead of a full-document read,
    # and one batch edit instead of 12 add_*_node tools plus a generic mutator. Injected with a
    # (load_graph, apply_operations) pair so the tool layer stays testable without a database.
    from .composer_graph_access import create_graph_access
    from .composer_graph_tools import (
        create_workflow_author_tools,
        create_workflow_read_tools,
    )
    from .tool_tiers import enter_build_mode

    load_graph, apply_graph_operations = create_graph_access(
        workflow_id=workflow_id, db_session_maker=db_session_maker
    )
    tools += create_workflow_read_tools(workflow_id=workflow_id, load_graph=load_graph)
    tools += create_workflow_author_tools(
        workflow_id=workflow_id,
        load_graph=load_graph,
        apply_operations=apply_graph_operations,
    )
    tools.append(enter_build_mode)

    # Phase 1: production HITL tools. These pause the agent via LangGraph
    # interrupt() so the user can answer a structured question (single-choice,
    # yes/no, free text, multi-choice) or provide a credential for a new
    # integration. See composer_hitl_tools.py for the per-tool wire-envelope
    # mapping. Shared by both profiles.
    from .composer_hitl_tools import (
        ask_user_choice,
        ask_user_free_text,
        ask_user_multi_choice,
        ask_user_yes_no,
        request_credential,
    )
    hitl_tools = [
        ask_user_choice,
        ask_user_yes_no,
        ask_user_free_text,
        ask_user_multi_choice,
        request_credential,
    ]

    # Direct integration-tool execution (both profiles): one generic meta-tool
    # over the workflow tool seam, with an enforced write/destructive approval
    # gate. Lets the agent actually run "list my github repos" etc. with org
    # credentials. See composer_exec_tools / tool_exec_gating.
    from .composer_exec_tools import create_execution_tools
    execution_tools = create_execution_tools(
        organization_id=organization_id,
        user_id=user_id,
        db_session_maker=db_session_maker,
        composer_chat_id=composer_chat_id,
        profile=profile,
    )

    # Organization files (both profiles): find/list/read plus approval-gated
    # write/append over the org's stored files. Named *_org_* because the
    # builder profile already exposes deepagents' scratch filesystem tools
    # (read_file / write_file) and the two must not be confusable.
    from .composer_file_tools import create_file_tools
    file_tools = create_file_tools(
        organization_id=organization_id,
        user_id=user_id,
        db_session_maker=db_session_maker,
        composer_chat_id=composer_chat_id,
        profile=profile,
    )

    # Assistant profile (standard chat): NO workflow access at all. Only the
    # general-purpose discovery + credential tools + HITL + direct execution +
    # agentic knowledge search. The workflow-CRUD/run closures above are still
    # DEFINED (cheap) but deliberately NOT returned, so the agent literally has
    # no tool to inspect/build/run a workflow.
    if profile == "assistant":
        from .composer_knowledge_tools import create_knowledge_tools
        knowledge_tools = create_knowledge_tools(
            organization_id=organization_id,
            db_session_maker=db_session_maker,
        )
        return [
            get_available_integrations,
            get_integration_details,
            get_organization_credentials,
            *execution_tools,
            *knowledge_tools,
            *file_tools,
            *hitl_tools,
        ]

    tools.extend(execution_tools)
    tools.extend(file_tools)
    tools.extend(hitl_tools)
    return tools


def _deep_merge(base: Dict, update: Dict) -> Dict:
    """Deep merge update into base dictionary."""
    for key, value in update.items():
        if key in base and isinstance(base[key], dict) and isinstance(value, dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base
