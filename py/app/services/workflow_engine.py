"""
Workflow Engine

Core engine for building and executing dynamic LangGraph workflows from JSON definitions.
"""
import asyncio
import json
import logging
import operator
import os
import re
import time
import uuid
from typing import Any, Dict, List, Callable, Optional, Annotated, get_args
from typing_extensions import TypedDict

from sqlalchemy.ext.asyncio import AsyncSession
from langchain.chat_models import init_chat_model
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage, ToolMessage
from langchain_core.callbacks import UsageMetadataCallbackHandler
from langchain_core.runnables import RunnableConfig
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import interrupt, Send

from ..models.workflow_schemas import (
    WorkflowDefinition,
    NodeDefinition,
    NodeType,
    StateSchema,
    StateFieldType,
    ReducerType,
    EdgeDefinition,
    ConditionBranch,
    ConditionDefinition,
    LLMConfig,
    ToolDefinition,
    TransformOperationType,
    RetryConfig,
    GuardrailsNodeConfig,
    GuardrailsAction,
    PIIType,
    KnowledgeNodeConfig,
    KnowledgeOutputFormat,
    FilesOperation,
    LoopConfig,
    LoopMode,
    ResponseNodeConfig,
    MemoryOperation,
    MemoryScope,
    ComparisonOperator,
    NODE_TYPE_TO_CONFIG_FIELD,
    NON_EXECUTING_NODE_TYPES,
    TRIGGER_NODE_TYPES,
)
from .workflow_containers import Container, derive_containers
from .functions import get_function, list_functions
from .safe_expr import safe_eval, UnsafeExpressionError
from ..tools import create_tools_from_db_list
from ..services.credential_resolution_service import get_credential_for_integration
from ..services.model_resolution_service import resolve_model_name
from ..services.usage_service import UsageService


logger = logging.getLogger(__name__)


# ==================== Tool Output Helpers ====================

def _unwrap_tool_output(result: Any) -> Any:
    """Flatten tool output wrapper so data fields are at root level.

    Tools return {success, action, result: {actual data}}.
    This merges the inner 'result' dict to root level so downstream
    nodes can reference {{nodeId.field}} directly without '.result.'.
    The 'success' and 'action' fields are preserved for frontend use.
    """
    if not isinstance(result, dict) or "result" not in result:
        return result

    inner = result.get("result")
    if not isinstance(inner, dict):
        return result

    flattened = {}
    for key, value in result.items():
        flattened[key] = value
    # Merge inner result fields to root level (inner fields don't override wrapper fields)
    for key, value in inner.items():
        if key not in flattened:
            flattened[key] = value
    # Keep 'result' key for backward compatibility — existing workflows use .result.field paths

    return flattened


# ==================== Reference Resolution ====================

# Where a `response` node publishes the run's declared output. A well-known key rather than the
# node id, because a caller reading the result must not have to know which branch produced it —
# two branches ending in different responses both answer here.
WORKFLOW_RESPONSE_KEY = "__response__"


# Where the sub-workflow call chain rides. It travels with the child's INPUT so it reaches the
# child's own sub-workflow nodes; a chain that lived only in the parent's state would be invisible
# one level down, which is exactly where a cycle closes.
CALL_CHAIN_KEY = "__call_chain__"


def _is_reference(value: Any) -> bool:
    """Whether a configured value is a `{{...}}` reference rather than a literal."""
    return isinstance(value, str) and "{{" in value


def resolve_reference(state: dict, reference: str) -> Any:
    """
    Resolve {{nodeId.path}} references from state.

    This is the core function for the new node-based state management.
    Each node's output is stored under its node ID, and references use
    the {{nodeId.path}} syntax.

    Args:
        state: The workflow state dictionary
        reference: Reference string like "{{node_abc123.results[0].title}}"

    Returns:
        The resolved value from state, or None if not found

    Examples:
        {{node_abc123}} → state["node_abc123"]
        {{node_abc123.results}} → state["node_abc123"]["results"]
        {{node_abc123.results[0]}} → state["node_abc123"]["results"][0]
        {{node_abc123.results[0].title}} → state["node_abc123"]["results"][0]["title"]
    """
    if not reference or not isinstance(reference, str):
        return reference

    # Check if it's a reference (starts and ends with {{ }})
    if not (reference.startswith("{{") and reference.endswith("}}")):
        return reference

    # Extract the path from {{ }}. A leading `...` (array-spread marker, only
    # meaningful as a whole list item — see resolve_input_mapping) is stripped
    # here so the node-id lookup is unaffected; in any non-list-item position a
    # spread ref therefore resolves exactly like the plain reference.
    path = _strip_spread_prefix(reference[2:-2].strip())

    if not path:
        return None

    return resolve_nested_path(state, path)


def _strip_spread_prefix(path: str) -> str:
    """Strip a leading `...` array-spread marker from a reference's inner path."""
    if path.startswith("..."):
        return path[3:].strip()
    return path


def _is_spread_item(item: Any) -> bool:
    """True if a list ITEM is a pure array-spread reference: `{{...nodeId.path}}`."""
    return (
        isinstance(item, str)
        and item.startswith("{{...")
        and item.endswith("}}")
    )


def resolve_nested_path(obj: Any, path: str) -> Any:
    """
    Resolve a nested path like "nodeId.results[0].title" from an object.

    Args:
        obj: The object to resolve from (usually state dict)
        path: Dot-notation path with optional array indices

    Returns:
        The resolved value, or None if path is invalid

    Examples:
        resolve_nested_path(state, "node_abc.results") → state["node_abc"]["results"]
        resolve_nested_path(state, "node_abc.items[0]") → state["node_abc"]["items"][0]
        resolve_nested_path(state, "node_abc.data[0].name") → state["node_abc"]["data"][0]["name"]
    """
    if not path or obj is None:
        return None

    # Split path into segments, handling array notation
    # Pattern: split by dots, but keep array brackets with their key
    segments = []
    current = ""
    i = 0

    while i < len(path):
        char = path[i]
        if char == '.':
            if current:
                segments.append(current)
                current = ""
        elif char == '[':
            # Save current key if exists
            if current:
                segments.append(current)
                current = ""
            # Find matching bracket and extract index
            bracket_end = path.find(']', i)
            if bracket_end == -1:
                return None  # Malformed path
            index_str = path[i+1:bracket_end]
            segments.append(f"[{index_str}]")
            i = bracket_end
        else:
            current += char
        i += 1

    if current:
        segments.append(current)

    # Traverse the path
    result = obj
    for segment in segments:
        if result is None:
            return None

        # Handle array index
        if segment.startswith('[') and segment.endswith(']'):
            index_str = segment[1:-1]
            try:
                index = int(index_str)
                if isinstance(result, (list, tuple)):
                    if 0 <= index < len(result):
                        result = result[index]
                    else:
                        return None
                else:
                    return None
            except ValueError:
                return None
        else:
            # Handle dict key
            if isinstance(result, dict):
                result = result.get(segment)
            else:
                return None

    return result


def resolve_template_string(state: dict, template: str) -> str:
    """
    Resolve all {{nodeId.path}} references in a template string.

    Args:
        state: The workflow state dictionary
        template: Template string with {{nodeId.path}} placeholders

    Returns:
        String with all references resolved

    Example:
        template = "Results from {{node_abc.results[0].title}} were processed"
        → "Results from Some Title were processed"
    """
    if not template or not isinstance(template, str):
        return template

    # Find all {{...}} patterns
    pattern = r'\{\{([^}]+)\}\}'

    def replace_match(match):
        # Strip a leading `...` spread marker — inside a template string the
        # spread degrades to the plain reference (the value is stringified).
        path = _strip_spread_prefix(match.group(1).strip())
        value = resolve_nested_path(state, path)

        if value is None:
            return match.group(0)  # Keep original if not found

        # Convert to string for template
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False)
        return str(value)

    return re.sub(pattern, replace_match, template)


def resolve_input_mapping(state: dict, input_mapping: Dict[str, Any]) -> Dict[str, Any]:
    """
    Resolve all references in an input_mapping dictionary.

    Args:
        state: The workflow state dictionary
        input_mapping: Dictionary with parameter names and values/references

    Returns:
        Dictionary with all references resolved (empty strings and None values are excluded)

    Example:
        input_mapping = {
            "query": "{{node_abc.search_term}}",
            "limit": 10,
            "context": "Search for {{node_xyz.topic}}"
        }
    """
    resolved = {}

    for key, value in input_mapping.items():
        # Skip None and empty string values (frontend sends "" for empty/cleared fields)
        if value is None or value == "":
            continue

        if isinstance(value, str):
            # Check if it's a pure reference (entire value is a reference)
            if value.startswith("{{") and value.endswith("}}"):
                # Resolve and keep the original type
                resolved[key] = resolve_reference(state, value)
            else:
                # It's a template string, resolve and return string
                resolved[key] = resolve_template_string(state, value)
        elif isinstance(value, dict):
            # Recursively resolve nested dicts
            resolved[key] = resolve_input_mapping(state, value)
        elif isinstance(value, list):
            # Resolve each item in the list.
            #
            # - `{{...nodeId.path}}` (opt-in SPREAD, whole item only): resolved
            #   value is spliced into the surrounding list if it's a list;
            #   appended as one element if it's a scalar/dict; contributes
            #   nothing if it resolves to None (unresolved ref) — mirroring the
            #   engine's silent-None philosophy.
            # - plain `{{ref}}` items keep today's NEST-IN-PLACE behavior
            #   (resolved value sits in the list as a single element, even if it
            #   is itself a list) — backward compatibility is required.
            # - empty / None items are skipped (hardening: a bare "" item used to
            #   raise KeyError via the `{"_": item}` path).
            resolved_list = []
            for item in value:
                if _is_spread_item(item):
                    spread_val = resolve_reference(state, item)  # `...` stripped inside
                    if spread_val is None:
                        continue
                    if isinstance(spread_val, list):
                        resolved_list.extend(spread_val)
                    else:
                        resolved_list.append(spread_val)
                elif item is None or item == "":
                    continue
                elif isinstance(item, (dict, str)):
                    resolved_list.append(
                        resolve_input_mapping(state, {"_": item})["_"]
                    )
                else:
                    resolved_list.append(item)
            resolved[key] = resolved_list
        else:
            # Keep literal values as-is
            resolved[key] = value

    return resolved


# ==================== Files Node Output Shapes ====================
# The dict a node returns IS its public contract: LangGraph stores it verbatim under the node's id,
# and every {{nodeId.path}} reference in the rest of the workflow reads through these exact keys.
# Renaming one silently breaks saved workflows — a dropped reference resolves to nothing rather
# than erroring. Both shapes stay JSON-serializable (FileService._to_dict already stringifies ids
# and timestamps) because the value is published to Redis and appended to chat records.

def _serve_url(key: str) -> str:
    """Workflow-internal URL for a stored object. Relative by design — it is consumed by the
    frontend and by other nodes in the same deployment, so there is no host to hardcode."""
    return f"/storage/serve/{key}"


DEFAULT_FILES_LIST_LIMIT = 50


def _clamp_list_limit(raw: Optional[str]) -> int:
    """Bound the `list` operation's row count.

    Author-supplied rather than model-supplied, but clamped all the same: the value can be a
    ``{{nodeId.path}}`` reference resolved from an upstream node's output at run time, so it is no
    more trustworthy than that node is. A junk value falls back to the default rather than failing
    the run — a listing is not worth halting a workflow over.
    """
    from app.services.storage.file_service import MAX_LIST_LIMIT

    try:
        parsed = int(str(raw).strip())
    except (TypeError, ValueError):
        return DEFAULT_FILES_LIST_LIMIT
    return max(1, min(parsed, MAX_LIST_LIMIT))


def _file_summary(row: Dict[str, Any]) -> Dict[str, Any]:
    """A file's identity for the `read` operation. Metadata only — never its content."""
    return {
        "id": row["id"],
        "name": row["original_name"],
        "url": _serve_url(row["key"]),
        "size": row["size"],
        "type": row["content_type"],
    }


def _write_summary(row: Dict[str, Any]) -> Dict[str, Any]:
    """The result of a mutation (`write` / `append`), unwrapped — a write touches exactly one file,
    so an array here would only force every downstream reference through a needless `[0]`."""
    return {
        "id": row["id"],
        "name": row["original_name"],
        "size": row["size"],
        "url": _serve_url(row["key"]),
    }


# ==================== State Class Generation ====================

def _create_smart_reducer(field_type: StateFieldType):
    """
    Create a smart reducer that handles type coercion.

    **LangGraph Best Practice**: Handle type conversions at the reducer level,
    not in individual nodes. This keeps nodes simple and logic centralized.

    This is scalable for 100+ tools/LLMs because:
    - Logic is in ONE place (state schema)
    - Nodes don't need to know about state types
    - Native LangGraph reducer pattern
    - No manual checks in every node

    Args:
        field_type: The field type (array, object, etc.)

    Returns:
        Reducer function that LangGraph will use
    """
    if field_type == StateFieldType.ARRAY:
        def smart_array_add(left: list, right: Any) -> list:
            """
            Smart reducer for array fields.
            Automatically wraps non-list values in a list.

            Examples:
                [] + "string" → ["string"]
                [] + ["item"] → ["item"]
                ["a"] + "b" → ["a", "b"]
                ["a"] + ["b", "c"] → ["a", "b", "c"]
            """
            if right is None:
                return left
            elif isinstance(right, list):
                # Already a list, use operator.add
                return left + right
            else:
                # Auto-wrap single values - this is the magic!
                return left + [right]
        return smart_array_add
    else:
        # For non-array fields, use standard operator.add
        return operator.add


def create_state_class_from_schema(
    state_schema: StateSchema,
    node_ids: Optional[list] = None,
    extra_fields: Optional[Dict[str, Any]] = None
) -> type:
    """
    Create a state class for LangGraph using best practices.

    **Architecture Philosophy**:
    This implementation follows LangGraph's recommended patterns:
    1. Reducer logic is at STATE level (not in nodes)
    2. Smart reducers handle type coercion automatically
    3. Nodes return simple types, reducers handle conversion
    4. Centralized logic = scalable for 100+ tools/LLMs

    **Why This Approach**:
    - ✅ Native LangGraph pattern (uses Annotated with custom reducers)
    - ✅ Scalable (add 1000 tools, logic stays in one place)
    - ✅ Maintainable (change logic once, affects all nodes)
    - ✅ Performant (no runtime type checking in nodes)

    Args:
        state_schema: State schema definition from JSON
        node_ids: Optional list of node IDs to add as state fields
                  (enables proper streaming of node outputs)
        extra_fields: Optional dict of additional field names to types
                      (used for loop state fields with custom reducers)

    Returns:
        State class with proper annotations and smart reducers
    """
    annotations = {}

    for field_name, field_def in state_schema.fields.items():
        # Map JSON schema types to Python types
        python_type = _map_json_type_to_python(field_def.type)

        # Apply smart reducer if specified
        if field_def.reducer == ReducerType.ADD:
            # Create smart reducer that handles type coercion
            # This is where the magic happens - at STATE level, not NODE level
            smart_reducer = _create_smart_reducer(field_def.type)
            python_type = Annotated[python_type, smart_reducer]
        elif field_def.reducer == ReducerType.UPDATE:
            # For update reducer (merge dicts/objects)
            def update_reducer(left: Any, right: Any) -> dict:
                """Merge dictionaries with type safety"""
                if right is None:
                    return left if isinstance(left, dict) else {}

                # Ensure left is a dict
                if not isinstance(left, dict):
                    # If left is not a dict, start fresh with right
                    if isinstance(right, dict):
                        return right
                    else:
                        return {"result": right}

                # Now left is guaranteed to be a dict
                if isinstance(right, dict):
                    return {**left, **right}
                else:
                    # Non-dict value: wrap in a result key
                    return {**left, "result": right}
            python_type = Annotated[python_type, update_reducer]
        # ReducerType.NONE - no annotation, simple replacement

        annotations[field_name] = python_type

    # ⭐ Add node output fields to annotations
    # This is CRITICAL for LangGraph streaming to work correctly.
    # Without these annotations, node outputs may not be streamed properly.
    if node_ids:
        for node_id in node_ids:
            if node_id not in annotations:
                # Node outputs can be any type (dict, string, list, etc.)
                # Use Any type to be flexible
                annotations[node_id] = Any

    # ⭐ Add extra fields (e.g., loop state fields with custom reducers)
    if extra_fields:
        for field_name, field_type in extra_fields.items():
            if field_name not in annotations:
                annotations[field_name] = field_type
        logger.info(f"Added {len(extra_fields)} extra fields to state: {list(extra_fields.keys())}")

    # Create a class that behaves like a dict but has type annotations
    # LangGraph will instantiate this with **kwargs
    class DynamicState(dict):
        """Dynamically created state class with smart reducers"""
        __annotations__ = annotations

        def __init__(self, **kwargs):
            # Initialize with provided kwargs
            super().__init__(**kwargs)
            # Set attributes for easier access
            for key, value in kwargs.items():
                self[key] = value

    logger.info(f"Created state class with fields: {list(annotations.keys())}")
    if node_ids:
        logger.info(f"Added {len(node_ids)} node output fields to state")
    return DynamicState


def _map_json_type_to_python(field_type: StateFieldType) -> type:
    """Map JSON schema types to Python types"""
    mapping = {
        StateFieldType.STRING: str,
        StateFieldType.INTEGER: int,
        StateFieldType.FLOAT: float,
        StateFieldType.BOOLEAN: bool,
        StateFieldType.OBJECT: dict,
        StateFieldType.ARRAY: list,
        StateFieldType.MESSAGES: list,  # For message arrays
    }
    return mapping.get(field_type, Any)


# ==================== Loop Support ====================

def extract_loop_configs_from_edges(edges: List[EdgeDefinition]) -> List[LoopConfig]:
    """
    Extract all loop configurations from workflow edges.

    Args:
        edges: List of edge definitions

    Returns:
        List of LoopConfig objects found in edges
    """
    loop_configs = []
    for edge in edges:
        if edge.condition and edge.condition.type == "loop" and edge.condition.loop_config:
            loop_configs.append(edge.condition.loop_config)
    return loop_configs


def _coerce_for_comparison(source_value: Any, compare_value: Any) -> tuple:
    """Coerce a source/compare pair to numbers when both look numeric.

    Branch values arrive as strings (they come from templates and from text inputs in the
    builder), so without this "10" > "9" would compare lexicographically and be False.
    """
    if source_value is None or compare_value is None:
        return source_value, compare_value

    source_text, compare_text = str(source_value), str(compare_value)
    if source_text.lstrip('-').isdigit() and compare_text.lstrip('-').isdigit():
        return int(source_text), int(compare_text)

    try:
        return float(source_text), float(compare_text)
    except (TypeError, ValueError):
        return source_value, compare_value


# Derived from the schema Literal so the two can never drift; `evaluate_branch_condition`
# rejects anything outside it.
_BRANCH_OPERATORS = frozenset(get_args(ComparisonOperator))


def evaluate_branch_condition(operator_name: str, source_value: Any, compare_value: Any) -> bool:
    """Evaluate one if_else branch comparison.

    Module-level and pure so it can be tested without building a graph, and so the served
    operator palette, the ComparisonOperator Literal and this implementation can be asserted
    equal by `test_branch_operators_are_consistent`.

    Unlike the pre-split implementation this raises on an unrecognised operator instead of
    silently evaluating False — a typo used to make a branch quietly unreachable forever.
    """
    if operator_name not in _BRANCH_OPERATORS:
        raise ValueError(
            f"Unknown branch operator {operator_name!r}. "
            f"Expected one of: {', '.join(sorted(_BRANCH_OPERATORS))}"
        )

    if operator_name == "is_empty":
        return source_value in (None, "", [], {})
    if operator_name == "is_not_empty":
        return source_value not in (None, "", [], {})
    if operator_name == "is_true":
        return source_value is True or str(source_value).strip().lower() in ("true", "1", "yes")
    if operator_name == "is_false":
        return source_value is False or str(source_value).strip().lower() in ("false", "0", "no")

    if operator_name == "matches_regex":
        try:
            return re.search(str(compare_value), str(source_value)) is not None
        except re.error as e:
            raise ValueError(f"Invalid regex {compare_value!r} in branch condition: {e}") from e

    source_value, compare_value = _coerce_for_comparison(source_value, compare_value)

    if operator_name == "equals":
        return source_value == compare_value or str(source_value) == str(compare_value)
    if operator_name == "not_equals":
        return source_value != compare_value and str(source_value) != str(compare_value)
    if operator_name == "contains":
        return str(compare_value) in str(source_value)
    if operator_name == "not_contains":
        return str(compare_value) not in str(source_value)
    if operator_name == "starts_with":
        return str(source_value).startswith(str(compare_value))
    if operator_name == "ends_with":
        return str(source_value).endswith(str(compare_value))

    # Ordering comparisons. Python 3 raises TypeError across incomparable types; surface that as
    # a message naming the offending values rather than an opaque traceback from inside a node.
    try:
        if operator_name == "greater_than":
            return source_value > compare_value
        if operator_name == "less_than":
            return source_value < compare_value
        if operator_name == "greater_than_or_equal":
            return source_value >= compare_value
        if operator_name == "less_than_or_equal":
            return source_value <= compare_value
    except TypeError as e:
        raise ValueError(
            f"Cannot compare {source_value!r} {operator_name} {compare_value!r}: "
            f"incomparable types ({type(source_value).__name__} vs {type(compare_value).__name__})"
        ) from e

    raise ValueError(f"Unhandled branch operator {operator_name!r}")


def resolve_route_target(decision: str, routes: Dict[str, str]) -> Optional[str]:
    """Match an LLM's free-text reply against the keys of a `routes` mapping.

    LLMs rarely answer with exactly the route key — they answer "positive", "Positive.",
    or "The sentiment is positive". Matching is therefore progressively looser: exact, then
    case-insensitive, then containment either way, longest key first so that a key like
    "not_approved" cannot be shadowed by "approved".
    """
    if not decision or not routes:
        return None

    if decision in routes:
        return routes[decision]

    normalized = decision.strip().lower()
    for key, target in routes.items():
        if key.strip().lower() == normalized:
            return target

    for key in sorted(routes, key=len, reverse=True):
        key_normalized = key.strip().lower()
        if key_normalized and (key_normalized in normalized or normalized in key_normalized):
            return routes[key]

    return None


def extract_loop_configs_from_nodes(nodes: List[NodeDefinition]) -> List[tuple]:
    """
    Extract loop configurations from loop nodes.

    Args:
        nodes: List of node definitions

    Returns:
        List of tuples (node_id, LoopConfig) for loop nodes
    """
    loop_node_configs = []
    for node in nodes:
        if node.type == NodeType.LOOP and node.loop_config:
            loop_node_configs.append((node.id, node.loop_config))
    return loop_node_configs


def resolve_containers(nodes, edges) -> Dict[str, "Container"]:
    """Bodies of every `loop` node, derived from membership.

    Adapts validated `NodeDefinition` / `EdgeDefinition` objects to the plain-dict form the
    derivation works in. The derivation stays dict-based on purpose: the canvas, the layout engine
    and the compile boundary all reach it without importing this module or Pydantic, and the same
    function answers "what is inside this container" for all four callers. One answer instead of
    four walks is the entire point of the phase.
    """
    node_dicts = []
    for node in nodes:
        node_type = node.type.value if hasattr(node.type, "value") else str(node.type)
        config_field = NODE_TYPE_TO_CONFIG_FIELD.get(node_type)
        config = getattr(node, config_field, None) if config_field else None
        node_dicts.append(
            {
                "id": node.id,
                "type": node_type,
                "parent_id": getattr(node, "parent_id", None),
                "config": config.model_dump() if hasattr(config, "model_dump") else (config or {}),
            }
        )
    edge_dicts = [{"source": e.source, "target": e.target} for e in edges]
    return derive_containers(node_dicts, edge_dicts)


def loop_body_entry(container: Optional["Container"], loop_config: LoopConfig) -> Optional[str]:
    """Where an iteration begins.

    Membership first, `body_target` second. The fallback is not dead code during the rollout: an
    editing client that has not shipped the container change yet still writes the old shape, and a
    workflow saved by it must keep running.
    """
    if container and container.entry:
        return container.entry
    return loop_config.body_target


def loop_cycle_sources(container: Optional["Container"], loop_config: LoopConfig) -> List[str]:
    """Which nodes hand control back to the controller at the end of an iteration.

    A LIST, where the old shape had one `body_end` field. That difference is the bug fix: an
    `if_else` inside a loop has one tail per branch, and under the old shape every branch except
    the one named by `body_end` ran and then fell out of the loop entirely.
    """
    if container and container.exits:
        return list(container.exits)
    tail = loop_config.body_end or loop_config.body_target
    return [tail] if tail else []


def get_loop_state_fields(loop_config: LoopConfig) -> Dict[str, Any]:
    """
    Generate state field annotations for a loop.

    Each loop creates these state fields:
    - {loop_id}_iteration: int - Current iteration index (0-based)
    - {loop_id}_item: Any - Current item (FOREACH mode only)
    - {loop_id}_index: int - Current index in collection (FOREACH mode only)
    - {loop_id}_results: list - Accumulated results (if accumulate=True)
    - {loop_id}_completed: bool - Whether loop has finished
    - {loop_id}_collection_size: int - Size of collection (FOREACH mode only)

    Args:
        loop_config: Loop configuration

    Returns:
        Dict of field names to Python types
    """
    loop_id = loop_config.loop_id
    fields = {
        f"{loop_id}_iteration": int,
        f"{loop_id}_initialized": bool,  # CRITICAL: Track if loop has been initialized (must be in state schema for persistence)
        f"{loop_id}_completed": bool,
    }

    if loop_config.accumulate:
        # Use smart reducer for results accumulation
        fields[f"{loop_id}_results"] = Annotated[list, _create_smart_reducer(StateFieldType.ARRAY)]

    if loop_config.mode == LoopMode.FOREACH:
        fields[f"{loop_id}_item"] = Any
        fields[f"{loop_id}_index"] = int
        fields[f"{loop_id}_collection_size"] = int

    return fields


def create_loop_routing_function(
    loop_config: LoopConfig,
    resolve_reference_func: Callable
) -> Callable[[Dict[str, Any]], str]:
    """
    Create a routing function for loop control.

    This function is called after each iteration to determine whether to:
    - Continue the loop (return body_target)
    - Exit the loop (return exit_target)

    Args:
        loop_config: Loop configuration
        resolve_reference_func: Function to resolve {{ref}} references

    Returns:
        Routing function for LangGraph conditional edges
    """
    loop_id = loop_config.loop_id

    def loop_routing(state: Dict[str, Any]) -> str:
        """Route based on loop condition"""
        iteration = state.get(f"{loop_id}_iteration", 0)
        completed = state.get(f"{loop_id}_completed", False)

        # If already marked as completed, exit
        if completed:
            logger.info(f"Loop '{loop_id}' already completed, exiting to: {loop_config.exit_target}")
            return loop_config.exit_target

        # Safety check: max_iterations
        if iteration >= loop_config.max_iterations:
            logger.warning(f"Loop '{loop_id}' hit max_iterations ({loop_config.max_iterations}), force exiting")
            return loop_config.exit_target

        # Mode-specific checks
        if loop_config.mode == LoopMode.FOR:
            # Get iterations count
            if loop_config.iterations is not None:
                max_iter = loop_config.iterations
            elif loop_config.iterations_ref:
                max_iter = resolve_reference_func(state, loop_config.iterations_ref)
                if max_iter is None:
                    logger.warning(f"Loop '{loop_id}' iterations_ref resolved to None, exiting")
                    return loop_config.exit_target
                max_iter = int(max_iter)
            else:
                max_iter = 0

            if iteration >= max_iter:
                logger.info(f"Loop '{loop_id}' FOR completed ({iteration}/{max_iter}), exiting to: {loop_config.exit_target}")
                return loop_config.exit_target
            else:
                logger.info(f"Loop '{loop_id}' FOR continuing ({iteration}/{max_iter}), next body: {loop_config.body_target}")
                return loop_config.body_target

        elif loop_config.mode == LoopMode.FOREACH:
            collection_size = state.get(f"{loop_id}_collection_size", 0)

            if iteration >= collection_size:
                logger.info(f"Loop '{loop_id}' FOREACH completed ({iteration}/{collection_size}), exiting to: {loop_config.exit_target}")
                return loop_config.exit_target
            else:
                logger.info(f"Loop '{loop_id}' FOREACH continuing ({iteration}/{collection_size}), next body: {loop_config.body_target}")
                return loop_config.body_target

        elif loop_config.mode == LoopMode.WHILE:
            # Evaluate condition
            try:
                namespace = {"state": state}
                should_continue = safe_eval(loop_config.condition, namespace)

                if should_continue:
                    logger.info(f"Loop '{loop_id}' WHILE condition True, continuing to: {loop_config.body_target}")
                    return loop_config.body_target
                else:
                    logger.info(f"Loop '{loop_id}' WHILE condition False, exiting to: {loop_config.exit_target}")
                    return loop_config.exit_target
            except Exception as e:
                logger.error(f"Loop '{loop_id}' WHILE condition evaluation failed: {e}")
                return loop_config.exit_target

        # Fallback
        return loop_config.exit_target

    return loop_routing


def create_loop_parallel_routing_function(
    loop_config: LoopConfig,
    resolve_reference_func: Callable,
    body_entry: Optional[str] = None,
) -> Callable[[Dict[str, Any]], List[Send]]:
    """
    Create a routing function for parallel FOREACH execution using LangGraph Send API.

    This function fans out to multiple parallel executions of the body node,
    one for each item in the collection.

    Args:
        loop_config: Loop configuration (must be FOREACH mode with parallel=True)
        resolve_reference_func: Function to resolve {{ref}} references

    Returns:
        Routing function that returns list of Send objects
    """
    loop_id = loop_config.loop_id

    def parallel_routing(state: Dict[str, Any]) -> List[Send]:
        """Fan out to parallel executions"""
        # Resolve collection
        collection = resolve_reference_func(state, loop_config.collection)

        if collection is None or not isinstance(collection, (list, tuple)):
            logger.warning(f"Loop '{loop_id}' collection resolved to non-iterable: {type(collection)}")
            return []

        if len(collection) == 0:
            logger.info(f"Loop '{loop_id}' collection is empty, no parallel executions")
            return []

        # Create Send for each item
        sends = []
        for index, item in enumerate(collection):
            # Each Send creates a parallel execution with its own state update
            send_state = {
                f"{loop_id}_item": item,
                f"{loop_id}_index": index,
                f"{loop_id}_iteration": index,
                f"{loop_id}_collection_size": len(collection),
            }
            sends.append(Send(body_entry or loop_config.body_target, send_state))
            logger.debug(f"Loop '{loop_id}' parallel Send[{index}]: item={item}")

        logger.info(f"Loop '{loop_id}' created {len(sends)} parallel Send executions")
        return sends

    return parallel_routing


# ==================== LLM Usage Tracking ====================

async def record_llm_usage(
    db: AsyncSession,
    organization_id: str,
    user_id: str,
    llm_config: LLMConfig,
    credential_id: str,
    auth_type: str,
    response: Any = None,
    success: bool = True,
    error_message: Optional[str] = None,
    input_tokens: Optional[int] = None,
    output_tokens: Optional[int] = None,
    cache_read_tokens: Optional[int] = None,
    cache_write_tokens: Optional[int] = None,
    composer_chat_id: Optional[str] = None,
    run_id: Optional[str] = None,
    workflow_id: Optional[str] = None,
    mcp_request_identity: Any = None,
) -> None:
    """
    Record LLM usage with token tracking.

    Token counts can be provided directly (input_tokens/output_tokens)
    or extracted from a LangChain response object. Direct values take
    priority over response extraction.

    Args:
        db: Database session
        organization_id: Organization ID
        user_id: User ID
        llm_config: LLM configuration used
        credential_id: Credential ID used for the LLM call
        auth_type: Authentication type (oauth2, api_key, bearer_token )

        response: LLM response object (AIMessage with usage metadata), optional
        success: Whether the LLM call succeeded
        error_message: Error message if call failed
        input_tokens: Pre-computed input token count (skips response parsing)
        output_tokens: Pre-computed output token count (skips response parsing)
        cache_read_tokens: Prompt-cache hits are included in input_tokens.
        cache_write_tokens: Prompt-cache writes. Same relationship to input_tokens.
    """
    try:
        # Use pre-computed tokens if provided, otherwise extract from response
        if input_tokens is None and output_tokens is None and response is not None:
            input_tokens, output_tokens = _extract_tokens_from_response(response)
            if cache_read_tokens is None and cache_write_tokens is None:
                cache_read_tokens, cache_write_tokens = extract_cache_tokens(
                    getattr(response, "usage_metadata", None)
                )

        # Log the usage
        usage_service = UsageService(db)

        # Convert credential_id to UUID if it's a string
        credential_uuid = uuid.UUID(credential_id) if isinstance(credential_id, str) else credential_id

        await usage_service.record_usage(
            user_id=None if mcp_request_identity is not None else user_id,
            organization_id=organization_id,
            credential_id=credential_uuid,
            integration_name=llm_config.integration_name,
            integration_type="llm_provider",
            service_name=llm_config.model_id,
            auth_type=auth_type,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_write_tokens=cache_write_tokens,
            success=success,
            error_message=error_message,
            composer_chat_id=composer_chat_id,
            run_id=run_id,
            workflow_id=workflow_id,
            mcp_request_identity=mcp_request_identity,
        )

        logger.info(
            f"Logged LLM usage: {llm_config.integration_name}/{llm_config.model_id} "
            f"(input: {input_tokens}, output: {output_tokens})"
        )

    except Exception as e:
        # Don't fail the workflow if logging fails
        logger.error(f"Failed to log LLM usage: {e}", exc_info=True)
        if mcp_request_identity is not None:
            raise


def _extract_tokens_from_response(response: Any) -> tuple:
    """
    Extract token counts from a LangChain response object.

    Supports multiple formats:
    1. usage_metadata (LangChain v0.3+ / Anthropic)
    2. response_metadata.token_usage (OpenAI)
    3. response_metadata.usage (generic)
    4. additional_kwargs.usage (fallback)

    Returns:
        (input_tokens, output_tokens) tuple
    """
    input_tokens = None
    output_tokens = None

    if hasattr(response, 'usage_metadata') and response.usage_metadata:
        usage = response.usage_metadata
        input_tokens = usage.get('input_tokens') or usage.get('prompt_tokens')
        output_tokens = usage.get('output_tokens') or usage.get('completion_tokens')
    elif hasattr(response, 'response_metadata') and response.response_metadata:
        metadata = response.response_metadata

        if 'token_usage' in metadata and metadata['token_usage']:
            usage = metadata['token_usage']
            input_tokens = usage.get('prompt_tokens')
            output_tokens = usage.get('completion_tokens')
        elif 'usage' in metadata and metadata['usage']:
            usage = metadata['usage']
            input_tokens = usage.get('prompt_tokens') or usage.get('input_tokens')
            output_tokens = usage.get('completion_tokens') or usage.get('output_tokens')

    if not input_tokens and not output_tokens:
        if hasattr(response, 'additional_kwargs') and response.additional_kwargs:
            if 'usage' in response.additional_kwargs:
                usage = response.additional_kwargs['usage']
                input_tokens = usage.get('prompt_tokens') or usage.get('input_tokens')
                output_tokens = usage.get('completion_tokens') or usage.get('output_tokens')

    return input_tokens, output_tokens


def extract_cache_tokens(usage: Any) -> tuple:
    """Pull the prompt-cache breakdown out of one LangChain ``usage_metadata`` mapping.

    Returns ``(cache_read, cache_write)``, each an int (0 when the provider reported nothing).

    These are a BREAKDOWN of ``input_tokens``, never an addition to it — langchain-core defines
    ``UsageMetadata.input_tokens`` as "the sum of all input token types", so a caller that adds
    these back onto the prompt total double-counts.

    Provider coverage differs and the difference is load-bearing:
      - Anthropic-native reports BOTH ``cache_read`` and ``cache_creation``.
      - langchain-openai (our managed OpenRouter path) maps only
        ``prompt_tokens_details.cached_tokens -> cache_read``; it has no cache_creation mapping,
        so writes read as 0 there. That is a real blind spot, not a bug in this function — it is
        one of the things the telemetry exists to expose, so we do not synthesise a value.
    """
    if not usage:
        return 0, 0

    def _detail(container, key):
        if container is None:
            return 0
        if isinstance(container, dict):
            return int(container.get(key) or 0)
        return int(getattr(container, key, 0) or 0)

    details = (
        usage.get("input_token_details")
        if isinstance(usage, dict)
        else getattr(usage, "input_token_details", None)
    )
    cache_read = _detail(details, "cache_read")
    cache_write = _detail(details, "cache_creation")

    # OpenAI-compat fallback: some paths surface the raw provider shape instead of the
    # normalised details mapping.
    if not cache_read and isinstance(usage, dict):
        cache_read = _detail(usage.get("prompt_tokens_details"), "cached_tokens")

    return cache_read, cache_write


# ==================== LLM Initialization ====================

async def initialize_llm(
    llm_config: LLMConfig,
    db: AsyncSession,
    organization_id: str,
    user_id: Optional[str],
    max_tokens: Optional[int] = None,
    request_metadata: Optional[Dict[str, str]] = None,
) -> tuple[Any, Dict[str, Any]]:
    """
    Initialize an LLM with credential resolution.

    Args:
        llm_config: LLM configuration
        db: Database session
        organization_id: Organization ID
        user_id: User ID
        max_tokens: Optional output token cap. If None, provider default is used.
        request_metadata: Local context. Kept out of provider request headers.

    Returns:
        Tuple of (Initialized LLM model, credential_data dict)
        credential_data includes: credential_id, auth_type
    """
    # Follow explicit replacements before credential lookup and usage recording.
    from ..services.model_resolution_service import get_model_resolution_service
    catalog = get_model_resolution_service()
    _effective_model_id = catalog.resolve_effective_model_id(
        llm_config.integration_name, llm_config.model_id
    )
    if _effective_model_id and _effective_model_id != llm_config.model_id:
        logger.info(
            "[llm] routing %s/%s -> %s (deprecation/maintenance)",
            llm_config.integration_name, llm_config.model_id, _effective_model_id,
        )
        llm_config.model_id = _effective_model_id

    # Resolve credential
    llm_credential_data = await get_credential_for_integration(
        db=db,
        organization_id=organization_id,
        integration_name=llm_config.integration_name,
        integration_type="llm_provider",
        user_id=user_id,
        service_name=llm_config.model_id,
        credential_id=llm_config.credential_id
    )

    # Resolve model name
    actual_model_name = resolve_model_name(
        integration_name=llm_config.integration_name,
        model_id=llm_config.model_id,
        provider_id=llm_config.provider_id
    )

    auth_data = llm_credential_data["auth_data"]

    # Select the transport from the same integration as the credential. A workflow
    # cannot redirect a key by supplying a different provider or an arbitrary base URL.
    integration = llm_config.integration_name
    transports = {
        "bedrock": "bedrock", "openai": "openai", "anthropic": "anthropic",
        "gemini": "google_genai", "xai": "xai", "openrouter": "openai", "local_model": "openai",
    }
    if integration not in transports:
        raise ValueError("Choose a configured LLM integration")
    model_config = catalog.get_model_config(integration, llm_config.model_id) or {}
    # Only accept known options from the installed catalog. Some models reject
    # even the default temperature and some have smaller caps than Composer.
    generation = {}
    if model_config.get("supports_temperature", True) and llm_config.temperature is not None:
        generation["temperature"] = llm_config.temperature
    if max_tokens is not None:
        limit = model_config.get("max_output_tokens")
        generation["max_tokens"] = min(max_tokens, limit) if limit else max_tokens

    if integration == "bedrock":
        from langchain_aws import ChatBedrockConverse

        aws_access_key_id = auth_data.get("aws_access_key_id")
        aws_secret_access_key = auth_data.get("aws_secret_access_key")
        if not aws_access_key_id or not aws_secret_access_key:
            raise ValueError("Enter both AWS access credentials")
        region_name = auth_data.get("region_name", "us-east-1")
        aws_session_token = auth_data.get("aws_session_token")
        bedrock_model_id = actual_model_name
        _inference_profile_providers = ("anthropic.", "amazon.", "meta.", "mistral.", "cohere.", "ai21.")
        if (
            actual_model_name.startswith(_inference_profile_providers)
            and not actual_model_name.startswith(("us.", "eu.", "ap.", "global."))
        ):
            region_prefix = region_name.split("-")[0] if region_name else "us"
            geographies = model_config.get("bedrock_geographies")
            if geographies:
                # These models have national AU/JP profiles, not an AP profile.
                # Never widen the user's data region to global automatically.
                region_prefix = {
                    "ap-southeast-2": "au", "ap-southeast-4": "au",
                    "ap-northeast-1": "jp", "ap-northeast-3": "jp",
                }.get(region_name, region_prefix)
                if region_prefix not in geographies:
                    raise ValueError("Choose a Bedrock model with an inference profile for this region")
            bedrock_model_id = f"{region_prefix}.{actual_model_name}"
            logger.info(
                f"Converted to inference profile: {actual_model_name} -> "
                f"{bedrock_model_id} (integration={llm_config.integration_name})"
            )

        bedrock_kwargs = {
            "model_id": bedrock_model_id,
            "region_name": region_name,
            **generation,
        }
        if aws_access_key_id:
            bedrock_kwargs["aws_access_key_id"] = aws_access_key_id
        if aws_secret_access_key:
            bedrock_kwargs["aws_secret_access_key"] = aws_secret_access_key
        if aws_session_token:
            bedrock_kwargs["aws_session_token"] = aws_session_token

        llm = ChatBedrockConverse(**bedrock_kwargs)
    else:
        # Standard providers use init_chat_model with api_key
        api_key = auth_data.get("api_key")
        if not api_key:
            raise ValueError(
                f"No API key found for LLM provider {llm_config.integration_name}"
            )

        model_string = f"{transports[integration]}:{actual_model_name}"

        init_kwargs: Dict[str, Any] = {
            "api_key": api_key,
            **generation,
            "max_retries": 4,  # retry pre-stream 429/5xx (default was 2)
            "timeout": 90,     # fail fast instead of riding the 600s executor timeout
        }
        if integration == "openai" and model_config.get("use_responses_api"):
            # GPT-6 tools require Responses. Disable server-side response storage.
            init_kwargs.update(use_responses_api=True, store=False)

        # OpenRouter BYOK: an OpenAI-compatible gateway reached via a base_url
        # override. The catalog sets provider_id="openai" so init_chat_model
        # dispatches to ChatOpenAI; here we (1) force the "openai:" provider
        # prefix so OpenRouter slugs containing "/" (e.g.
        # "anthropic/claude-3.7-sonnet") are not misparsed as a provider, and
        # (2) point the client at OpenRouter. Keyed on integration_name so the
        # direct openai / anthropic / bedrock BYOK paths are never affected.
        if llm_config.integration_name == "openrouter":
            model_string = f"openai:{actual_model_name}"
            init_kwargs["base_url"] = "https://openrouter.ai/api/v1"
            init_kwargs["use_responses_api"] = False
        elif integration == "local_model":
            from app.services.local_model import configuration

            configured = configuration()
            if not configured or configured[1] != llm_config.model_id:
                raise ValueError("Choose the local model configured for this installation")
            init_kwargs["base_url"] = configured[0]
            init_kwargs["use_responses_api"] = False

        else:
            from app.services.model_endpoints import custom_base
            custom = custom_base(integration, auth_data)
            if custom:
                # google-genai appends the API version itself.
                init_kwargs["base_url"] = custom.removesuffix("/v1beta") if integration == "gemini" else custom

        logger.info(
            f"Initializing LLM: {model_string} (max_tokens={max_tokens})"
        )
        llm = init_chat_model(model_string, **init_kwargs)

    logger.info(f"[LLM_INIT] Initialized {actual_model_name} successfully")

    # Return LLM and credential data for usage tracking
    return llm, llm_credential_data


# ==================== Node Function Factory ====================

class NodeFunctionFactory:
    """Factory for creating node functions from configuration"""

    def __init__(
        self,
        db: AsyncSession,
        organization_id: str,
        user_id: str,
        run_id: Optional[str] = None,
        redis_service: Optional[Any] = None,
        enable_token_streaming: bool = False,
        batch_interval_ms: int = 500,
        db_session_maker: Optional[Callable] = None,
        scenario_override: Optional[str] = None,
        mcp_request_identity: Any = None,
    ):
        self.db = db
        self.organization_id = organization_id
        self.user_id = user_id
        self.run_id = run_id  # For token streaming
        self.redis_service = redis_service  # For publishing streaming events
        self.enable_token_streaming = enable_token_streaming  # Only for simple LLM mode
        self.batch_interval_ms = batch_interval_ms  # Batch interval for streaming (500ms default)
        self.db_session_maker = db_session_maker  # For parallel node DB session isolation
        # If set, forces this scenario for every node LLM init (simple_chat / chat_with_knowledge).
        # If None, scenario is inferred per node type (LLM/Conditional -> workflow_llm_node, Agent -> workflow_agent_node).
        self.scenario_override = scenario_override
        self.mcp_request_identity = mcp_request_identity
        # Set by a caller that can attribute a CHILD run's usage — a sub-workflow bills the
        # parent's organization, and the run-id chain has to reach the usage row or the cost is
        # unattributable. None until a run path threads it through; the sub-workflow node refuses
        # rather than running a child whose spend lands nowhere.
        self.execution_context = None
        self._llm_cache: Dict[str, Any] = {}  # Cache initialized LLMs
        self._tool_cache: Dict[str, Any] = {}  # Cache initialized tools

    def _resolve_node_max_tokens(
        self, llm_cfg: LLMConfig, default_scenario: str
    ) -> tuple[str, Optional[int]]:
        """Resolve (scenario, max_tokens) for a node-level LLM call."""
        from .llm_max_tokens_resolver import resolve_max_tokens
        scenario = self.scenario_override or default_scenario
        return scenario, resolve_max_tokens(
            scenario=scenario,
            integration_name=llm_cfg.integration_name,
            model_id=llm_cfg.model_id,
        )

    def _get_default_retry_config(self) -> RetryConfig:
        """Get default retry configuration (2 retries = 3 total attempts)"""
        return RetryConfig(
            max_attempts=3,
            initial_interval=1.0,
            backoff_factor=2.0,
            retry_on_error_types=["TimeoutError", "ConnectionError", "HTTPError"]
        )

    def _default_retry_config_for(self, node_def: NodeDefinition) -> RetryConfig:
        """Retry policy for a node whose author did not set one.

        Almost every node gets the standard 3 attempts. The exception is a MUTATING Files node:
        `write` and `append` are not idempotent, and `_should_retry_error` does not match on
        exception type — it substring-scans the message, so any storage-layer error mentioning an
        https URL trips the "HTTPError" test. Re-running an append that actually succeeded but
        reported a transport failure would duplicate the appended text, and a caller has no way to
        tell that happened. Silent data corruption is a worse outcome than a failed run, so these
        get exactly one attempt.

        Read operations keep the default: they are idempotent, so a retry can only help. An author
        who sets `retry_config` explicitly overrides this and owns the consequence.
        """
        if (
            node_def.type == NodeType.FILES
            and node_def.files_config is not None
            and node_def.files_config.operation in (FilesOperation.WRITE, FilesOperation.APPEND)
        ):
            return RetryConfig(max_attempts=1)
        return self._get_default_retry_config()

    def _should_retry_error(
        self,
        error: Exception,
        retry_config: RetryConfig
    ) -> bool:
        """Check if error type is in the retry list"""
        error_type_name = type(error).__name__
        # Also check base classes
        for error_type in retry_config.retry_on_error_types:
            if error_type_name == error_type:
                return True
            # Check if error is instance of common error types
            if error_type == "TimeoutError" and "timeout" in str(error).lower():
                return True
            if error_type == "ConnectionError" and "connect" in str(error).lower():
                return True
            if error_type == "HTTPError" and "http" in str(error).lower():
                return True
        return False

    def _wrap_with_retry_and_events(
        self,
        node_func: Callable,
        node_id: str,
        node_name: Optional[str],
        retry_config: Optional[RetryConfig] = None
    ) -> Callable:
        """
        Wrap a node function with retry logic and event emission.

        Emits the following events:
        - node_started: When node begins execution
        - node_retry: When a retry attempt is made (with attempt number)
        - node_error: When all retry attempts fail

        Args:
            node_func: The original node function
            node_id: The node's unique identifier
            node_name: Human-readable node name (optional)
            retry_config: Retry configuration (defaults to 2 retries)

        Returns:
            Wrapped function with retry and event capabilities
        """
        # Use provided config or default (2 retries)
        retry_cfg = retry_config or self._get_default_retry_config()
        redis_service = self.redis_service
        run_id = self.run_id

        async def wrapped_node(state: Dict[str, Any], config: RunnableConfig | None = None) -> Dict[str, Any]:
            """
            Wrapped node function with retry and event emission.

            Args:
                state: The workflow state
                config: LangGraph RunnableConfig (not used, events go directly to Redis)
            """
            display_name = node_name or node_id

            # Emit node_started event directly to Redis
            if redis_service and run_id:
                await redis_service.publish_event(run_id, {
                    "type": "node_started",
                    "node": node_id,
                    "name": display_name,
                    "timestamp": time.time()
                })
            logger.info(f"[NODE_EVENT] node_started: {node_id}")

            last_error = None
            for attempt in range(1, retry_cfg.max_attempts + 1):
                try:
                    # Execute the actual node function
                    result = await node_func(state)
                    return result

                except Exception as e:
                    last_error = e
                    error_type = type(e).__name__
                    error_msg = str(e)
                    # Use a machine-readable code when the provider supplies one.
                    error_code = getattr(e, "code", None)

                    # Check if this is the last attempt
                    is_last_attempt = attempt >= retry_cfg.max_attempts

                    # Check if we should retry this error type
                    should_retry = (
                        not is_last_attempt and
                        self._should_retry_error(e, retry_cfg)
                    )

                    if should_retry:
                        # Calculate backoff delay
                        delay = retry_cfg.initial_interval * (
                            retry_cfg.backoff_factor ** (attempt - 1)
                        )

                        # Emit node_retry event directly to Redis
                        if redis_service and run_id:
                            await redis_service.publish_event(run_id, {
                                "type": "node_retry",
                                "node": node_id,
                                "name": display_name,
                                "attempt": attempt,
                                "max_attempts": retry_cfg.max_attempts,
                                "error_type": error_type,
                                "error_message": error_msg,
                                "next_retry_in": delay,
                                "timestamp": time.time()
                            })
                        logger.warning(
                            f"[NODE_RETRY] {node_id} attempt {attempt}/"
                            f"{retry_cfg.max_attempts} failed: {error_type}. "
                            f"Retrying in {delay}s..."
                        )

                        # Wait before retry
                        await asyncio.sleep(delay)
                    else:
                        # Either last attempt or non-retryable error
                        # Emit node_error event directly to Redis
                        if redis_service and run_id:
                            await redis_service.publish_event(run_id, {
                                "type": "node_error",
                                "node": node_id,
                                "name": display_name,
                                "error_type": error_type,
                                "error_message": error_msg,
                                "reason": error_code,
                                "attempt": attempt,
                                "max_attempts": retry_cfg.max_attempts,
                                "recoverable": False,
                                "timestamp": time.time()
                            })
                        logger.error(
                            f"[NODE_ERROR] {node_id} failed after "
                            f"{attempt} attempts: {error_type}: {error_msg}"
                        )

                        # Re-raise the error to stop workflow
                        raise

            # Should not reach here, but just in case
            if last_error:
                raise last_error
            return {}

        return wrapped_node

    def _extract_json_from_response(self, content: str) -> Optional[Dict[str, Any]]:
        """
        Extract JSON from LLM response that may contain markdown or explanatory text.

        Handles cases where LLM returns:
        - Pure JSON
        - JSON wrapped in markdown code blocks (```json ... ```)
        - JSON with surrounding explanatory text
        - Python dict syntax (single quotes instead of double quotes)

        Args:
            content: Raw LLM response content

        Returns:
            Parsed JSON as dict, or None if extraction fails
        """
        import ast

        if not content or not isinstance(content, str):
            return None

        content = content.strip()

        # Helper function to try parsing with both JSON and Python literal eval
        def try_parse(text: str) -> Optional[Dict[str, Any]]:
            # 1. Try standard JSON first
            try:
                result = json.loads(text)
                if isinstance(result, dict):
                    return result
            except json.JSONDecodeError:
                pass

            # 2. Try Python literal eval (handles single quotes, True/False/None)
            try:
                result = ast.literal_eval(text)
                if isinstance(result, dict):
                    return result
            except (ValueError, SyntaxError):
                pass

            # 3. Try converting Python syntax to JSON syntax
            try:
                # Replace Python-style single quotes with double quotes
                # Be careful with apostrophes in strings
                json_text = text
                # Replace True/False/None with JSON equivalents
                json_text = re.sub(r'\bTrue\b', 'true', json_text)
                json_text = re.sub(r'\bFalse\b', 'false', json_text)
                json_text = re.sub(r'\bNone\b', 'null', json_text)

                # Try to replace single quotes with double quotes
                # This is a simplified approach - may not work for all cases
                # First, temporarily replace escaped single quotes
                json_text = json_text.replace("\\'", "___ESCAPED_QUOTE___")
                # Replace single quotes with double quotes
                json_text = json_text.replace("'", '"')
                # Restore escaped quotes
                json_text = json_text.replace("___ESCAPED_QUOTE___", "'")

                result = json.loads(json_text)
                if isinstance(result, dict):
                    return result
            except (json.JSONDecodeError, Exception):
                pass

            return None

        # 1. Try direct parsing
        result = try_parse(content)
        if result:
            return result

        # 2. Try extracting from markdown code blocks
        code_block_patterns = [
            r'```json\s*([\s\S]*?)\s*```',  # ```json ... ```
            r'```python\s*([\s\S]*?)\s*```',  # ```python ... ```
            r'```\s*([\s\S]*?)\s*```',       # ``` ... ```
        ]

        for pattern in code_block_patterns:
            match = re.search(pattern, content)
            if match:
                extracted = match.group(1).strip()
                result = try_parse(extracted)
                if result:
                    return result

        # 3. Try finding dict/JSON object in the text (starts with { ends with })
        start_idx = content.find('{')
        if start_idx != -1:
            # Find matching closing brace
            brace_count = 0
            end_idx = -1
            in_string = False
            escape_next = False
            quote_char = None

            for i, char in enumerate(content[start_idx:], start_idx):
                if escape_next:
                    escape_next = False
                    continue

                if char == '\\':
                    escape_next = True
                    continue

                if char in ('"', "'") and not in_string:
                    in_string = True
                    quote_char = char
                elif char == quote_char and in_string:
                    in_string = False
                    quote_char = None
                elif not in_string:
                    if char == '{':
                        brace_count += 1
                    elif char == '}':
                        brace_count -= 1
                        if brace_count == 0:
                            end_idx = i
                            break

            if end_idx != -1:
                extracted = content[start_idx:end_idx + 1]
                result = try_parse(extracted)
                if result:
                    return result

        # 4. If all else fails, return None
        logger.warning(f"[_extract_json_from_response] Failed to extract JSON from content (length: {len(content)})")
        return None

    async def create_node_function(
        self,
        node_def: NodeDefinition
    ) -> Callable:
        """
        Create a node function from node definition.

        All node functions are wrapped with retry logic and event emission.
        Events emitted:
        - node_started: When node begins execution
        - node_retry: When a retry attempt is made
        - node_error: When all retry attempts fail

        Args:
            node_def: Node definition

        Returns:
            Async callable function for the node (wrapped with retry/events)
        """
        logger.info(
            f"Creating node function for: {node_def.id} (type: {node_def.type})"
        )

        # Create the base node function based on type
        if node_def.type == NodeType.LLM:
            node_func = await self._create_llm_node(node_def)
        elif node_def.type == NodeType.TOOL:
            node_func = await self._create_tool_node(node_def)
        elif node_def.type == NodeType.AGENT:
            node_func = await self._create_agent_node(node_def)
        elif node_def.type == NodeType.INTERRUPT:
            # Interrupt nodes are NOT wrapped with retry
            # They require user interaction and should not auto-retry
            return self._create_interrupt_node(node_def)
        elif node_def.type == NodeType.FUNCTION:
            node_func = self._create_function_node(node_def)
        elif node_def.type == NodeType.TRANSFORMER:
            # Transformer nodes are pure data transformations
            # They don't make external calls, so no retry needed
            # But we still emit node_started event
            node_func = self._create_transformer_node(node_def)
        elif node_def.type == NodeType.IF_ELSE:
            # Pure comparison, no external calls — but still wrapped for retry/events below so
            # a branch node shows up in the run timeline like every other node.
            node_func = self._create_if_else_node(node_def)
        elif node_def.type == NodeType.LLM_ROUTER:
            node_func = await self._create_llm_router_node(node_def)
        elif node_def.type == NodeType.CONDITIONAL:
            # Only reachable for a legacy node the read-time normalizer could not classify —
            # an unconfigured `conditional` dropped on the canvas, or one declaring an LLM
            # decision with no LLM configured. Those rows load and save (they always did), but
            # they have never been able to build a graph. Fail here, by name, as before.
            raise ValueError(
                f"Node {node_def.id} is an unconfigured legacy 'conditional' node and cannot "
                f"run. Configure it as if_else, llm_router or loop, or remove it."
            )
        elif node_def.type == NodeType.LOOP:
            # Unreachable by design: WorkflowBuilder.build_workflow intercepts loop nodes and
            # substitutes _create_loop_controller_node before reaching the factory. That
            # interception is load-bearing — it is what keeps the fan-in guard's one-shot latch
            # off a loop node, which would otherwise cap every loop at a single iteration.
            raise ValueError(
                f"Loop node {node_def.id} reached the node factory. Loop nodes are graph-build "
                f"directives and must be substituted by build_workflow, not built as nodes."
            )
        elif node_def.type == NodeType.GUARDRAILS:
            # Guardrails nodes are validation nodes
            # They can block, warn, transform, or route based on validation results
            node_func = self._create_guardrails_node(node_def)
        elif node_def.type == NodeType.KNOWLEDGE:
            # Knowledge nodes retrieve context from knowledge bases
            # Supports native ModuleX KB and external providers (Qdrant, Pinecone, etc.)
            node_func = await self._create_knowledge_node(node_def)
        elif node_def.type == NodeType.FILES:
            # Files nodes read from / write to the organization's workspace files
            node_func = await self._create_files_node(node_def)
        elif node_def.type == NodeType.WORKFLOW:
            node_func = await self._create_sub_workflow_node(node_def)
        elif node_def.type == NodeType.EVALUATOR:
            node_func = await self._create_evaluator_node(node_def)
        elif node_def.type == NodeType.WAIT:
            node_func = self._create_wait_node(node_def)
        elif node_def.type == NodeType.MEMORY:
            node_func = await self._create_memory_node(node_def)
        elif node_def.type == NodeType.RESPONSE:
            # Pure state assembly — nothing to retry, but still wrapped below so a declared
            # response appears in the run timeline like every other step.
            node_func = self._create_response_node(node_def)
        elif node_def.type.value in TRIGGER_NODE_TYPES:
            # Unreachable when the run came through `load_runnable_definition`, which resolves the
            # entry before anything is built: the fired trigger has collapsed into `__start__` and
            # the others are pruned. Reaching here means a run path skipped that gate, so the
            # message says THAT rather than "Unsupported node type", which would send the reader
            # looking for a missing builder that was never supposed to exist.
            raise ValueError(
                f"Trigger node {node_def.id} reached the node factory. Triggers are entry points, "
                f"resolved by load_runnable_definition before the graph is built — this run path "
                f"did not go through it."
            )
        elif node_def.type == NodeType.NOTE:
            # Unreachable by design: build_workflow filters non-executing types out of
            # `enabled_nodes` before the factory is ever called. Named here so that if that filter
            # is ever dropped the failure says WHICH node and why, instead of falling through to
            # the generic "Unsupported node type".
            raise ValueError(
                f"Note node {node_def.id} reached the node factory. Notes are annotations and are "
                f"excluded from the graph build."
            )
        else:
            raise ValueError(f"Unsupported node type: {node_def.type}")

        # Wrap with retry and event emission
        # Uses node's retry_config if specified, otherwise defaults to 2 retries
        retry_config = node_def.retry_config or self._default_retry_config_for(node_def)
        wrapped_func = self._wrap_with_retry_and_events(
            node_func=node_func,
            node_id=node_def.id,
            node_name=node_def.name,
            retry_config=retry_config
        )

        return wrapped_func

    async def _create_llm_node(self, node_def: NodeDefinition) -> Callable:
        """Create LLM node function"""
        config = node_def.llm_config
        if not config:
            raise ValueError(f"LLM node {node_def.id} missing llm_config")

        # Initialize LLM and get credential data for usage tracking
        scenario, max_tokens = self._resolve_node_max_tokens(
            config.llm, default_scenario="workflow_llm_node"
        )
        llm, credential_data = await initialize_llm(
            config.llm,
            self.db,
            self.organization_id,
            self.user_id,
            max_tokens=max_tokens,
        )
        logger.info(
            f"[LLM_NODE {node_def.id}] scenario={scenario} max_tokens={max_tokens}"
        )

        # Cache it
        cache_key = f"{config.llm.integration_name}_{config.llm.model_id}"
        self._llm_cache[cache_key] = llm

        # Extract credential info for usage tracking
        credential_id = credential_data.get("credential_id")
        auth_type = credential_data.get("auth_type")

        async def llm_node(state: Dict[str, Any]) -> Dict[str, Any]:
            """LLM node function"""
            # Determine output key: use node ID (new) or legacy output_key
            output_key = node_def.id  # New: always use node ID

            # Check if working with messages state (special handling)
            # Legacy support: only if output_key explicitly set to "messages"
            is_messages_state = (
                config.output_key == "messages" and
                "messages" in state and
                isinstance(state.get("messages"), list)
            )

            if is_messages_state:
                # Messages state mode: Use existing conversation messages
                messages = state.get("messages", [])

                # Add system prompt if provided and not already present
                if config.system_prompt:
                    # Check if first message is already a system message
                    if not messages or not hasattr(messages[0], 'type') or messages[0].type != "system":
                        # Resolve {{nodeId.path}} references in system prompt
                        resolved_system_prompt = resolve_template_string(state, config.system_prompt)
                        messages = [SystemMessage(content=resolved_system_prompt)] + messages

                # ⭐ Token streaming with batching (only for simple LLM mode)
                if self.enable_token_streaming and self.run_id and self.redis_service:
                    # Create usage callback handler for token tracking
                    usage_callback = UsageMetadataCallbackHandler()

                    # Stream chunks from LLM with time-based batching
                    full_response = ""
                    chunk_batch = []
                    last_publish_time = time.time()
                    chunk_count = 0

                    async for chunk in llm.astream(messages, config={"callbacks": [usage_callback]}):
                        chunk_count += 1

                        # DEBUG: Log chunk info
                        logger.info(f"[CHUNK {chunk_count}] content_len={len(chunk.content) if hasattr(chunk, 'content') and chunk.content else 0}")

                        # Extract chunk content
                        raw_content = chunk.content if hasattr(chunk, 'content') else str(chunk)

                        # ChatBedrockConverse returns content as list of blocks
                        # e.g. [{'type': 'text', 'text': 'Hello', 'index': 0}]
                        if isinstance(raw_content, list):
                            chunk_content = "".join(
                                block.get("text", "") if isinstance(block, dict) else str(block)
                                for block in raw_content
                            )
                        else:
                            chunk_content = raw_content

                        if chunk_content:  # Skip empty chunks
                            full_response += chunk_content
                            chunk_batch.append(chunk_content)

                            # Check elapsed time
                            elapsed_ms = (time.time() - last_publish_time) * 1000

                            # Publish when batch interval reached
                            if elapsed_ms >= self.batch_interval_ms:
                                # ⭐ Publish node_update with accumulated content
                                await self.redis_service.publish_event(self.run_id, {
                                    "type": "node_update",
                                    "node": node_def.id,
                                    "output": {
                                        "messages": [
                                            {
                                                "type": "ai",
                                                "content": full_response
                                            }
                                        ]
                                    }
                                })

                                chunk_batch = []
                                last_publish_time = time.time()

                    # Publish remaining chunks
                    if chunk_batch:
                        # ⭐ Publish final node_update with accumulated content
                        await self.redis_service.publish_event(self.run_id, {
                            "type": "node_update",
                            "node": node_def.id,
                            "output": {
                                "messages": [
                                    {
                                        "type": "ai",
                                        "content": full_response
                                    }
                                ]
                            }
                        })

                    # Create final AIMessage with full response
                    response = AIMessage(content=full_response)

                    # Extract usage metadata from callback handler
                    logger.info(f"[CALLBACK] Total chunks: {chunk_count}")
                    logger.info(f"[CALLBACK] Captured usage_metadata: {usage_callback.usage_metadata}")

                    # Inject usage metadata into response
                    if usage_callback.usage_metadata:
                        # Get the model's usage data (callback stores by model name)
                        model_usage = None
                        for model_name, usage_data in usage_callback.usage_metadata.items():
                            model_usage = usage_data
                            break  # Use first (and typically only) model

                        if model_usage:
                            # Convert to standard usage_metadata format
                            response.usage_metadata = {
                                "input_tokens": model_usage.get("input_tokens"),
                                "output_tokens": model_usage.get("output_tokens"),
                                "total_tokens": model_usage.get("total_tokens")
                            }
                            logger.info(f"[CALLBACK] Injected usage_metadata into response: {response.usage_metadata}")
                else:
                    # No streaming - use regular invoke with callback
                    usage_callback = UsageMetadataCallbackHandler()
                    response = await llm.ainvoke(messages, config={"callbacks": [usage_callback]})
                    # Normalize list content (ChatBedrockConverse returns list of content blocks)
                    if isinstance(response.content, list):
                        response.content = "".join(
                            block.get("text", "") if isinstance(block, dict) else str(block)
                            for block in response.content
                        )

                    # Log captured usage
                    logger.info(f"[CALLBACK Non-streaming] Captured usage_metadata: {usage_callback.usage_metadata}")

                # ⭐ Record LLM usage (token tracking)
                try:
                    await record_llm_usage(
                        db=self.db,
                        organization_id=self.organization_id,
                        user_id=self.user_id,
                        llm_config=config.llm,
                        credential_id=credential_id,
                        auth_type=auth_type,
                        response=response,
                        success=True,
                        mcp_request_identity=self.mcp_request_identity,
                    )
                except Exception as e:
                    logger.error(f"Failed to record LLM usage: {e}", exc_info=True)
                    if self.mcp_request_identity is not None:
                        raise

                # Return AIMessage wrapped in list (will be appended by ADD reducer)
                # Use node ID as output key for new workflows
                return {output_key: [response]}
            else:
                # The node schema also maps legacy prompt_template to user_prompt.
                if config.user_prompt:
                    prompt = resolve_template_string(state, config.user_prompt)
                elif config.input_keys:
                    # Legacy: Concatenate input keys (deprecated)
                    prompt = " ".join(str(state.get(key, "")) for key in config.input_keys)
                else:
                    # Use a default input key
                    prompt = state.get("input", "")

                # Build messages
                messages = []
                if config.system_prompt:
                    # Resolve {{nodeId.path}} references in system prompt
                    resolved_system_prompt = resolve_template_string(state, config.system_prompt)
                    messages.append(SystemMessage(content=resolved_system_prompt))
                messages.append(HumanMessage(content=prompt))

                # Invoke LLM with callback handler
                usage_callback = UsageMetadataCallbackHandler()

                # Check if structured output is requested
                if config.structured_output_schema:
                    # Use with_structured_output for guaranteed JSON response
                    logger.info(f"[LLM Node] Using structured output mode with schema")
                    try:
                        # Normalize schema: ensure 'title' and 'description' exist at top level
                        # LangChain requires these for tool/function calling
                        # These become part of the tool definition the model sees
                        schema = config.structured_output_schema.copy()
                        if "title" not in schema:
                            schema["title"] = f"LLMOutput_{node_def.id[:8]}"
                        if "description" not in schema:
                            schema["description"] = "Structured output from LLM node"

                        # Let LangChain choose the best method for each provider automatically
                        # - Anthropic: uses tool calling internally
                        # - OpenAI: uses function calling
                        # - Others: uses appropriate method
                        # Not specifying 'method' allows LangChain to pick optimal approach.
                        # strict=True (opt-in per node via config.structured_output_strict)
                        # makes the provider fail fast on schema drift rather than coercing
                        # loosely. Default False preserves pre-langchain-1.3 behaviour.
                        structured_llm = llm.with_structured_output(
                            schema,
                            strict=config.structured_output_strict,
                        )

                        logger.info(f"[LLM Node] Using structured output with normalized schema: {schema}")
                        response = await structured_llm.ainvoke(messages, config={"callbacks": [usage_callback]})

                        # Handle different response types
                        if isinstance(response, dict):
                            content = response
                        elif hasattr(response, 'model_dump'):
                            # Pydantic model
                            content = response.model_dump()
                        elif hasattr(response, 'dict'):
                            # Pydantic v1
                            content = response.dict()
                        else:
                            # Try to convert to dict
                            content = dict(response) if response else {}

                        logger.info(f"[LLM Node] Structured output success, type: {type(response)}")
                    except Exception as structured_error:
                        # Fallback to regular invoke if structured output fails
                        logger.warning(f"[LLM Node] Structured output failed, falling back: {structured_error}")
                        response = await llm.ainvoke(messages, config={"callbacks": [usage_callback]})
                        raw_content = response.content if hasattr(response, 'content') else str(response)
                        # Normalize list content (ChatBedrockConverse)
                        if isinstance(raw_content, list):
                            raw_content = "".join(
                                block.get("text", "") if isinstance(block, dict) else str(block)
                                for block in raw_content
                            )

                        # Clean and parse JSON from response
                        content = self._extract_json_from_response(raw_content)
                        if content is None:
                            logger.error(f"[LLM Node] Failed to extract JSON from fallback response")
                            content = raw_content  # Keep as string if all else fails
                else:
                    # Regular text mode
                    response = await llm.ainvoke(messages, config={"callbacks": [usage_callback]})
                    content = response.content if hasattr(response, 'content') else str(response)
                    # Normalize list content (ChatBedrockConverse)
                    if isinstance(content, list):
                        content = "".join(
                            block.get("text", "") if isinstance(block, dict) else str(block)
                            for block in content
                        )

                # Log captured usage
                logger.info(f"[CALLBACK Normal mode] Captured usage_metadata: {usage_callback.usage_metadata}")

                # ⭐ Record LLM usage (token tracking)
                try:
                    await record_llm_usage(
                        db=self.db,
                        organization_id=self.organization_id,
                        user_id=self.user_id,
                        llm_config=config.llm,
                        credential_id=credential_id,
                        auth_type=auth_type,
                        response=response,
                        success=True,
                        mcp_request_identity=self.mcp_request_identity,
                    )
                except Exception as e:
                    logger.error(f"Failed to record LLM usage: {e}", exc_info=True)
                    if self.mcp_request_identity is not None:
                        raise

                # Return update to state using node ID as key
                # Smart reducer will handle type coercion automatically
                return {output_key: content}

        return llm_node

    async def _create_tool_node(self, node_def: NodeDefinition) -> Callable:
        """Create tool node function"""
        config = node_def.tool_config
        if not config:
            raise ValueError(f"Tool node {node_def.id} missing tool_config")

        # Store references for closure
        tool_def_dict = config.tool.model_dump()
        db_session_maker = self.db_session_maker
        organization_id = self.organization_id
        user_id = self.user_id

        if db_session_maker:
            # ⭐ Parallel-safe: Create new session for each tool invocation
            # This prevents SQLAlchemy session conflicts when nodes run in parallel
            async def tool_node(state: Dict[str, Any]) -> Dict[str, Any]:
                """Tool node function with isolated DB session"""
                output_key = node_def.id

                # Resolve all references in input_mapping using {{nodeId.path}} syntax
                tool_input = resolve_input_mapping(state, config.input_mapping)

                # Create new DB session for this tool invocation
                async with db_session_maker() as db:
                    tools = await create_tools_from_db_list(
                        db=db,
                        organization_id=organization_id,
                        user_id=user_id,
                        tool_definitions=[tool_def_dict],
                        mcp_request_identity=self.mcp_request_identity,
                    )

                    if not tools:
                        raise ValueError(
                            f"Failed to load tool: {config.tool.integration_name}.{config.tool.service_name}"
                        )

                    tool = tools[0]
                    result = await tool.ainvoke(tool_input)

                return {output_key: _unwrap_tool_output(result)}

            return tool_node
        else:
            # Fallback: Use shared session (for backwards compatibility)
            tools = await create_tools_from_db_list(
                db=self.db,
                organization_id=self.organization_id,
                user_id=self.user_id,
                tool_definitions=[tool_def_dict],
                mcp_request_identity=self.mcp_request_identity,
            )

            if not tools:
                raise ValueError(
                    f"Failed to load tool: {config.tool.integration_name}.{config.tool.service_name}"
                )

            tool = tools[0]

            async def tool_node(state: Dict[str, Any]) -> Dict[str, Any]:
                """Tool node function"""
                output_key = node_def.id
                tool_input = resolve_input_mapping(state, config.input_mapping)
                result = await tool.ainvoke(tool_input)
                return {output_key: _unwrap_tool_output(result)}

            return tool_node

    async def _create_agent_node(self, node_def: NodeDefinition) -> Callable:
        """Create agent node (LLM + tools in loop)"""
        config = node_def.agent_config
        if not config:
            raise ValueError(f"Agent node {node_def.id} missing agent_config")

        # Initialize LLM and get credential data for usage tracking
        scenario, max_tokens = self._resolve_node_max_tokens(
            config.llm, default_scenario="workflow_agent_node"
        )
        llm, credential_data = await initialize_llm(
            config.llm,
            self.db,
            self.organization_id,
            self.user_id,
            max_tokens=max_tokens,
        )
        logger.info(
            f"[AGENT_NODE {node_def.id}] scenario={scenario} max_tokens={max_tokens}"
        )

        # Extract credential info for usage tracking
        credential_id = credential_data.get("credential_id")
        auth_type = credential_data.get("auth_type")

        # Initialize tools
        tool_defs = [t.model_dump() for t in config.tools]
        tools = await create_tools_from_db_list(
            db=self.db,
            organization_id=self.organization_id,
            user_id=self.user_id,
            tool_definitions=tool_defs,
            mcp_request_identity=self.mcp_request_identity,
        ) if tool_defs else []

        # Bind tools to LLM
        llm_with_tools = llm.bind_tools(tools) if tools else llm
        tools_by_name = {tool.name: tool for tool in tools}

        # Create mapping from tool name to config (for parameter_defaults only)
        # Note: Agent Node does NOT support parameter_overrides - use Tool Node for that
        tool_configs_by_name = {}
        for tool_def in config.tools:
            # Match tool name patterns
            tool_name_variants = [
                f"{tool_def.integration_name}_{tool_def.service_name}",
                f"{tool_def.integration_name}-{tool_def.service_name}",
                tool_def.service_name,
            ]
            for tool in tools:
                if tool.name in tool_name_variants or tool.name.endswith(tool_def.service_name):
                    tool_configs_by_name[tool.name] = tool_def
                    break

        async def agent_node(state: Dict[str, Any]) -> Dict[str, Any]:
            """Agent node function"""
            # Determine output key: use node ID (new system)
            output_key = node_def.id

            # Resolve system prompt with {{nodeId.path}} references
            system_prompt = resolve_template_string(state, config.system_prompt)

            # Match the LLM node's prompt precedence, then support older agent inputs.
            if config.user_prompt:
                input_text = resolve_template_string(state, config.user_prompt)
            elif config.input_mapping:
                # New: Resolve input_mapping and convert to formatted string
                resolved_mapping = resolve_input_mapping(state, config.input_mapping)
                # Convert dict to readable string for the LLM
                if len(resolved_mapping) == 1:
                    # Single key: just use the value
                    input_text = str(list(resolved_mapping.values())[0])
                else:
                    # Multiple keys: format as key: value pairs
                    input_text = "\n".join(f"{k}: {v}" for k, v in resolved_mapping.items())
            elif config.input_keys:
                # Legacy: Concatenate input keys (deprecated)
                input_text = " ".join(str(state.get(key, "")) for key in config.input_keys)
            else:
                input_text = state.get("input", "")

            # Validate that input_text is not empty
            if not input_text or not str(input_text).strip():
                raise ValueError(
                    f"Agent node '{node_def.id}' has empty input. "
                    "Provide user_prompt or input_mapping in agent_config."
                )

            # Build messages
            messages = [
                SystemMessage(content=system_prompt),
                HumanMessage(content=input_text)
            ]

            # Agent loop
            iterations = 0
            while iterations < config.max_iterations:
                iterations += 1

                # Invoke LLM with callback handler
                usage_callback = UsageMetadataCallbackHandler()
                response = await llm_with_tools.ainvoke(messages, config={"callbacks": [usage_callback]})
                messages.append(response)

                # Log captured usage for this iteration
                logger.info(f"[CALLBACK Agent iteration {iterations}] Captured usage_metadata: {usage_callback.usage_metadata}")

                # ⭐ Record LLM usage for this iteration (token tracking)
                try:
                    await record_llm_usage(
                        db=self.db,
                        organization_id=self.organization_id,
                        user_id=self.user_id,
                        llm_config=config.llm,
                        credential_id=credential_id,
                        auth_type=auth_type,
                        response=response,
                        success=True,
                        mcp_request_identity=self.mcp_request_identity,
                    )
                except Exception as e:
                    logger.error(f"Failed to record LLM usage in agent loop: {e}", exc_info=True)
                    if self.mcp_request_identity is not None:
                        raise

                # Check for tool calls
                if not hasattr(response, 'tool_calls') or not response.tool_calls:
                    # No more tool calls, return final response
                    content = response.content if hasattr(response, 'content') else str(response)

                    # Try to parse JSON if content looks like JSON
                    if isinstance(content, str) and content.strip().startswith('{'):
                        try:
                            content = json.loads(content)
                            logger.debug(f"Agent response parsed as JSON object")
                        except json.JSONDecodeError:
                            pass  # Keep as string

                    # Return simple value using node ID as key
                    return {output_key: content}

                # Execute tools
                for tool_call in response.tool_calls:
                    tool = tools_by_name.get(tool_call["name"])
                    logger.info(f"[AGENT TOOL] Processing tool_call: name='{tool_call['name']}', args={tool_call.get('args', {})}")
                    if tool:
                        try:
                            # Get LLM-provided args
                            llm_args = dict(tool_call["args"]) if tool_call["args"] else {}
                            logger.info(f"[AGENT TOOL] LLM provided args: {llm_args}")

                            # Apply parameter_defaults only (Agent Node does NOT support parameter_overrides)
                            # If you need to override parameters, use Tool Node instead
                            tool_config = tool_configs_by_name.get(tool_call["name"])
                            if tool_config and tool_config.parameter_defaults:
                                resolved_defaults = resolve_input_mapping(state, tool_config.parameter_defaults)
                                for key, value in resolved_defaults.items():
                                    if key not in llm_args:
                                        llm_args[key] = value
                                        logger.info(f"[AGENT TOOL] Applied default for {key}: {value}")

                            logger.info(f"[AGENT TOOL] Final args for tool invocation: {llm_args}")
                            result = await tool.ainvoke(llm_args)

                            messages.append(
                                ToolMessage(
                                    content=str(result),
                                    tool_call_id=tool_call["id"]
                                )
                            )
                        except Exception as e:
                            logger.error(f"Tool execution failed: {e}")
                            messages.append(
                                ToolMessage(
                                    content=f"Error: {str(e)}",
                                    tool_call_id=tool_call["id"]
                                )
                            )

            # Max iterations reached
            final_content = messages[-1].content if hasattr(messages[-1], 'content') else "Max iterations reached"

            # Try to parse JSON if content looks like JSON
            if isinstance(final_content, str) and final_content.strip().startswith('{'):
                try:
                    final_content = json.loads(final_content)
                    logger.debug(f"Agent final response parsed as JSON object")
                except json.JSONDecodeError:
                    pass  # Keep as string

            # Return simple value using node ID as key
            return {output_key: final_content}

        return agent_node

    def _create_interrupt_node(self, node_def: NodeDefinition) -> Callable:
        """Create interrupt node (human-in-the-loop)"""
        config = node_def.interrupt_config
        if not config:
            raise ValueError(f"Interrupt node {node_def.id} missing interrupt_config")

        async def interrupt_node(state: Dict[str, Any]) -> Dict[str, Any]:
            """Interrupt node function"""
            # Determine output key: use node ID (new system)
            output_key = node_def.id

            # Resolve message template with {{nodeId.path}} references
            message = resolve_template_string(state, config.message)

            # Gather data to show (legacy data_keys support)
            interrupt_data = {
                key: state.get(key) for key in config.data_keys
            } if config.data_keys else {}

            # Create structured interrupt value with schema and examples
            interrupt_value = {
                "message": message,
                "data": interrupt_data
            }

            # Add JSON Schema if provided
            if config.resume_schema:
                interrupt_value["resume_schema"] = config.resume_schema

            # Add examples if provided
            if config.examples:
                interrupt_value["examples"] = config.examples

            # Call interrupt() - this pauses execution
            user_input = interrupt(interrupt_value)

            # Return user input using node ID as key
            if isinstance(user_input, dict):
                # If user provides dict, wrap it under node ID
                return {output_key: user_input}
            else:
                return {output_key: user_input}

        return interrupt_node

    async def _create_sub_workflow_node(self, node_def: NodeDefinition) -> Callable:
        """Run another workflow of the same organization as a step.

        The guard runs BEFORE the child starts, not as a depth counter discovered on the way down.
        A cycle caught late is a cycle that has already spent a level's worth of model calls, and
        because the timeout is per-run, A → B → A produces one slowly-dying run per level rather
        than one clean failure.
        """
        config = node_def.sub_workflow_config
        if not config:
            raise ValueError(f"Workflow node {node_def.id} missing sub_workflow_config")

        node_id = node_def.id
        child_id = config.workflow_id
        organization_id = self.organization_id
        db_session_maker = self.db_session_maker

        async def sub_workflow_node(state: Dict[str, Any]) -> Dict[str, Any]:
            from sqlalchemy import and_, select

            from app.models.workflow import Workflow
            from app.models.workflow_deployment import WorkflowDeployment
            from app.services.workflow_compile import load_runnable_entry

            chain: List[str] = list(state.get(CALL_CHAIN_KEY) or [])
            if child_id in chain:
                raise ValueError(
                    f"Workflow node {node_id}: {child_id} is already running in this chain "
                    f"({' -> '.join(chain)}). A workflow cannot call itself, directly or through "
                    f"another."
                )
            if len(chain) >= config.max_depth:
                raise ValueError(
                    f"Workflow node {node_id}: sub-workflow depth limit of {config.max_depth} "
                    f"reached ({' -> '.join(chain)})."
                )

            # Same organization, taken from the RUN. A child id is authored text, so checking it
            # against anything in config would let a workflow reach into another tenant.
            child = (
                await self.db.execute(
                    select(Workflow).where(
                        and_(
                            Workflow.id == uuid.UUID(child_id),
                            Workflow.organization_id == uuid.UUID(str(organization_id)),
                        )
                    )
                )
            ).scalar_one_or_none()
            if child is None:
                raise ValueError(
                    f"Workflow node {node_id}: no workflow {child_id} in this organization."
                )
            if not child.live_deployment_id:
                # The DEPLOYED version, never the draft: otherwise editing a child silently changes
                # every parent that calls it and deployment immutability means nothing.
                raise ValueError(
                    f"Workflow node {node_id}: {child.name!r} has no live deployment. Deploy it "
                    f"before calling it."
                )

            deployment = (
                await self.db.execute(
                    select(WorkflowDeployment).where(
                        WorkflowDeployment.id == child.live_deployment_id
                    )
                )
            ).scalar_one_or_none()
            if deployment is None:
                raise ValueError(
                    f"Workflow node {node_id}: {child.name!r} points at a deployment that no "
                    f"longer exists."
                )

            child_def, child_trigger_id = load_runnable_entry(deployment.workflow_schema)
            child_input = (
                resolve_input_mapping(state, config.input_mapping)
                if config.input_mapping else {}
            )
            # The chain travels WITH the input so it reaches the child's own sub-workflow nodes.
            # Inherited and extended, never reset — resetting is what makes a cycle invisible.
            child_input[CALL_CHAIN_KEY] = chain + [str(child.id)]

            if self.execution_context is None:
                # A child inherits the parent workspace and actor.
                raise ValueError(
                    f"Workflow node {node_id}: sub-workflow calls need the run's execution "
                    f"context for usage attribution, and this run path does not provide one yet."
                )

            from app.services.workflow_executor_service import execute_workflow_awaitable

            child_run_id = str(uuid.uuid4())
            logger.info(
                f"Workflow node {node_id}: running child {child.name!r} "
                f"(depth {len(chain) + 1}, run {child_run_id})"
            )
            outcome = await execute_workflow_awaitable(
                workflow_def=child_def,
                input_data=child_input,
                config={},
                run_id=child_run_id,
                thread_id=child_run_id,
                workflow_id=child.id,
                deployment_id=deployment.id,
                db_session_maker=db_session_maker,
                # Inherited so the child's usage bills the parent's organization and the run-id
                # chain reaches the usage row — otherwise a sub-workflow's cost is unattributable.
                execution_context=self.execution_context,
                timeout=config.timeout_seconds,
                trigger_node_id=child_trigger_id,
            )

            return {
                node_id: {
                    "workflow_id": str(child.id),
                    "run_id": child_run_id,
                    "status": getattr(outcome, "status", None),
                    "output": getattr(outcome, "output", None),
                }
            }

        return sub_workflow_node

    def _create_code_node(self, node_def: NodeDefinition) -> Callable:
        """Run the author's own code, in a sandbox, with referenced values injected as variables.

        Never in this process — see services/code_sandbox.py for why that is not a trade-off.

        A program that FAILS is not an error here: its traceback comes back as output. That is what
        lets the composer write a snippet, run it against real input, read the actual exception and
        fix it inside one turn, instead of persisting something that has never executed.
        """
        from app.services.code_sandbox import (
            SandboxUnavailable,
            clamp_timeout,
            get_sandbox,
        )

        config = node_def.function_config
        node_id = node_def.id
        language, code = config.language, config.code
        timeout_ms = clamp_timeout(config.timeout_ms)
        credential_ids = list(config.credentials or [])

        async def code_node(state: Dict[str, Any]) -> Dict[str, Any]:
            variables = (
                resolve_input_mapping(state, config.input_mapping)
                if config.input_mapping else {}
            )
            # Empty unless the author named credentials. A snippet that needed one token must not
            # be handed every token the organization holds.
            env = await self._resolve_sandbox_env(credential_ids)

            try:
                sandbox = get_sandbox()
                outcome = await sandbox.run(
                    language=language, code=code, variables=variables,
                    timeout_ms=timeout_ms, env=env,
                )
            except SandboxUnavailable as exc:
                # Named, not swallowed: "not configured" and "your code is broken" are different
                # problems with different owners, and a run must not confuse them.
                raise ValueError(f"Function node {node_id}: {exc}") from exc

            logger.info(
                f"Code node {node_id}: {language} ok={outcome.ok} "
                f"({outcome.execution_ms}ms, {len(variables)} variable(s))"
            )
            return {node_id: outcome.as_dict()}

        return code_node

    async def _resolve_sandbox_env(self, credential_ids: List[str]) -> Dict[str, str]:
        """Environment variables for a sandbox run.

        Empty today, and REFUSES rather than silently ignoring a request. Handing decrypted
        secrets to tenant-authored code is the single highest-risk operation in this feature, and
        every credential path in this codebase is integration-scoped — resolution needs the
        integration name, not just an id. Guessing that seam is how one tenant's code ends up
        holding another's token, so the config field is accepted and the behaviour is not
        approximated.

        Refusing loudly is the point: a snippet that expected a token and silently got nothing
        fails somewhere unrelated, and the author debugs their own code for an hour.
        """
        if not credential_ids:
            return {}
        raise ValueError(
            "Exposing credentials to sandboxed code is not enabled yet. Remove `credentials` from "
            "this node, or pass the value in through input_mapping from a node that has it."
        )

    def _create_function_node(self, node_def: NodeDefinition) -> Callable:
        """Create custom function node using dynamic function registry"""
        config = node_def.function_config
        if not config:
            raise ValueError(f"Function node {node_def.id} missing function_config")

        # Authored code and the built-ins are the same node type but different machines: one runs
        # in isolation with injected variables, the other calls a registered Python function here.
        if config.code:
            return self._create_code_node(node_def)

        # Get function from registry
        func = get_function(config.function_name)
        if not func:
            available = [f["name"] for f in list_functions()]
            raise ValueError(
                f"Unknown function: {config.function_name}. "
                f"Available functions: {available}"
            )

        async def function_node(state: Dict[str, Any]) -> Dict[str, Any]:
            """Function node with dynamic registry support"""
            # Determine output key: use node ID (new system)
            output_key = node_def.id

            # Resolve input_mapping with {{nodeId.path}} references (new system)
            if config.input_mapping:
                inputs = resolve_input_mapping(state, config.input_mapping)
            else:
                # Legacy: Get inputs from input_keys (deprecated)
                inputs = {key: state.get(key) for key in config.input_keys}

            # Get parameters from config
            params = config.parameters or {}

            try:
                # Execute the registered function
                result = await func.execute(inputs, params)

                if result.success:
                    return {output_key: result.data}
                else:
                    logger.error(f"Function {config.function_name} failed: {result.error}")
                    error_output = {"error": result.error, "success": False}
                    if result.data:
                        error_output.update(result.data)
                    return {output_key: error_output}

            except Exception as e:
                logger.error(f"Function {config.function_name} execution error: {e}")
                return {output_key: {"error": str(e), "success": False}}

        return function_node

    def _create_transformer_node(self, node_def: NodeDefinition) -> Callable:
        """Create transformer node for data transformations"""
        config = node_def.transformer_config
        if not config:
            raise ValueError(f"Transformer node {node_def.id} missing transformer_config")

        async def transformer_node(state: Dict[str, Any]) -> Dict[str, Any]:
            """Transformer node with chainable operations"""
            # Determine output key: use node ID (new system)
            output_key = node_def.id

            # Get source data - support new {{nodeId.path}} or legacy source_key
            if config.source:
                # New: resolve {{nodeId.path}} reference
                data = resolve_reference(state, config.source)
            elif config.source_key:
                # Legacy: direct state key lookup
                data = state.get(config.source_key)
            else:
                data = None

            if data is None:
                source_ref = config.source or config.source_key
                logger.warning(f"Transformer: source '{source_ref}' not found")
                return {output_key: None}

            # Apply operations in order
            result = data
            for op in config.operations:
                try:
                    result = self._apply_transform_operation(result, op, state)
                except Exception as e:
                    logger.error(f"Transform operation {op.type} failed: {e}")
                    return {output_key: {"error": str(e), "op": op.type.value}}

            return {output_key: result}

        return transformer_node

    def _apply_transform_operation(
        self,
        data: Any,
        op: Any,  # TransformOperation
        state: Dict[str, Any]
    ) -> Any:
        """Apply a single transformation operation"""
        from datetime import datetime
        import json
        import math

        op_type = op.type
        params = op.params or {}
        field = op.field

        # If field is specified, apply operation to that field only
        if field and isinstance(data, dict):
            # Support dot notation (e.g., "user.name")
            keys = field.split(".")
            target = data
            for key in keys[:-1]:
                target = target.get(key, {})

            if keys[-1] in target:
                target[keys[-1]] = self._apply_transform_operation(
                    target[keys[-1]],
                    type('Op', (), {'type': op_type, 'params': params, 'field': None})(),
                    state
                )
            return data

        # String operations
        if op_type == TransformOperationType.UPPERCASE:
            return str(data).upper() if data else data

        elif op_type == TransformOperationType.LOWERCASE:
            return str(data).lower() if data else data

        elif op_type == TransformOperationType.TRIM:
            return str(data).strip() if data else data

        elif op_type == TransformOperationType.CONCAT:
            separator = params.get("separator", "")
            values = params.get("values", [])
            # Resolve values from state if they're state keys
            resolved = []
            for v in values:
                if isinstance(v, str) and v.startswith("$"):
                    resolved.append(str(state.get(v[1:], "")))
                elif isinstance(v, str) and "{{" in v:
                    resolved.append(str(resolve_template_string(state, v)))
                else:
                    resolved.append(str(v))
            if data:
                resolved.insert(0, str(data))
            return separator.join(resolved)

        elif op_type == TransformOperationType.SPLIT:
            separator = params.get("separator", ",")
            if isinstance(separator, str) and "{{" in separator:
                separator = resolve_template_string(state, separator)
            return str(data).split(separator) if data else []

        elif op_type == TransformOperationType.REPLACE:
            old = params.get("old", "")
            new = params.get("new", "")
            # Resolve {{nodeId.path}} template references
            if isinstance(old, str) and "{{" in old:
                old = resolve_template_string(state, old)
            if isinstance(new, str) and "{{" in new:
                new = resolve_template_string(state, new)
            return str(data).replace(old, new) if data else data

        elif op_type == TransformOperationType.TEMPLATE:
            template = params.get("template", "")
            # Resolve {{nodeId.path}} references first
            if isinstance(template, str) and "{{" in template:
                template = resolve_template_string(state, template)
            # Then replace {key} with values from data (legacy syntax)
            result = template
            if isinstance(data, dict):
                for key, value in data.items():
                    result = result.replace(f"{{{key}}}", str(value))
            return result

        elif op_type == TransformOperationType.SUBSTRING:
            start = params.get("start", 0)
            end = params.get("end")
            return str(data)[start:end] if data else data

        # Object operations
        elif op_type == TransformOperationType.PICK:
            keys = params.get("keys", [])
            if isinstance(data, dict):
                return {k: data[k] for k in keys if k in data}
            return data

        elif op_type == TransformOperationType.OMIT:
            keys = params.get("keys", [])
            if isinstance(data, dict):
                return {k: v for k, v in data.items() if k not in keys}
            return data

        elif op_type == TransformOperationType.RENAME:
            mapping = params.get("mapping", {})  # {"old_key": "new_key"}
            if isinstance(data, dict):
                result = {}
                for k, v in data.items():
                    new_key = mapping.get(k, k)
                    result[new_key] = v
                return result
            return data

        elif op_type == TransformOperationType.MERGE:
            with_data = params.get("with", {})
            as_key = params.get("as_key")  # Optional key name for non-dict data

            # Resolve from state if it's a state key (legacy $key syntax)
            if isinstance(with_data, str) and with_data.startswith("$"):
                state_key = with_data[1:]
                with_data = state.get(state_key, {})
                # Use state key as default key name if as_key not specified
                if as_key is None and not isinstance(with_data, dict):
                    as_key = state_key

            # ⭐ Resolve {{...}} references in with_data values — preserve type for pure refs
            if isinstance(with_data, dict):
                resolved_with = {}
                for key, value in with_data.items():
                    if isinstance(value, str) and "{{" in value:
                        if value.startswith("{{") and value.endswith("}}"):
                            resolved_with[key] = resolve_reference(state, value)
                        else:
                            resolved_with[key] = resolve_template_string(state, value)
                    else:
                        resolved_with[key] = value
                with_data = resolved_with

            if isinstance(data, dict):
                if isinstance(with_data, dict):
                    return {**data, **with_data}
                elif as_key:
                    # Merge non-dict (array, string, etc.) under specified key
                    return {**data, as_key: with_data}
            return data

        elif op_type == TransformOperationType.FLATTEN:
            separator = params.get("separator", "_")
            if isinstance(data, dict):
                return self._flatten_dict(data, separator)
            return data

        elif op_type == TransformOperationType.NEST:
            # Support both "path" (e.g., "user.profile") and "key" (e.g., "workflow")
            path = params.get("path", "") or params.get("key", "")
            if path:
                keys = path.split(".")
                result = data
                for key in reversed(keys):
                    result = {key: result}
                return result
            return data

        elif op_type == TransformOperationType.DEFAULT:
            defaults = params.get("defaults", {})
            if isinstance(data, dict):
                result = dict(data)
                for k, v in defaults.items():
                    if k not in result or result[k] is None:
                        # Resolve {{nodeId.path}} references — preserve type for pure refs
                        if isinstance(v, str) and "{{" in v:
                            if v.startswith("{{") and v.endswith("}}"):
                                v = resolve_reference(state, v)
                            else:
                                v = resolve_template_string(state, v)
                        result[k] = v
                return result
            return data if data is not None else params.get("value")

        elif op_type == TransformOperationType.SET:
            key = params.get("key", "")
            value = params.get("value")
            # Resolve value from state if it's a state key
            if isinstance(value, str) and value.startswith("$"):
                value = state.get(value[1:])
            # Resolve {{nodeId.path}} references — preserve type for pure refs
            elif isinstance(value, str) and "{{" in value:
                if value.startswith("{{") and value.endswith("}}"):
                    value = resolve_reference(state, value)
                else:
                    value = resolve_template_string(state, value)
            if isinstance(data, dict) and key:
                result = dict(data)
                result[key] = value
                return result
            return data

        # Array operations
        elif op_type == TransformOperationType.MAP:
            operation = params.get("operation")  # e.g., {"type": "pick", "params": {...}}
            if isinstance(data, list) and operation:
                op_obj = type('Op', (), {
                    'type': TransformOperationType(operation.get("type")),
                    'params': operation.get("params", {}),
                    'field': None
                })()
                return [self._apply_transform_operation(item, op_obj, state) for item in data]
            return data

        elif op_type == TransformOperationType.FILTER:
            condition = params.get("condition", {})  # {"field": "status", "equals": "active"}
            if isinstance(data, list):
                field_name = condition.get("field")

                # Resolve {{nodeId.path}} references in condition values — preserve type for pure refs
                resolved_condition = {}
                for ck, cv in condition.items():
                    if isinstance(cv, str) and "{{" in cv:
                        if cv.startswith("{{") and cv.endswith("}}"):
                            resolved_condition[ck] = resolve_reference(state, cv)
                        else:
                            resolved_condition[ck] = resolve_template_string(state, cv)
                    else:
                        resolved_condition[ck] = cv

                result = []
                for item in data:
                    if isinstance(item, dict):
                        value = item.get(field_name)
                        match = True  # Default: include item

                        # Check each condition type
                        if "equals" in resolved_condition:
                            match = value == resolved_condition["equals"]
                        elif "not_equals" in resolved_condition:
                            match = value != resolved_condition["not_equals"]
                        elif "not_null" in resolved_condition and resolved_condition["not_null"]:
                            match = value is not None
                        elif "is_null" in resolved_condition and resolved_condition["is_null"]:
                            match = value is None
                        elif "contains" in resolved_condition:
                            match = resolved_condition["contains"] in str(value) if value else False
                        elif "greater_than" in resolved_condition:
                            try:
                                match = float(value) > float(resolved_condition["greater_than"])
                            except (TypeError, ValueError):
                                match = False
                        elif "less_than" in resolved_condition:
                            try:
                                match = float(value) < float(resolved_condition["less_than"])
                            except (TypeError, ValueError):
                                match = False
                        elif "in" in resolved_condition:
                            match = value in resolved_condition["in"]
                        elif "not_in" in resolved_condition:
                            match = value not in resolved_condition["not_in"]
                        elif "exists" in resolved_condition:
                            match = (field_name in item) == resolved_condition["exists"]

                        if match:
                            result.append(item)
                return result
            return data

        elif op_type == TransformOperationType.SORT:
            key = params.get("key")
            reverse = params.get("reverse", False)
            if isinstance(data, list):
                if key:
                    return sorted(data, key=lambda x: x.get(key) if isinstance(x, dict) else x, reverse=reverse)
                return sorted(data, reverse=reverse)
            return data

        elif op_type == TransformOperationType.FIRST:
            if isinstance(data, list) and data:
                return data[0]
            return None

        elif op_type == TransformOperationType.LAST:
            if isinstance(data, list) and data:
                return data[-1]
            return None

        elif op_type == TransformOperationType.COUNT:
            if isinstance(data, (list, dict, str)):
                return len(data)
            return 0

        elif op_type == TransformOperationType.SUM:
            key = params.get("key")
            if isinstance(data, list):
                if key:
                    return sum(item.get(key, 0) for item in data if isinstance(item, dict))
                return sum(data)
            return data

        elif op_type == TransformOperationType.AVG:
            key = params.get("key")
            if isinstance(data, list) and data:
                if key:
                    values = [item.get(key, 0) for item in data if isinstance(item, dict)]
                    return sum(values) / len(values) if values else 0
                return sum(data) / len(data)
            return 0

        elif op_type == TransformOperationType.GROUP_BY:
            key = params.get("key")
            if isinstance(data, list) and key:
                result = {}
                for item in data:
                    if isinstance(item, dict):
                        group_key = str(item.get(key, "unknown"))
                        if group_key not in result:
                            result[group_key] = []
                        result[group_key].append(item)
                return result
            return data

        elif op_type == TransformOperationType.UNIQUE:
            key = params.get("key")
            if isinstance(data, list):
                if key:
                    seen = set()
                    result = []
                    for item in data:
                        if isinstance(item, dict):
                            val = item.get(key)
                            if val not in seen:
                                seen.add(val)
                                result.append(item)
                    return result
                return list(set(data))
            return data

        elif op_type == TransformOperationType.REVERSE:
            if isinstance(data, list):
                return list(reversed(data))
            elif isinstance(data, str):
                return data[::-1]
            return data

        elif op_type == TransformOperationType.SLICE:
            start = params.get("start", 0)
            end = params.get("end")
            if isinstance(data, (list, str)):
                return data[start:end]
            return data

        # Type conversions
        elif op_type == TransformOperationType.TO_STRING:
            return str(data) if data is not None else ""

        elif op_type == TransformOperationType.TO_NUMBER:
            try:
                if isinstance(data, str):
                    return float(data) if "." in data else int(data)
                return float(data)
            except (ValueError, TypeError):
                return 0

        elif op_type == TransformOperationType.TO_BOOLEAN:
            if isinstance(data, str):
                return data.lower() in ("true", "1", "yes", "on")
            return bool(data)

        elif op_type == TransformOperationType.TO_ARRAY:
            if isinstance(data, list):
                return data
            elif isinstance(data, dict):
                return list(data.values())
            elif isinstance(data, str):
                return list(data)
            return [data]

        elif op_type == TransformOperationType.PARSE_JSON:
            if isinstance(data, str):
                try:
                    return json.loads(data)
                except json.JSONDecodeError:
                    return data
            return data

        elif op_type == TransformOperationType.TO_JSON:
            try:
                return json.dumps(data, default=str)
            except (TypeError, ValueError):
                return str(data)

        # Date operations
        elif op_type == TransformOperationType.FORMAT_DATE:
            format_str = params.get("format", "%Y-%m-%d %H:%M:%S")
            if isinstance(format_str, str) and "{{" in format_str:
                format_str = resolve_template_string(state, format_str)
            if isinstance(data, datetime):
                return data.strftime(format_str)
            elif isinstance(data, (int, float)):
                return datetime.fromtimestamp(data).strftime(format_str)
            return data

        elif op_type == TransformOperationType.PARSE_DATE:
            format_str = params.get("format", "%Y-%m-%d")
            if isinstance(format_str, str) and "{{" in format_str:
                format_str = resolve_template_string(state, format_str)
            if isinstance(data, str):
                try:
                    return datetime.strptime(data, format_str).isoformat()
                except ValueError:
                    return data
            return data

        # Math operations
        elif op_type == TransformOperationType.MATH:
            expression = params.get("expression", "")  # e.g., "x * 2 + 10"
            if isinstance(expression, str) and "{{" in expression:
                expression = resolve_template_string(state, expression)
            try:
                # Restricted AST evaluator (NOT eval — see safe_expr). `math.floor(x)` etc. still
                # work: the math module is bound in the namespace and safe_eval whitelists its pure
                # functions; everything else (attribute access, arbitrary calls) is rejected.
                return safe_eval(expression, {"x": data, "math": math})
            except Exception:
                return data

        elif op_type == TransformOperationType.ROUND:
            decimals = params.get("decimals", 0)
            try:
                return round(float(data), decimals)
            except (ValueError, TypeError):
                return data

        elif op_type == TransformOperationType.ABS:
            try:
                return abs(float(data))
            except (ValueError, TypeError):
                return data

        elif op_type == TransformOperationType.MIN:
            if isinstance(data, list):
                return min(data) if data else None
            return data

        elif op_type == TransformOperationType.MAX:
            if isinstance(data, list):
                return max(data) if data else None
            return data

        return data

    def _flatten_dict(self, d: Dict, separator: str = "_", parent_key: str = "") -> Dict:
        """Flatten a nested dictionary"""
        items = []
        for k, v in d.items():
            new_key = f"{parent_key}{separator}{k}" if parent_key else k
            if isinstance(v, dict):
                items.extend(self._flatten_dict(v, separator, new_key).items())
            else:
                items.append((new_key, v))
        return dict(items)

    def _create_if_else_node(self, node_def: NodeDefinition) -> Callable:
        """Create an if_else branch node.

        The node does not route. It resolves which branch matched and publishes it as
        `{node_id: {"matched_target": ...}}`; WorkflowBuilder.build_workflow attaches the
        LangGraph conditional edges that read that key. Both if_else and llm_router use this
        same contract, which is why one routing closure in build_workflow serves both.
        """
        config = node_def.if_else_config
        if not config:
            raise ValueError(f"if_else node {node_def.id} missing if_else_config")

        async def if_else_node(state: Dict[str, Any]) -> Dict[str, Any]:
            node_id = node_def.id
            matched_target = None

            if config.expression_branches:
                for branch in config.expression_branches:
                    # Resolve source value (e.g. {{input}} or {{nodeId.field}})
                    source_value = resolve_template_string(state, branch.source)
                    compare_value = branch.value
                    # Resolve {{nodeId.path}} in the compare value too, for dynamic comparisons
                    if isinstance(compare_value, str) and "{{" in compare_value:
                        compare_value = resolve_template_string(state, compare_value)

                    if evaluate_branch_condition(branch.operator, source_value, compare_value):
                        matched_target = branch.target
                        logger.info(
                            f"[IF_ELSE {node_id}] Branch matched: {branch.id} -> {matched_target} "
                            f"(source={source_value}, operator={branch.operator}, value={compare_value})"
                        )
                        break

            elif config.expression:
                # Legacy form: evaluate a Python expression and look its result up in `routes`.
                namespace = {"state": state}
                try:
                    result = safe_eval(config.expression, namespace)
                except Exception as e:
                    # Deliberately not fatal: falling through to default_target keeps a
                    # misconfigured expression from killing the whole run.
                    logger.error(f"[IF_ELSE {node_id}] Expression evaluation failed: {e}")
                else:
                    matched_target = resolve_route_target(str(result), config.routes or {})

            if matched_target is None and config.default_target:
                matched_target = config.default_target
                logger.info(f"[IF_ELSE {node_id}] No branch matched, using default: {matched_target}")

            if matched_target:
                return {node_id: {"matched_target": matched_target}}

            # No match and no default: build_workflow's routing closure falls back to END.
            logger.warning(f"[IF_ELSE {node_id}] No branch matched and no default_target set")
            return {}

        return if_else_node

    async def _create_llm_router_node(self, node_def: NodeDefinition) -> Callable:
        """Create an llm_router node — an LLM picks the branch.

        Publishes the same `{node_id: {"matched_target": ...}}` contract as if_else.

        Before the node-type split this wrote `llm_routing_decision` instead, which nothing in
        the codebase ever read and which was not even a declared state channel; no conditional
        edge was attached either. The node therefore paid for an LLM call and then fell through
        to whatever plain edges existed — fanning out to ALL of them in parallel when there was
        more than one. Routing here is real.
        """
        config = node_def.llm_router_config
        if not config:
            raise ValueError(f"llm_router node {node_def.id} missing llm_router_config")

        scenario, max_tokens = self._resolve_node_max_tokens(
            config.llm, default_scenario="workflow_llm_node"
        )
        llm, credential_data = await initialize_llm(
            config.llm,
            self.db,
            self.organization_id,
            self.user_id,
            max_tokens=max_tokens,
        )
        logger.info(
            f"[LLM_ROUTER {node_def.id}] scenario={scenario} max_tokens={max_tokens}"
        )

        # Extract credential info for usage tracking
        credential_id = credential_data.get("credential_id")
        auth_type = credential_data.get("auth_type")

        async def llm_router_node(state: Dict[str, Any]) -> Dict[str, Any]:
            node_id = node_def.id

            if config.prompt_template:
                prompt = resolve_template_string(state, config.prompt_template)
            else:
                prompt = str(state)

            # Name the options explicitly. Without this the model has to guess the vocabulary
            # and its reply rarely matches a route key.
            prompt = (
                f"{prompt}\n\n"
                f"Reply with exactly one of the following options and nothing else: "
                f"{', '.join(config.routes)}"
            )

            usage_callback = UsageMetadataCallbackHandler()
            response = await llm.ainvoke(
                [HumanMessage(content=prompt)], config={"callbacks": [usage_callback]}
            )

            logger.info(f"[CALLBACK LLMRouter] Captured usage_metadata: {usage_callback.usage_metadata}")

            # ⭐ Record LLM usage for routing decisions (token tracking)
            try:
                await record_llm_usage(
                    db=self.db,
                    organization_id=self.organization_id,
                    user_id=self.user_id,
                    llm_config=config.llm,
                    credential_id=credential_id,
                    auth_type=auth_type,
                    response=response,
                    success=True,
                    mcp_request_identity=self.mcp_request_identity,
                )
            except Exception as e:
                logger.error(f"Failed to record LLM usage in llm_router node: {e}", exc_info=True)
                if self.mcp_request_identity is not None:
                    raise

            decision = response.content.strip()
            matched_target = resolve_route_target(decision, config.routes)

            if matched_target:
                logger.info(f"[LLM_ROUTER {node_id}] decision={decision!r} -> {matched_target}")
            elif config.default_target:
                matched_target = config.default_target
                logger.info(
                    f"[LLM_ROUTER {node_id}] decision={decision!r} matched no route, "
                    f"using default: {matched_target}"
                )
            else:
                logger.warning(
                    f"[LLM_ROUTER {node_id}] decision={decision!r} matched no route "
                    f"(routes={list(config.routes)}) and no default_target set"
                )
                return {}

            return {node_id: {"matched_target": matched_target}}

        return llm_router_node

    def _create_guardrails_node(self, node_def: NodeDefinition) -> Callable:
        """Create guardrails validation node"""
        config = node_def.guardrails_config
        if not config:
            raise ValueError(f"Guardrails node {node_def.id} missing guardrails_config")

        async def guardrails_node(state: Dict[str, Any]) -> Dict[str, Any]:
            """Guardrails validation node with multiple validation types"""
            output_key = node_def.id

            # Get source data
            source_data = resolve_reference(state, config.source)
            if source_data is None:
                logger.warning(f"Guardrails: source '{config.source}' not found")
                return {output_key: {
                    "valid": False,
                    "error": f"Source data not found: {config.source}",
                    "validations": {}
                }}

            # Convert to string for text-based validations
            source_text = str(source_data) if not isinstance(source_data, str) else source_data

            # Track validation results
            validation_results = {
                "json_validation": None,
                "regex_validation": None,
                "hallucination_check": None,
                "pii_detection": None
            }
            all_passed = True
            transformed_data = source_data
            pii_findings = []

            # ==================== JSON Validation ====================
            if config.json_validation and config.json_validation.enabled:
                json_result = self._validate_json_schema(
                    source_data,
                    config.json_validation.schema_def,
                    config.json_validation.strict_mode
                )
                validation_results["json_validation"] = json_result
                if not json_result["valid"]:
                    all_passed = False

            # ==================== Regex Validation ====================
            if config.regex_validation and config.regex_validation.enabled:
                regex_result = self._validate_regex(
                    source_text,
                    config.regex_validation.pattern,
                    config.regex_validation.flags,
                    config.regex_validation.match_mode,
                    config.regex_validation.negate,
                    config.regex_validation.error_message
                )
                validation_results["regex_validation"] = regex_result
                if not regex_result["valid"]:
                    all_passed = False

            # ==================== PII Detection ====================
            if config.pii_detection and config.pii_detection.enabled:
                # Use source_data directly - _detect_pii handles both strings and objects
                pii_result = self._detect_pii(
                    source_data,
                    config.pii_detection.pii_types,
                    config.pii_detection.custom_patterns,
                    config.pii_detection.language
                )
                validation_results["pii_detection"] = pii_result
                pii_findings = pii_result.get("findings", [])

                if pii_findings:
                    if config.pii_detection.action == "block":
                        all_passed = False
                    elif config.pii_detection.action == "mask":
                        # Mask PII in the data
                        transformed_data = self._mask_pii(
                            source_data,
                            pii_findings,
                            config.pii_detection.mask_char,
                            config.pii_detection.mask_preserve_length
                        )
                    # "flag" action just continues with warning

            # ==================== Hallucination Check (Placeholder) ====================
            if config.hallucination_check and config.hallucination_check.enabled:
                # Placeholder for future knowledge base integration
                hallucination_result = {
                    "valid": True,
                    "checked": False,
                    "message": "Hallucination check requires knowledge base configuration (coming soon)",
                    "method": config.hallucination_check.method,
                    "knowledge_base_id": config.hallucination_check.knowledge_base_id
                }
                validation_results["hallucination_check"] = hallucination_result

                # If knowledge base is not configured, just warn
                if not config.hallucination_check.knowledge_base_id:
                    logger.warning(
                        f"Guardrails node {node_def.id}: Hallucination check enabled but "
                        f"knowledge_base_id not configured. Skipping check."
                    )

            # ==================== Determine Final Result ====================
            # Check if we should continue on partial failure
            if config.continue_on_partial_failure:
                # Count passed validations
                passed_count = sum(
                    1 for v in validation_results.values()
                    if v is not None and v.get("valid", True)
                )
                total_count = sum(1 for v in validation_results.values() if v is not None)
                all_passed = passed_count > 0  # At least one must pass

            # Build result
            result = {
                "valid": all_passed,
                "source": config.source,
                "validations": validation_results,
                "original_data": source_data,
                "transformed_data": transformed_data if transformed_data != source_data else None,
                "pii_findings": pii_findings if pii_findings else None
            }

            # Handle failure actions
            if not all_passed:
                if config.on_failure == GuardrailsAction.BLOCK:
                    result["blocked"] = True
                    result["error"] = "Guardrails validation failed"
                elif config.on_failure == GuardrailsAction.WARN:
                    result["warning"] = "Guardrails validation failed but continuing"
                    logger.warning(f"Guardrails warning for node {node_def.id}: {validation_results}")
                elif config.on_failure == GuardrailsAction.ROUTE:
                    result["route_to"] = config.failure_route
                elif config.on_failure == GuardrailsAction.TRANSFORM:
                    result["transformed"] = True

            return {output_key: result}

        return guardrails_node

    async def _create_knowledge_node(self, node_def: NodeDefinition) -> Callable:
        """Create knowledge retrieval node.

        Retrieves context from native ModuleX knowledge bases (using
        SearchService) for RAG workflows. External vector databases are
        regular integrations queried through integration nodes.

        The node resolves the query from references, retrieves relevant chunks,
        and formats the output according to the configured output_format.
        """
        config = node_def.knowledge_config
        if not config:
            raise ValueError(f"Knowledge node {node_def.id} missing knowledge_config")

        # Store references for closure
        db_session_maker = self.db_session_maker
        organization_id = self.organization_id

        async def knowledge_node(state: Dict[str, Any]) -> Dict[str, Any]:
            """Knowledge retrieval node function"""
            output_key = node_def.id

            # Resolve query - always use template resolution for consistency
            # query_from_input is deprecated but supported for backwards compatibility
            query = None

            if config.query_from_input:
                # When query_from_input is True, look for common query field names in state
                # Workflow input is merged directly into state (not under "input" key)
                query = (
                    state.get("query") or
                    state.get("question") or
                    state.get("input") or
                    state.get("user_input") or
                    state.get("message") or
                    ""
                )
                # If it's a dict (e.g., from nested input), extract the query
                if isinstance(query, dict):
                    query = query.get("query", query.get("input", query.get("text", str(query))))

            # If no query found from input or query_from_input is False,
            # resolve from config.query using template references
            if not query and config.query:
                query = resolve_template_string(state, config.query)

            # Ensure query is a string
            if query and not isinstance(query, str):
                query = str(query)

            if not query:
                logger.warning(
                    f"Knowledge node {node_def.id}: Empty query. "
                    f"query_from_input={config.query_from_input}, "
                    f"config.query='{config.query}', "
                    f"state keys={list(state.keys())}"
                )
                return {output_key: {
                    "chunks": [],
                    "context": "",
                    "error": "Empty query",
                    "total_results": 0
                }}

            # Log the resolved query (truncate if too long)
            query_preview = query[:100] + "..." if len(query) > 100 else query
            logger.info(f"Knowledge node {node_def.id}: Query='{query_preview}'")

            try:
                result = await self._query_native_kb(
                    config=config,
                    query=query,
                    organization_id=organization_id,
                    db_session_maker=db_session_maker
                )

                return {output_key: result}

            except Exception as e:
                logger.error(f"Knowledge node {node_def.id} error: {e}")
                if self.mcp_request_identity is not None:
                    raise
                return {output_key: {
                    "chunks": [],
                    "context": "",
                    "error": str(e),
                    "total_results": 0
                }}

        return knowledge_node

    async def _query_native_kb(
        self,
        config: KnowledgeNodeConfig,
        query: str,
        organization_id: str,
        db_session_maker
    ) -> Dict[str, Any]:
        """Query native ModuleX knowledge base using SearchService."""
        from uuid import UUID as PyUUID
        from .knowledge import SearchService
        from ..models.credential import OrganizationIntegrationCredential
        from ..models.knowledge_base import KnowledgeBase

        # Convert string IDs to UUID for database queries
        org_uuid = PyUUID(organization_id) if isinstance(organization_id, str) else organization_id
        cred_uuid = PyUUID(config.credential_id) if isinstance(config.credential_id, str) else config.credential_id

        async with db_session_maker() as db:
            # Get credential to find the linked knowledge base
            from sqlalchemy import select
            result = await db.execute(
                select(OrganizationIntegrationCredential)
                .where(OrganizationIntegrationCredential.credential_id == cred_uuid)
                .where(OrganizationIntegrationCredential.organization_id == org_uuid)
            )
            credential = result.scalar_one_or_none()

            if not credential:
                raise ValueError(f"Credential not found: {config.credential_id}")

            # For native KB (ModulexDB), credential is linked via integration_name="modulexdb"
            # with auth_type="internal" and the knowledge_base_id is stored in metadata
            kb_id = None
            if credential.metadata and isinstance(credential.metadata, dict):
                kb_id = credential.metadata.get("knowledge_base_id")

            # If not in metadata, find KB linked to this credential
            if not kb_id:
                kb_result = await db.execute(
                    select(KnowledgeBase)
                    .where(KnowledgeBase.credential_id == credential.credential_id)
                    .where(KnowledgeBase.organization_id == org_uuid)
                )
                kb = kb_result.scalar_one_or_none()
                if kb:
                    kb_id = str(kb.id)

            if not kb_id:
                raise ValueError(f"No knowledge base linked to credential: {config.credential_id}")

            # Use SearchService to query
            search_service = SearchService(db)

            # Build filters if document_ids specified
            filters = None
            if config.document_ids:
                filters = {"document_ids": config.document_ids}

            # SearchService expects UUID for knowledge_base_id
            kb_uuid = PyUUID(kb_id) if isinstance(kb_id, str) else kb_id
            kb_exists = (
                await db.execute(
                    select(KnowledgeBase.id).where(
                        KnowledgeBase.id == kb_uuid,
                        KnowledgeBase.organization_id == org_uuid,
                    )
                )
            ).scalar_one_or_none()
            if kb_exists is None:
                raise ValueError("Knowledge base is unavailable")

            search_results = await search_service.search(
                knowledge_base_id=kb_uuid,
                organization_id=str(org_uuid),
                query=query,
                top_k=config.top_k,
                min_score=config.min_score,
                filters=filters
            )
            # Format results based on output_format
            # SearchService returns "matches" key, not "results"
            return self._format_knowledge_results(
                chunks=search_results.get("matches", []),
                output_format=config.output_format,
                include_metadata=config.include_metadata,
                include_source=config.include_source,
                max_tokens=config.max_tokens
            )

    def _format_knowledge_results(
        self,
        chunks: List[Dict[str, Any]],
        output_format: KnowledgeOutputFormat,
        include_metadata: bool,
        include_source: bool,
        max_tokens: int
    ) -> Dict[str, Any]:
        """Format knowledge retrieval results based on output configuration."""
        result = {
            "total_results": len(chunks),
            "chunks": None,
            "context": None
        }

        # Build chunks list if needed
        if output_format in [KnowledgeOutputFormat.CHUNKS, KnowledgeOutputFormat.BOTH]:
            result["chunks"] = chunks

        # Build context string if needed
        if output_format in [KnowledgeOutputFormat.CONTEXT, KnowledgeOutputFormat.BOTH]:
            context_parts = []
            estimated_tokens = 0

            for i, chunk in enumerate(chunks):
                content = chunk.get("content", "")
                score = chunk.get("score", 0)

                # Estimate tokens (rough: 4 chars ≈ 1 token)
                chunk_tokens = len(content) // 4

                if estimated_tokens + chunk_tokens > max_tokens:
                    break

                # Build chunk text
                chunk_text = f"[{i + 1}] "
                if include_source:
                    # SearchService returns document_filename at top level
                    metadata = chunk.get("metadata", {})
                    source = (
                        chunk.get("document_filename") or
                        metadata.get("filename") or
                        metadata.get("source") or
                        "Unknown"
                    )
                    chunk_text += f"(Source: {source}, Score: {score:.2f}) "
                chunk_text += content

                context_parts.append(chunk_text)
                estimated_tokens += chunk_tokens

            result["context"] = "\n\n".join(context_parts)

        return result

    def _create_wait_node(self, node_def: NodeDefinition) -> Callable:
        """Pause, holding the run.

        Bounded at 300s by the config, well under `DEFAULT_WORKFLOW_TIMEOUT` (3600s), so a wait
        cannot consume a run's entire budget and leave it dying at the timeout with no output and
        full cost.
        """
        config = node_def.wait_config
        if not config:
            raise ValueError(f"Wait node {node_def.id} missing wait_config")
        node_id, seconds = node_def.id, config.seconds

        async def wait_node(state: Dict[str, Any]) -> Dict[str, Any]:
            logger.info(f"Wait node {node_id}: pausing {seconds}s"
                        + (f" ({config.reason})" if config.reason else ""))
            await asyncio.sleep(seconds)
            return {node_id: {"waited_seconds": seconds, "reason": config.reason}}

        return wait_node

    async def _create_memory_node(self, node_def: NodeDefinition) -> Callable:
        """Read or write state that outlives the run.

        The organization id comes from the factory — that is, from the RUN — and never from the
        node's configuration. A key is author-controlled text, so letting it influence scope would
        turn a workflow into a cross-tenant read primitive; with no row-level security and a
        superuser connection there is nothing behind this to catch it.
        """
        from app.services.workflow_memory_service import (
            MemoryQuotaExceeded,
            memory_claim,
            memory_delete,
            memory_get,
            memory_set,
        )

        config = node_def.memory_config
        if not config:
            raise ValueError(f"Memory node {node_def.id} missing memory_config")

        node_id = node_def.id
        organization_id = uuid.UUID(str(self.organization_id))
        workflow_scoped = config.scope == MemoryScope.WORKFLOW
        db_session_maker = self.db_session_maker

        async def memory_node(state: Dict[str, Any]) -> Dict[str, Any]:
            key = str(resolve_template_string(state, config.key))
            value = (
                resolve_reference(state, config.value)
                if _is_reference(config.value) else config.value
            )
            # Scope comes from the RUN, never from the node's config — a key is author-controlled
            # text, and letting it choose a tenant would make a workflow a cross-tenant read.
            # `__workflow_id__` is seeded by the executor; without it a workflow-scoped node
            # degrades to organization scope rather than silently reading another workflow's keys.
            raw_workflow_id = state.get("__workflow_id__") if workflow_scoped else None
            scope_kwargs = dict(
                organization_id=organization_id,
                workflow_id=uuid.UUID(str(raw_workflow_id)) if raw_workflow_id else None,
                key=key,
            )

            async def _run(session):
                if config.operation == MemoryOperation.GET:
                    return await memory_get(session, **scope_kwargs)
                if config.operation == MemoryOperation.SET:
                    return await memory_set(
                        session, value=value, ttl_seconds=config.ttl_seconds, **scope_kwargs
                    )
                if config.operation == MemoryOperation.DELETE:
                    return await memory_delete(session, **scope_kwargs)
                return await memory_claim(
                    session, value=value, ttl_seconds=config.ttl_seconds, **scope_kwargs
                )

            try:
                # Its own session when one is available: the store must survive the run's
                # transaction being rolled back, or a claim would be released by a later failure
                # and the item processed a second time.
                if db_session_maker is not None:
                    async with db_session_maker() as session:
                        result = await _run(session)
                else:
                    result = await _run(self.db)
            except MemoryQuotaExceeded as exc:
                # Surfaced, never swallowed: a dedup store that quietly stops recording reports
                # every item as new, which is worse than failing.
                raise ValueError(f"Memory node {node_id}: {exc}") from exc

            logger.info(f"Memory node {node_id}: {config.operation.value} key={key}")
            return {node_id: result}

        return memory_node

    async def _create_evaluator_node(self, node_def: NodeDefinition) -> Callable:
        """Score a value against named criteria.

        Reuses the LLM node's whole machinery — model resolution, credential lookup, max-token
        scenario, usage recording — because an evaluator IS an LLM call with a known output shape,
        and duplicating any of that would mean a second place where token accounting can be wrong.
        """
        config = node_def.evaluator_config
        if not config:
            raise ValueError(f"Evaluator node {node_def.id} missing evaluator_config")

        scenario, max_tokens = self._resolve_node_max_tokens(
            config.llm, default_scenario="workflow_llm_node"
        )
        llm, credential_data = await initialize_llm(
            config.llm, self.db, self.organization_id, self.user_id, max_tokens=max_tokens
        )
        node_id = node_def.id
        scale_max = config.scale_max
        criteria = config.criteria
        credential_id = credential_data.get("credential_id")
        auth_type = credential_data.get("auth_type")

        # A closed schema, which is the point of the type: `if_else` compares
        # {{nodeId.scores.<name>}} against a number, and it can only do that if the shape is known
        # before the run rather than inferred from whatever the model chose to return.
        schema = {
            "title": "Evaluation",
            "type": "object",
            "properties": {
                "scores": {
                    "type": "object",
                    "properties": {
                        c.name: {
                            "type": "number", "minimum": 0, "maximum": scale_max,
                            "description": c.description,
                        }
                        for c in criteria
                    },
                    "required": [c.name for c in criteria],
                },
                "reasoning": {"type": "string", "description": "Why these scores"},
            },
            "required": ["scores"],
        }

        async def evaluator_node(state: Dict[str, Any]) -> Dict[str, Any]:
            subject = resolve_reference(state, config.source) if _is_reference(config.source) else config.source
            reference = (
                resolve_reference(state, config.reference_material)
                if config.reference_material else None
            )

            lines = [
                f"Score the VALUE against each criterion from 0 to {scale_max}.",
                "",
                "Criteria:",
            ]
            lines += [f"- {c.name}: {c.description}" for c in criteria]
            if reference is not None:
                lines += ["", "Judge it against this reference material:", str(reference)]
            lines += ["", "VALUE:", str(subject)]

            # `include_raw` so the untouched AIMessage — and therefore its usage metadata — is
            # still available. A structured-output wrapper otherwise returns only the parsed
            # object, and the tokens this node spends would go unrecorded and unbilled.
            structured = llm.with_structured_output(schema, include_raw=True)
            wrapped = await structured.ainvoke([HumanMessage(content="\n".join(lines))])

            evaluation = wrapped.get("parsed") if isinstance(wrapped, dict) else wrapped
            raw_response = wrapped.get("raw") if isinstance(wrapped, dict) else None
            if evaluation is None:
                raise ValueError(
                    f"Evaluator {node_id}: the model returned no parseable scores. "
                    f"Check that {config.llm.model_id!r} supports structured output."
                )
            if not isinstance(evaluation, dict):
                evaluation = dict(evaluation)

            if raw_response is not None:
                try:
                    await record_llm_usage(
                        db=self.db,
                        organization_id=self.organization_id,
                        user_id=self.user_id,
                        llm_config=config.llm,
                        credential_id=credential_id,
                        auth_type=auth_type,
                        response=raw_response,
                        success=True,
                        mcp_request_identity=self.mcp_request_identity,
                    )
                except Exception as exc:
                    logger.error(f"Failed to record evaluator usage: {exc}", exc_info=True)
                    if self.mcp_request_identity is not None:
                        raise

            scores = evaluation.get("scores") or {}
            total_weight = sum(c.weight for c in criteria) or 1.0
            overall = sum(
                float(scores.get(c.name) or 0) * c.weight for c in criteria
            ) / total_weight

            output = {
                "scores": scores,
                "overall": round(overall, 3),
                "scale_max": scale_max,
                "reasoning": evaluation.get("reasoning"),
            }
            logger.info(f"Evaluator {node_id}: overall={output['overall']}/{scale_max}")
            return {node_id: output}

        return evaluator_node

    def _create_response_node(self, node_def: NodeDefinition) -> Callable:
        """Build the workflow's declared output.

        Pure state assembly — no I/O, no credentials, nothing to retry. It is a node rather than a
        deployment setting because WHERE the run stops deciding what to return is a property of the
        graph: a branch that ends in a 404 response and a branch that ends in a 200 are different
        paths, and a single document-level output field cannot say that.

        Values resolve through the same `{{nodeId.path}}` machinery every other node uses, so a
        literal passes through untouched and an unresolvable reference lands as None rather than
        failing the run — a response that reports a missing field is more useful to a caller than
        one that 500s at the last step.
        """
        config = node_def.response_config or ResponseNodeConfig()
        node_id = node_def.id

        async def response_node(state: Dict[str, Any]) -> Dict[str, Any]:
            body = {
                key: (resolve_reference(state, value) if _is_reference(value) else value)
                for key, value in (config.body or {}).items()
            }
            headers = {
                key: (resolve_reference(state, value) if _is_reference(value) else value)
                for key, value in (config.headers or {}).items()
            }
            payload: Dict[str, Any] = {
                "status_code": config.status_code,
                "headers": headers,
                "body": body,
            }
            if config.passthrough_state:
                # Opt-in, because the whole state is exactly what a caller gets today; including it
                # by default would make declaring a body pointless.
                payload["state"] = {k: v for k, v in state.items() if not k.startswith("__")}

            logger.info(f"Response node {node_id}: status={config.status_code}, "
                        f"fields={sorted(body)}")
            return {node_id: payload, WORKFLOW_RESPONSE_KEY: payload}

        return response_node

    async def _create_files_node(self, node_def: NodeDefinition) -> Callable:
        """Create a Files node: read from / write to the organization's workspace files.

        Modelled on the knowledge node — a native node backed by a first-party service, org-pinned,
        with its own isolated DB session per execution — but with the OPPOSITE error philosophy.
        The knowledge node self-catches and returns an ``error`` field so a failed retrieval
        degrades into an empty context; a Files node RAISES, so the run halts. Retrieval that finds
        nothing is a legitimate outcome the workflow can carry on from. A file that was supposed to
        exist and does not, or a mutation that half-happened, is not: continuing past it would let
        every downstream node operate on a state the author never intended.

        The exceptions carry a stable ``.code``, which the retry/event wrapper publishes on the
        terminal ``node_error`` event, so the frontend can distinguish "quota full" (fix by
        upgrading) from "no such file" (fix the node) without reading English.
        """
        config = node_def.files_config
        if not config:
            raise ValueError(f"Files node {node_def.id} missing files_config")

        # Store references for closure — never touch `self` inside the node body.
        db_session_maker = self.db_session_maker
        organization_id = self.organization_id
        user_id = self.user_id

        if db_session_maker is None:
            # Deliberately fatal rather than falling back to the run's shared session, the way the
            # tool node does. FileService owns its transaction and calls commit()/rollback()
            # directly, so sharing the run session would mean a single quota denial inside this
            # node rolls back unrelated work pending elsewhere on that session. Every real caller
            # passes a session maker; this guard fails at graph-build time if one ever stops.
            raise ValueError(
                f"Files node {node_def.id} requires an isolated DB session maker"
            )

        # A SCHEDULED run with no creator passes the ORGANIZATION id in the user_id slot (see
        # scheduler_tasks), but organization_files.user_id is a foreign key to users — writing it
        # would fail the insert outright. Attribute to nobody instead; tenancy comes from
        # organization_id regardless, so nothing about access control depends on this.
        author_id = (
            user_id
            if self.mcp_request_identity is None
            and user_id
            and str(user_id) != str(organization_id)
            else None
        )

        async def files_node(state: Dict[str, Any]) -> Dict[str, Any]:
            """Files node function with an isolated DB session."""
            from app.services.storage.file_service import FileService, FileValidationError

            output_key = node_def.id

            def _resolve(raw: Optional[str]) -> Optional[str]:
                """Resolve {{nodeId.path}} references in an IDENTIFIER, normalising blanks to None.

                Only for names and ids, never for content — see ``_resolve_text``.
                """
                if raw is None:
                    return None
                resolved = resolve_template_string(state, raw)
                return resolved if resolved and resolved.strip() else None

            def _resolve_text(raw: Optional[str]) -> str:
                """Resolve {{nodeId.path}} references in CONTENT, preserving whitespace exactly.

                Deliberately not ``_resolve``: whitespace is meaningful payload here. Appending a
                bare "\\n" is one of the most ordinary things a Files node does, and treating a
                blank string as "unset" would silently turn it into a no-op that still rewrites the
                whole file.
                """
                if raw is None:
                    return ""
                return resolve_template_string(state, raw) or ""

            def _resolve_uuid(raw: Optional[str], label: str) -> uuid.UUID:
                resolved = _resolve(raw)
                if resolved is None:
                    raise FileValidationError(f"Files node {node_def.id}: {label} is empty")
                try:
                    return uuid.UUID(resolved.strip())
                except ValueError:
                    # resolve_template_string leaves an unresolvable reference verbatim, so this is
                    # the usual symptom of pointing at a node that has not produced a file (yet).
                    raise FileValidationError(
                        f"Files node {node_def.id}: {label} '{resolved}' is not a valid file id"
                    ) from None

            operation = config.operation

            async with db_session_maker() as db:
                service = FileService(db)

                if operation == FilesOperation.READ:
                    file_id = _resolve_uuid(config.file_id, "file_id")
                    row = await service.get_file(
                        organization_id=organization_id, file_id=file_id
                    )
                    # Single file, wrapped in an array: the documented downstream access is
                    # {{nodeId.files[0].url}}, and keeping the shape stable leaves room for a
                    # future multi-file read without breaking every workflow that references it.
                    output = {"files": [_file_summary(row)]}

                elif operation == FilesOperation.LIST:
                    # Discovery: the only operation that does not need to know a file up front, so
                    # it is what lets a workflow act on files it was not wired to at design time.
                    folder_raw = _resolve(config.folder_id)
                    folder_id = (
                        _resolve_uuid(config.folder_id, "folder_id") if folder_raw else None
                    )
                    listed = await service.list_files(
                        organization_id,
                        scope="active",
                        folder_id=folder_id,
                        limit=_clamp_list_limit(_resolve(config.limit)),
                        # No folder means the workspace ROOT, not every folder. list_files treats
                        # folder_id=None as "everywhere", which would make the default output
                        # depend on the whole org's file count — the opposite of predictable.
                        root_only=folder_id is None,
                    )
                    # Same item shape as `read`, so {{nodeId.files[0].url}} means the same thing
                    # whichever operation produced it. `total` is the UNCLIPPED count, so a
                    # workflow can tell it was truncated instead of silently acting on a prefix.
                    output = {
                        "files": [_file_summary(r) for r in listed["items"]],
                        "total": listed["total"],
                    }

                elif operation == FilesOperation.GET_CONTENT:
                    file_id = _resolve_uuid(config.file_id, "file_id")
                    text = await service.read_text_content(
                        organization_id=organization_id, file_id=file_id
                    )
                    output = {"contents": [text]}

                elif operation == FilesOperation.WRITE:
                    name = _resolve(config.file_name)
                    if name is None:
                        raise FileValidationError(
                            f"Files node {node_def.id}: file_name is empty"
                        )
                    folder_raw = _resolve(config.folder_id)
                    folder_id = (
                        _resolve_uuid(config.folder_id, "folder_id") if folder_raw else None
                    )
                    row = await service.create_text_file(
                        organization_id=organization_id,
                        user_id=author_id,
                        name=name,
                        content=_resolve_text(config.content),
                        folder_id=folder_id,
                    )
                    output = _write_summary(row)

                elif operation == FilesOperation.APPEND:
                    file_id = _resolve_uuid(config.file_id, "file_id")
                    row = await service.append_text_content(
                        organization_id=organization_id,
                        file_id=file_id,
                        content=_resolve_text(config.content),
                    )
                    output = _write_summary(row)

                else:  # pragma: no cover - the enum is closed
                    raise ValueError(
                        f"Files node {node_def.id}: unsupported operation '{operation}'"
                    )

            logger.info(
                f"Files node {node_def.id}: operation={operation.value} completed"
            )
            return {output_key: output}

        return files_node

    def _validate_json_schema(
        self,
        data: Any,
        schema: Optional[Dict[str, Any]],
        strict_mode: bool = False
    ) -> Dict[str, Any]:
        """Validate data against JSON Schema"""
        import jsonschema
        from jsonschema import Draft7Validator, ValidationError

        if schema is None:
            return {"valid": True, "message": "No schema provided, skipping validation"}

        try:
            # Add additionalProperties: false for strict mode
            if strict_mode and isinstance(schema, dict):
                schema = {**schema, "additionalProperties": False}

            validator = Draft7Validator(schema)
            errors = list(validator.iter_errors(data))

            if errors:
                return {
                    "valid": False,
                    "errors": [
                        {
                            "message": e.message,
                            "path": list(e.absolute_path),
                            "schema_path": list(e.absolute_schema_path)
                        }
                        for e in errors[:5]  # Limit to first 5 errors
                    ]
                }
            return {"valid": True}

        except Exception as e:
            return {
                "valid": False,
                "error": f"Schema validation error: {str(e)}"
            }

    def _validate_regex(
        self,
        text: str,
        pattern: Optional[str],
        flags: Optional[str],
        match_mode: str,
        negate: bool,
        error_message: Optional[str]
    ) -> Dict[str, Any]:
        """
        Validate text against regex pattern.

        Args:
            text: Text to validate
            pattern: Regex pattern
            flags: Regex flags (i, m, s)
            match_mode: full_match, contains, or search
            negate: If True, validation passes when pattern is NOT found
                   (useful for content safety: pattern="harmful words", negate=True)
            error_message: Custom error message
        """
        if not pattern:
            return {"valid": True, "message": "No pattern provided, skipping validation"}

        try:
            # Parse flags
            regex_flags = 0
            if flags:
                if 'i' in flags:
                    regex_flags |= re.IGNORECASE
                if 'm' in flags:
                    regex_flags |= re.MULTILINE
                if 's' in flags:
                    regex_flags |= re.DOTALL

            compiled_pattern = re.compile(pattern, regex_flags)

            # Match based on mode
            if match_mode == "full_match":
                match = compiled_pattern.fullmatch(text)
            elif match_mode == "search":
                match = compiled_pattern.search(text)
            else:  # contains (default)
                match = compiled_pattern.search(text)

            # Handle negate mode (for "must NOT contain" patterns)
            if negate:
                # In negate mode: pattern found = FAIL, pattern not found = PASS
                if match:
                    return {
                        "valid": False,
                        "error": error_message or f"Text contains forbidden pattern: {pattern}",
                        "match": match.group(),
                        "start": match.start(),
                        "end": match.end()
                    }
                else:
                    return {
                        "valid": True,
                        "message": "Pattern not found (negate mode - this is expected)"
                    }
            else:
                # Normal mode: pattern found = PASS, pattern not found = FAIL
                if match:
                    return {
                        "valid": True,
                        "match": match.group(),
                        "start": match.start(),
                        "end": match.end()
                    }
                else:
                    return {
                        "valid": False,
                        "error": error_message or f"Text does not match pattern: {pattern}"
                    }

        except re.error as e:
            return {
                "valid": False,
                "error": f"Invalid regex pattern: {str(e)}"
            }

    def _detect_pii(
        self,
        data: Any,
        pii_types: List[PIIType],
        custom_patterns: Optional[Dict[str, str]],
        language: str
    ) -> Dict[str, Any]:
        """
        Detect PII in text or nested objects.

        Args:
            data: String, dict, or list to scan for PII
            pii_types: List of PII types to detect
            custom_patterns: Custom regex patterns
            language: Language for locale-specific patterns

        Returns:
            Detection result with findings
        """
        # PII patterns by type
        PII_PATTERNS = {
            PIIType.EMAIL: r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b',
            PIIType.PHONE: r'(?:\+?1[-.\s]?)?\(?[0-9]{3}\)?[-.\s]?[0-9]{3}[-.\s]?[0-9]{4}',
            PIIType.CREDIT_CARD: r'\b(?:4[0-9]{12}(?:[0-9]{3})?|5[1-5][0-9]{14}|3[47][0-9]{13}|6(?:011|5[0-9]{2})[0-9]{12})\b',
            PIIType.SSN: r'\b\d{3}[-\s]?\d{2}[-\s]?\d{4}\b',
            PIIType.IP_ADDRESS: r'\b(?:(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\.){3}(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\b',
            PIIType.MAC_ADDRESS: r'\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b',
            PIIType.IBAN: r'\b[A-Z]{2}[0-9]{2}[A-Z0-9]{4}[0-9]{7}([A-Z0-9]?){0,16}\b',
            PIIType.URL: r'https?://(?:[-\w.]|(?:%[\da-fA-F]{2}))+[^\s]*',
            PIIType.DATE_OF_BIRTH: r'\b(?:0[1-9]|1[0-2])[\/\-](?:0[1-9]|[12][0-9]|3[01])[\/\-](?:19|20)\d{2}\b',
            PIIType.PASSPORT: r'\b[A-Z]{1,2}[0-9]{6,9}\b',
            PIIType.DRIVERS_LICENSE: r'\b[A-Z]{1,2}[0-9]{5,8}\b',
            PIIType.TAX_ID: r'\b[0-9]{10,11}\b',  # Generic, works for TCKN
        }

        # Language-specific patterns
        if language == "tr":
            PII_PATTERNS[PIIType.PHONE] = r'(?:\+?90[-.\s]?)?\(?[0-9]{3}\)?[-.\s]?[0-9]{3}[-.\s]?[0-9]{2}[-.\s]?[0-9]{2}'
            PII_PATTERNS[PIIType.TAX_ID] = r'\b[1-9][0-9]{10}\b'  # Turkish TCKN

        findings = []

        def scan_text(text: str, path: str = ""):
            """Scan text for PII patterns"""
            for pii_type in pii_types:
                if pii_type == PIIType.CUSTOM:
                    continue  # Handle custom patterns separately

                pattern = PII_PATTERNS.get(pii_type)
                if pattern:
                    matches = re.finditer(pattern, text)
                    for match in matches:
                        findings.append({
                            "type": pii_type.value,
                            "value": match.group(),
                            "start": match.start(),
                            "end": match.end(),
                            "path": path if path else None
                        })

            # Handle custom patterns
            if custom_patterns and PIIType.CUSTOM in pii_types:
                for pattern_name, pattern in custom_patterns.items():
                    try:
                        matches = re.finditer(pattern, text)
                        for match in matches:
                            findings.append({
                                "type": f"custom:{pattern_name}",
                                "value": match.group(),
                                "start": match.start(),
                                "end": match.end(),
                                "path": path if path else None
                            })
                    except re.error:
                        logger.warning(f"Invalid custom PII pattern '{pattern_name}': {pattern}")

        def scan_data(obj: Any, path: str = ""):
            """Recursively scan data for PII"""
            if isinstance(obj, str):
                scan_text(obj, path)
            elif isinstance(obj, dict):
                for key, value in obj.items():
                    new_path = f"{path}.{key}" if path else key
                    scan_data(value, new_path)
            elif isinstance(obj, list):
                for i, item in enumerate(obj):
                    new_path = f"{path}[{i}]"
                    scan_data(item, new_path)
            # Other types (int, float, bool, None) are ignored

        # Start scanning
        scan_data(data)

        # Clean up findings - remove None paths for top-level strings
        for finding in findings:
            if finding.get("path") is None:
                del finding["path"]

        return {
            "valid": len(findings) == 0,
            "findings": findings,
            "count": len(findings)
        }

    def _mask_pii(
        self,
        data: Any,
        findings: List[Dict],
        mask_char: str = "*",
        preserve_length: bool = True
    ) -> Any:
        """Mask PII in data"""
        if isinstance(data, str):
            # Sort findings by start position in reverse to avoid index shifting
            sorted_findings = sorted(findings, key=lambda x: x["start"], reverse=True)

            result = data
            for finding in sorted_findings:
                start = finding["start"]
                end = finding["end"]
                original = finding["value"]

                if preserve_length:
                    masked = mask_char * len(original)
                else:
                    # Show first and last char, mask middle
                    if len(original) > 4:
                        masked = original[0] + mask_char * (len(original) - 2) + original[-1]
                    else:
                        masked = mask_char * len(original)

                result = result[:start] + masked + result[end:]

            return result

        elif isinstance(data, dict):
            # Recursively mask in dict values
            result = {}
            for key, value in data.items():
                if isinstance(value, str):
                    # Check if any findings match this value
                    relevant_findings = [
                        f for f in findings
                        if f["value"] in value
                    ]
                    if relevant_findings:
                        result[key] = self._mask_pii(value, relevant_findings, mask_char, preserve_length)
                    else:
                        result[key] = value
                elif isinstance(value, (dict, list)):
                    result[key] = self._mask_pii(value, findings, mask_char, preserve_length)
                else:
                    result[key] = value
            return result

        elif isinstance(data, list):
            return [self._mask_pii(item, findings, mask_char, preserve_length) for item in data]

        return data


# ==================== Workflow Builder ====================

class WorkflowBuilder:
    """Builds LangGraph workflows from definitions"""

    def __init__(
        self,
        db: AsyncSession,
        organization_id: str,
        user_id: str,
        run_id: Optional[str] = None,
        redis_service: Optional[Any] = None,
        enable_token_streaming: bool = False,
        batch_interval_ms: int = 500,
        db_session_maker: Optional[Callable] = None,
        scenario_override: Optional[str] = None,
        mcp_request_identity: Any = None,
    ):
        self.db = db
        self.organization_id = organization_id
        self.user_id = user_id
        self.run_id = run_id  # For token streaming events
        self.redis_service = redis_service  # For publishing streaming events
        self.enable_token_streaming = enable_token_streaming  # Only for simple LLM mode
        self.batch_interval_ms = batch_interval_ms  # Batch interval for streaming (500ms default)
        self.db_session_maker = db_session_maker  # For parallel node DB session isolation
        self.scenario_override = scenario_override  # "simple_chat" / "chat_with_knowledge" / None
        self.mcp_request_identity = mcp_request_identity
        # Set by a caller that can attribute a CHILD run's usage — a sub-workflow bills the
        # parent's organization, and the run-id chain has to reach the usage row or the cost is
        # unattributable. None until a run path threads it through; the sub-workflow node refuses
        # rather than running a child whose spend lands nowhere.
        self.execution_context = None
        self.node_factory = None  # Will be created during workflow build

    async def build_workflow(
        self,
        workflow_def: WorkflowDefinition
    ) -> StateGraph:
        """
        Build a LangGraph workflow from definition.

        Args:
            workflow_def: Workflow definition

        Returns:
            Compiled StateGraph
        """
        logger.info(f"Building workflow: {workflow_def.metadata.name}")

        # 1. Identify disabled nodes and compute effective edges
        disabled_node_ids = {
            node.id for node in workflow_def.nodes
            if not node.enabled
        }
        # A note is not a step, so it never becomes a graph node. Excluded HERE rather than by a
        # `continue` in step 9 because everything downstream — the predecessor map, terminal-node
        # detection, container membership — reads `enabled_nodes`, and a note reaching any of them
        # would put an annotation into the run's topology.
        enabled_nodes = [
            node for node in workflow_def.nodes
            if node.enabled and node.type.value not in NON_EXECUTING_NODE_TYPES
        ]

        if disabled_node_ids:
            logger.info(f"Disabled nodes (will be skipped): {disabled_node_ids}")

        # 2. Build node successor map for disabled node bypass
        # Maps node_id -> list of (target, edge_def) for finding next enabled targets
        node_successors: Dict[str, List[tuple]] = {}
        for edge_def in workflow_def.edges:
            source = edge_def.source
            if source not in node_successors:
                node_successors[source] = []

            # For conditional edges, collect all possible targets
            if edge_def.condition:
                targets = self._get_conditional_targets(edge_def)
                for target in targets:
                    node_successors[source].append((target, edge_def))
            else:
                node_successors[source].append((edge_def.target, edge_def))

        # 3. Recompute edges to bypass disabled nodes
        effective_edges = self._recompute_edges_for_disabled_nodes(
            workflow_def.edges,
            disabled_node_ids,
            node_successors
        )

        logger.info(f"Original edges: {len(workflow_def.edges)}, Effective edges: {len(effective_edges)}")

        # 4. Extract node IDs for state class generation (all nodes for state compatibility)
        node_ids = [node.id for node in workflow_def.nodes]

        # 4.5. Extract loop configurations from edges AND loop nodes
        loop_configs = extract_loop_configs_from_edges(effective_edges)

        # Also extract loops declared by loop nodes
        loop_node_configs = extract_loop_configs_from_nodes(enabled_nodes)
        loop_node_ids = set()
        for node_id, loop_config in loop_node_configs:
            loop_configs.append(loop_config)
            loop_node_ids.add(node_id)

        if loop_node_configs:
            logger.info(f"Found {len(loop_node_configs)} loop nodes: {list(loop_node_ids)}")

        # 4.6. Resolve container bodies once. Everything below that needs to know where a loop
        # body starts or ends reads this instead of the retired body_target/body_end pair.
        containers = resolve_containers(enabled_nodes, effective_edges)
        if containers:
            logger.info(
                "Resolved %d container(s): %s",
                len(containers),
                {c.id: {"entry": c.entry, "exits": c.exits, "explicit": c.explicit}
                 for c in containers.values()},
            )

        # Prepare loop state fields
        loop_state_fields = {}
        for loop_config in loop_configs:
            loop_state_fields.update(get_loop_state_fields(loop_config))

        if loop_configs:
            logger.info(f"Total {len(loop_configs)} loop configurations, adding loop state fields: {list(loop_state_fields.keys())}")

        # 5. Create state class with annotations (including node output fields and loop fields)
        state_class = create_state_class_from_schema(
            workflow_def.state_schema,
            node_ids=node_ids,
            extra_fields=loop_state_fields
        )

        # 6. Create graph with the state class
        graph = StateGraph(state_class)

        # 7. Create node factory
        # Pass db_session_maker for parallel node DB session isolation
        self.node_factory = NodeFunctionFactory(
            self.db,
            self.organization_id,
            self.user_id,
            self.run_id,
            self.redis_service,
            self.enable_token_streaming,
            self.batch_interval_ms,
            self.db_session_maker,
            scenario_override=self.scenario_override,
            mcp_request_identity=self.mcp_request_identity,
        )
        # Both classes carry this attribute and nothing ever connected them, so a caller that set
        # it on the builder — the only object it can reach — still produced a factory holding None,
        # and the sub-workflow node refused anyway. Assigned after construction rather than as a
        # constructor argument to keep the positional signature above untouched.
        self.node_factory.execution_context = self.execution_context

        # 8. Build predecessor map for fan-in support (only for enabled nodes)
        # This tracks which nodes feed into which other nodes
        predecessor_map: Dict[str, list] = {}
        for edge_def in effective_edges:
            source = edge_def.source
            target = edge_def.target
            # Skip special nodes
            if target in ("__start__", "__end__"):
                continue
            if target not in predecessor_map:
                predecessor_map[target] = []
            if source not in ("__start__", "__end__"):
                predecessor_map[target].append(source)

        logger.info(f"Predecessor map (enabled nodes only): {predecessor_map}")

        # 8.5. Add loop controller nodes for edge-based loops
        # Loop controller handles state initialization and iteration updates
        loop_controller_nodes = {}
        for loop_config in loop_configs:
            # Skip if this loop is declared by a loop node (handled in step 9, where the node
            # itself becomes the controller instead of a synthetic one being minted)
            is_from_loop_node = any(
                node_id for node_id, lc in loop_node_configs
                if lc.loop_id == loop_config.loop_id
            )
            if is_from_loop_node:
                continue

            controller_node_id = f"__loop_controller_{loop_config.loop_id}"
            controller_func = self._create_loop_controller_node(loop_config)
            graph.add_node(controller_node_id, controller_func)
            loop_controller_nodes[loop_config.loop_id] = controller_node_id
            logger.info(f"Added loop controller node: {controller_node_id}")

        # 8.7. Identify branch-routing nodes (if_else and llm_router) and collect their targets.
        # Both publish `{node_id: {"matched_target": ...}}`, so they share one wiring path — which
        # is what finally gives llm_router real routing; before the node-type split only the
        # expression form was ever wired up, so an LLM decision routed nowhere.
        # This runs before step 9 because the fan-in guard below needs to know which nodes are
        # mutually exclusive branch targets.
        branch_routing_node_ids = set()
        branch_routing_targets = {}
        for node_def in enabled_nodes:
            declared_targets = []

            if node_def.type == NodeType.IF_ELSE and node_def.if_else_config:
                config = node_def.if_else_config
                declared_targets = [b.target for b in config.expression_branches or []]
                # The legacy `expression` form carries its targets in `routes` instead
                declared_targets += list((config.routes or {}).values())
                default_target = config.default_target

            elif node_def.type == NodeType.LLM_ROUTER and node_def.llm_router_config:
                config = node_def.llm_router_config
                declared_targets = list(config.routes.values())
                default_target = config.default_target

            else:
                continue

            declared_targets.append(default_target)

            # Drop unwired targets. A branch or route whose target is blank is a half-configured
            # row, which the builder produces routinely (adding a branch before choosing where it
            # goes) and which the collaborative layer also writes when the node a route pointed at
            # is deleted. Passing "" through to the path map makes LangGraph reject the ENTIRE
            # workflow at compile time with "unknown target ''", so an unfinished branch would
            # take down every other path in the graph. Skipping it makes that branch inert
            # instead: it simply never routes, and the node falls through to default or END.
            targets = []
            for target in declared_targets:
                if target and target not in targets:
                    targets.append(target)

            unwired = sum(1 for t in declared_targets if not t)
            if unwired:
                logger.warning(
                    f"Branch node {node_def.id} ({node_def.type.value}) has {unwired} "
                    f"unwired target(s); those branches cannot route"
                )

            if not targets:
                # Nothing to route to. Leave the node's plain edges alone rather than
                # registering conditional edges with an empty path_map, which fails to compile.
                logger.warning(
                    f"Branch node {node_def.id} ({node_def.type.value}) declares no targets; "
                    f"falling back to its plain edges"
                )
                continue

            branch_routing_node_ids.add(node_def.id)
            branch_routing_targets[node_def.id] = (targets, default_target)
            logger.info(
                f"Found branch routing node: {node_def.id} ({node_def.type.value}) "
                f"with {len(targets)} targets"
            )

        # Targets of one branch node are mutually exclusive: exactly one of them runs. A node
        # downstream of two of them must therefore not wait for both.
        exclusive_target_groups = [
            set(targets) for targets, _ in branch_routing_targets.values()
        ]

        # 9. Add only enabled nodes with fan-in guards
        for node_def in enabled_nodes:
            # A loop node IS its own controller: substitute the controller function and skip the
            # node factory entirely. This `continue` is load-bearing in three separate ways —
            # it keeps the loop off the retry wrapper, off the node factory (which has no loop
            # builder), and crucially off the fan-in guard below, whose one-shot latch would
            # otherwise cap a multi-predecessor loop at a single iteration.
            if node_def.id in loop_node_ids:
                loop_config = node_def.loop_config
                controller_func = self._create_loop_controller_node(
                    loop_config, loop_cycle_sources(containers.get(node_def.id), loop_config)
                )
                graph.add_node(node_def.id, controller_func)
                loop_controller_nodes[loop_config.loop_id] = node_def.id
                logger.info(f"Added loop node as loop controller: {node_def.id} (loop_id={loop_config.loop_id})")
                continue

            node_func = await self.node_factory.create_node_function(node_def)

            # Check if this node has multiple predecessors (needs fan-in)
            predecessors = predecessor_map.get(node_def.id, [])
            if len(predecessors) > 1:
                # Wrap with fan-in guard
                node_func = self._wrap_with_fanin_guard(
                    node_func, node_def.id, predecessors, exclusive_target_groups
                )
                logger.info(
                    f"Added node with fan-in guard: {node_def.id} "
                    f"(waits for: {predecessors})"
                )
            else:
                logger.info(f"Added node: {node_def.id}")

            graph.add_node(node_def.id, node_func)

        # 9.5. Add conditional edges for the branch routing nodes found in step 8.7
        for node_id in branch_routing_node_ids:
            targets, default_target = branch_routing_targets[node_id]

            # Bind node_id/default_target per node — a closure over the loop variables would
            # make every branch node route using the last node's values.
            def create_routing_func(node_id: str, default_target: Optional[str]):
                def route(state: Dict[str, Any]) -> str:
                    """Route on the matched_target published by the branch node."""
                    node_output = state.get(node_id, {})
                    if isinstance(node_output, dict):
                        matched_target = node_output.get("matched_target")
                        if matched_target:
                            logger.info(f"[ROUTING] Branch {node_id} -> {matched_target}")
                            return END if matched_target == "__end__" else matched_target

                    fallback = default_target or END
                    logger.info(f"[ROUTING] Branch {node_id} -> fallback: {fallback}")
                    return END if fallback == "__end__" else fallback

                return route

            routing_func = create_routing_func(node_id, default_target)

            # Build path map (handle END)
            path_map = [END if t == "__end__" else t for t in targets]
            # The routing function can return END even when no branch names it, so END must be
            # reachable in the path map or LangGraph rejects that return value at runtime.
            if default_target is None and END not in path_map:
                path_map.append(END)

            graph.add_conditional_edges(
                node_id,
                routing_func,
                path_map
            )
            logger.info(f"Added conditional edges for branch node {node_id}: {path_map}")

        # 10. Add recomputed edges
        for edge_def in effective_edges:
            # Skip edges FROM loop nodes - we'll add loop edges instead
            if edge_def.source in loop_node_ids:
                continue
            # Skip edges FROM branch routing nodes - already added as conditional edges
            if edge_def.source in branch_routing_node_ids:
                continue
            await self._add_edge(graph, edge_def)

        # 10.5. Add loop edges for conditional loop nodes
        for node_id, loop_config in loop_node_configs:
            controller_node_id = node_id  # The conditional node IS the controller
            exit_target = END if loop_config.exit_target == "__end__" else loop_config.exit_target
            container = containers.get(node_id)
            body_entry = loop_body_entry(container, loop_config)

            if not body_entry:
                # An empty loop would compile into a controller that can only route to its own
                # exit — a node that looks like a loop and never iterates. Refusing here is what
                # turns that into a message the author can act on.
                raise ValueError(
                    f"Loop node '{node_id}' has no body. Give its body nodes "
                    f"parent_id='{node_id}'."
                )

            # Pass the actual exit_target to routing function (handles END properly)
            routing_func = self._create_loop_routing_with_increment(
                loop_config, exit_target, body_entry
            )
            path_map = [body_entry, exit_target]

            graph.add_conditional_edges(
                controller_node_id,
                routing_func,
                path_map
            )
            logger.info(f"Loop edge (conditional): {controller_node_id} -> {path_map}")

            # One cycle edge per tail. Under the old shape this was a single `body_end`, so a body
            # that branched wired only one branch back and the others left the loop for good.
            for cycle_source in loop_cycle_sources(container, loop_config):
                graph.add_edge(cycle_source, controller_node_id)
                logger.info(f"Loop cycle edge: {cycle_source} -> {controller_node_id}")

        # 11. Auto-detect terminal nodes and add END edges
        # LangGraph best practice: nodes without outgoing edges are terminal
        # This makes explicit "__end__" edges optional in workflow definitions
        nodes_with_outgoing = set()
        for edge_def in effective_edges:
            if edge_def.source not in ("__start__", "__end__"):
                nodes_with_outgoing.add(edge_def.source)

        # A loop tail cycles back to the controller, so it is not terminal even though it has no
        # EdgeDefinition of its own — that edge is derived, not authored. Missing this would hang
        # an unconditional END edge off every tail, ending the run in parallel with iterating.
        for node_id, loop_config in loop_node_configs:
            for cycle_source in loop_cycle_sources(containers.get(node_id), loop_config):
                nodes_with_outgoing.add(cycle_source)

        # Edge-declared loops (the pre-node-type form) have no container, so their tails still
        # come from the config pair.
        for loop_config in extract_loop_configs_from_edges(effective_edges):
            tail = loop_config.body_end or loop_config.body_target
            if tail:
                nodes_with_outgoing.add(tail)

        # Loop nodes also have outgoing edges (their routing edges, added in 10.5)
        for node_id in loop_node_ids:
            nodes_with_outgoing.add(node_id)

        # So do branch routing nodes, via the conditional edges added in 9.5. Without this a
        # branch node whose targets live only in its config — and which therefore has no
        # EdgeDefinition of its own — was treated as terminal and got an unconditional
        # add_edge(node, END) installed alongside its branch edges, so it terminated the run
        # in parallel with taking a branch.
        for node_id in branch_routing_node_ids:
            nodes_with_outgoing.add(node_id)

        terminal_nodes = []
        for node_def in enabled_nodes:
            if node_def.id not in nodes_with_outgoing:
                graph.add_edge(node_def.id, END)
                terminal_nodes.append(node_def.id)

        if terminal_nodes:
            logger.info(f"Auto-added END edges for terminal nodes: {terminal_nodes}")

        # 12. Compile graph
        checkpointer = None
        if workflow_def.config.enable_checkpointing:
            if workflow_def.config.checkpointer_type == "memory":
                checkpointer = MemorySaver()
                logger.info("Using MemorySaver for checkpointing")
            elif workflow_def.config.checkpointer_type == "postgres":
                # Use PostgreSQL checkpointer
                from .checkpointer_service import get_checkpointer
                checkpointer = await get_checkpointer(self.db.bind)
                logger.info("Using PostgreSQL checkpointer (langgraph schema)")

        compiled_graph = graph.compile(checkpointer=checkpointer)

        logger.info(f"Workflow compiled successfully: {workflow_def.metadata.name}")
        return compiled_graph

    def _get_conditional_targets(self, edge_def: EdgeDefinition) -> List[str]:
        """
        Extract all possible target nodes from a conditional edge.

        Args:
            edge_def: Edge definition with condition

        Returns:
            List of all possible target node IDs
        """
        targets = []

        if edge_def.condition:
            # From loop config
            if edge_def.condition.type == "loop" and edge_def.condition.loop_config:
                loop_config = edge_def.condition.loop_config
                targets.append(loop_config.body_target)
                targets.append(loop_config.exit_target)
                return targets

            # From branches
            if edge_def.condition.branches:
                for branch in edge_def.condition.branches:
                    targets.append(branch.target)
                # Add default if specified
                if edge_def.condition.default:
                    targets.append(edge_def.condition.default)

            # From route_map
            if edge_def.route_map:
                targets.extend(edge_def.route_map.values())

        # Fallback to edge target
        if not targets and edge_def.target:
            targets.append(edge_def.target)

        return targets

    def _find_next_enabled_targets(
        self,
        node_id: str,
        disabled_node_ids: set,
        node_successors: Dict[str, List[tuple]],
        visited: set = None
    ) -> List[str]:
        """
        Recursively find the next enabled target(s) for a disabled node.

        This handles chains of disabled nodes by following the graph until
        we find enabled nodes or terminal points (__end__).

        Args:
            node_id: The disabled node ID to find successors for
            disabled_node_ids: Set of all disabled node IDs
            node_successors: Map of node_id -> list of (target, edge_def)
            visited: Set of already visited nodes (to prevent infinite loops)

        Returns:
            List of enabled node IDs or "__end__" that should replace the disabled node
        """
        if visited is None:
            visited = set()

        # Prevent infinite loops in cyclic graphs
        if node_id in visited:
            return []
        visited.add(node_id)

        enabled_targets = []
        successors = node_successors.get(node_id, [])

        for target, _ in successors:
            if target == "__end__":
                enabled_targets.append("__end__")
            elif target in disabled_node_ids:
                # Target is also disabled, recurse to find next enabled
                next_targets = self._find_next_enabled_targets(
                    target, disabled_node_ids, node_successors, visited.copy()
                )
                enabled_targets.extend(next_targets)
            else:
                # Target is enabled
                enabled_targets.append(target)

        # If no successors found (terminal disabled node), go to __end__
        if not successors:
            enabled_targets.append("__end__")

        # Remove duplicates while preserving order
        seen = set()
        unique_targets = []
        for t in enabled_targets:
            if t not in seen:
                seen.add(t)
                unique_targets.append(t)

        return unique_targets

    def _recompute_edges_for_disabled_nodes(
        self,
        original_edges: List[EdgeDefinition],
        disabled_node_ids: set,
        node_successors: Dict[str, List[tuple]]
    ) -> List[EdgeDefinition]:
        """
        Recompute edges to bypass disabled nodes.

        For each edge:
        - If source is disabled: skip (edge will be replaced by predecessor's edge)
        - If target is disabled: redirect to target's successor(s)
        - For conditional edges: update all targets in branches/route_map

        Args:
            original_edges: Original edge definitions from workflow
            disabled_node_ids: Set of disabled node IDs
            node_successors: Map of node_id -> list of (target, edge_def)

        Returns:
            List of recomputed edge definitions
        """
        if not disabled_node_ids:
            return original_edges

        effective_edges = []

        for edge_def in original_edges:
            # Skip edges originating from disabled nodes
            if edge_def.source in disabled_node_ids:
                logger.debug(f"Skipping edge from disabled node: {edge_def.source}")
                continue

            # Handle conditional edges
            if edge_def.condition:
                new_edge = self._recompute_conditional_edge(
                    edge_def, disabled_node_ids, node_successors
                )
                if new_edge:
                    effective_edges.append(new_edge)
            else:
                # Regular edge
                target = edge_def.target

                if target and target in disabled_node_ids:
                    # Target is disabled, find next enabled target(s)
                    next_targets = self._find_next_enabled_targets(
                        target, disabled_node_ids, node_successors
                    )

                    if not next_targets:
                        next_targets = ["__end__"]

                    # Create edges to each next enabled target
                    for next_target in next_targets:
                        new_edge = EdgeDefinition(
                            source=edge_def.source,
                            target=next_target,
                            condition=None,
                            route_map=None
                        )
                        effective_edges.append(new_edge)
                        logger.info(
                            f"Bypassing disabled node '{target}': "
                            f"{edge_def.source} -> {next_target}"
                        )
                else:
                    # Target is enabled or __end__, keep original
                    effective_edges.append(edge_def)

        return effective_edges

    def _recompute_conditional_edge(
        self,
        edge_def: EdgeDefinition,
        disabled_node_ids: set,
        node_successors: Dict[str, List[tuple]]
    ) -> Optional[EdgeDefinition]:
        """
        Recompute a conditional edge to bypass disabled nodes in targets.

        Args:
            edge_def: Original conditional edge definition
            disabled_node_ids: Set of disabled node IDs
            node_successors: Map of node_id -> list of (target, edge_def)

        Returns:
            Updated edge definition, or None if edge should be removed
        """
        from copy import deepcopy

        # Deep copy to avoid mutating original
        new_edge = deepcopy(edge_def)
        has_valid_targets = False

        # Update branches
        if new_edge.condition and new_edge.condition.branches:
            new_branches = []
            for branch in new_edge.condition.branches:
                if branch.target in disabled_node_ids:
                    # Find next enabled target
                    next_targets = self._find_next_enabled_targets(
                        branch.target, disabled_node_ids, node_successors
                    )
                    if next_targets:
                        # Create branch for first target (conditional can only route to one)
                        new_branch = ConditionBranch(
                            name=branch.name,
                            condition=branch.condition,
                            target=next_targets[0]
                        )
                        new_branches.append(new_branch)
                        has_valid_targets = True
                        logger.info(
                            f"Conditional branch '{branch.name}': bypassing disabled "
                            f"'{branch.target}' -> '{next_targets[0]}'"
                        )
                else:
                    new_branches.append(branch)
                    has_valid_targets = True

            new_edge.condition.branches = new_branches

            # Update default if needed
            if new_edge.condition.default and new_edge.condition.default in disabled_node_ids:
                next_targets = self._find_next_enabled_targets(
                    new_edge.condition.default, disabled_node_ids, node_successors
                )
                new_edge.condition.default = next_targets[0] if next_targets else "__end__"
                logger.info(
                    f"Conditional default: bypassing disabled "
                    f"'{edge_def.condition.default}' -> '{new_edge.condition.default}'"
                )

        # Update route_map
        if new_edge.route_map:
            new_route_map = {}
            for key, target in new_edge.route_map.items():
                if target in disabled_node_ids:
                    next_targets = self._find_next_enabled_targets(
                        target, disabled_node_ids, node_successors
                    )
                    new_target = next_targets[0] if next_targets else "__end__"
                    new_route_map[key] = new_target
                    has_valid_targets = True
                    logger.info(
                        f"Route map '{key}': bypassing disabled "
                        f"'{target}' -> '{new_target}'"
                    )
                else:
                    new_route_map[key] = target
                    has_valid_targets = True

            new_edge.route_map = new_route_map

        # Update edge target if it's disabled
        if new_edge.target and new_edge.target in disabled_node_ids:
            next_targets = self._find_next_enabled_targets(
                new_edge.target, disabled_node_ids, node_successors
            )
            new_edge.target = next_targets[0] if next_targets else "__end__"
            has_valid_targets = True

        return new_edge if has_valid_targets or new_edge.target else None

    def _wrap_with_fanin_guard(
        self,
        node_func: Callable,
        node_id: str,
        predecessors: list,
        exclusive_target_groups: Optional[List[set]] = None,
    ) -> Callable:
        """
        Wrap a node function with a fan-in guard.

        In LangGraph, when multiple edges point to the same node, the node
        is triggered each time ANY predecessor completes. This wrapper
        ensures the node only executes once ALL predecessors have completed.

        Predecessors that are alternative targets of the same branch node are the exception:
        exactly one of them ever runs, so waiting for all of them would hang forever. Those are
        grouped and treated as "any of", while independent predecessors keep "all of" semantics.
        A diamond — branch, two paths, one merge — is the common shape that needs this, and it
        deadlocked silently before: the merge node was invoked, returned empty while waiting for
        the branch that never ran, and everything downstream of it was simply never reached.

        Args:
            node_func: The original node function
            node_id: The ID of this node
            predecessors: List of predecessor node IDs
            exclusive_target_groups: Sets of node IDs that are mutually exclusive branch targets

        Returns:
            Wrapped function with fan-in guard
        """
        # Split predecessors into "wait for all of these" and "wait for any one of these".
        remaining = list(predecessors)
        any_of_groups = []
        for group in exclusive_target_groups or []:
            shared = [p for p in remaining if p in group]
            if len(shared) > 1:
                any_of_groups.append(shared)
                remaining = [p for p in remaining if p not in group]
        all_of = remaining

        if any_of_groups:
            logger.info(
                f"Fan-in guard: {node_id} waits for all of {all_of} "
                f"plus any one of each of {any_of_groups}"
            )

        # Track execution to distinguish "not yet run" from "returned empty"
        _executed = False

        def _completed(state: Dict[str, Any], pred_id: str) -> bool:
            return pred_id in state and state.get(pred_id) is not None

        async def guarded_node(state: Dict[str, Any]) -> Dict[str, Any]:
            nonlocal _executed

            # Check if this node has already been executed
            if _executed:
                logger.debug(
                    f"Fan-in guard: {node_id} already executed, skipping"
                )
                return {}

            # Independent predecessors must all have completed
            for pred_id in all_of:
                if not _completed(state, pred_id):
                    # Predecessor not yet complete, skip this invocation
                    logger.debug(
                        f"Fan-in guard: {node_id} waiting for {pred_id}"
                    )
                    return {}

            # Exclusive branch targets: one completed sibling is enough
            for group in any_of_groups:
                if not any(_completed(state, pred_id) for pred_id in group):
                    logger.debug(
                        f"Fan-in guard: {node_id} waiting for any of {group}"
                    )
                    return {}

            # All predecessors complete, execute the node
            logger.info(
                f"Fan-in guard: {node_id} all predecessors ready, executing"
            )
            _executed = True
            return await node_func(state)

        return guarded_node

    def _create_loop_controller_node(
        self, loop_config: LoopConfig, body_tails: Optional[List[str]] = None
    ) -> Callable:
        """
        Create a loop controller node function.

        The loop controller handles:
        1. First iteration: Initialize loop state (resolve collection for FOREACH, set counters)
        2. Subsequent iterations: Update iteration counter, set current item (FOREACH)
        3. Accumulate results from body node if configured

        Args:
            loop_config: Loop configuration
            body_tails: The body's last nodes, derived from container membership. Used as the
                default source for accumulation.

        Returns:
            Async node function for LangGraph
        """
        loop_id = loop_config.loop_id
        # Which node's output `accumulate` collects when `accumulate_from` is not set.
        #
        # This used to read `body_target` — the FIRST body node — while the documented contract
        # said the last. For a one-node body the two ids are equal, which is why it went unnoticed;
        # for any longer body it collected the wrong node's output on every iteration.
        #
        # A body that branches has several tails, and only one of them ran this iteration. Picking
        # any of them by position would collect a value left over from an earlier iteration, so
        # that case is left to an explicit `accumulate_from` instead of guessing.
        tails = [t for t in (body_tails or []) if t]
        if not tails and loop_config.body_end:
            tails = [loop_config.body_end]
        if not tails and loop_config.body_target:
            tails = [loop_config.body_target]
        accumulate_source = tails[0] if len(tails) == 1 else None
        if loop_config.accumulate and not loop_config.accumulate_from and accumulate_source is None:
            logger.warning(
                f"Loop '{loop_id}': body has {len(tails)} end nodes, so there is no single result "
                f"to accumulate. Set 'accumulate_from' to choose one; nothing is being collected."
            )

        async def loop_controller(state: Dict[str, Any]) -> Dict[str, Any]:
            """Loop controller node - manages loop state.

            Called at the start of each iteration:
            - First call (iteration=0): Initialize loop state
            - Subsequent calls: Increment iteration, update current item, accumulate results
            """
            iteration = state.get(f"{loop_id}_iteration", 0)
            completed = state.get(f"{loop_id}_completed", False)
            # Use explicit initialized flag - works for all loop modes
            initialized = state.get(f"{loop_id}_initialized", False)

            # If already completed, just pass through
            if completed:
                logger.info(f"Loop '{loop_id}' controller: already completed, passing through")
                return {}

            result = {}

            # First call - initialize loop state
            if not initialized:
                logger.info(f"Loop '{loop_id}' controller: initializing loop state (iteration={iteration})")

                if loop_config.mode == LoopMode.FOREACH:
                    # Resolve collection
                    collection = resolve_reference(state, loop_config.collection)
                    if collection is None:
                        logger.warning(f"Loop '{loop_id}' collection is None, marking completed")
                        result[f"{loop_id}_completed"] = True
                        result[f"{loop_id}_collection_size"] = 0
                        return result

                    if not isinstance(collection, (list, tuple)):
                        logger.warning(f"Loop '{loop_id}' collection is not iterable: {type(collection)}")
                        collection = [collection]  # Wrap single item

                    collection_size = len(collection)
                    result[f"{loop_id}_collection_size"] = collection_size

                    if collection_size == 0:
                        logger.info(f"Loop '{loop_id}' collection is empty, marking completed")
                        result[f"{loop_id}_completed"] = True
                        return result

                    # Set first item (iteration 0)
                    result[f"{loop_id}_item"] = collection[0]
                    result[f"{loop_id}_index"] = 0
                    result[f"{loop_id}_iteration"] = 0
                    result[f"{loop_id}_initialized"] = True
                    logger.info(f"Loop '{loop_id}' FOREACH initialized: {collection_size} items, first item set")

                elif loop_config.mode == LoopMode.FOR:
                    # Get iteration count
                    if loop_config.iterations is not None:
                        max_iter = loop_config.iterations
                    elif loop_config.iterations_ref:
                        max_iter = resolve_reference(state, loop_config.iterations_ref)
                        max_iter = int(max_iter) if max_iter is not None else 0
                    else:
                        max_iter = 0

                    if max_iter <= 0:
                        logger.info(f"Loop '{loop_id}' FOR has 0 iterations, marking completed")
                        result[f"{loop_id}_completed"] = True
                        return result

                    result[f"{loop_id}_iteration"] = 0
                    result[f"{loop_id}_initialized"] = True
                    logger.info(f"Loop '{loop_id}' FOR initialized: {max_iter} iterations")

                elif loop_config.mode == LoopMode.WHILE:
                    result[f"{loop_id}_iteration"] = 0
                    result[f"{loop_id}_initialized"] = True
                    logger.info(f"Loop '{loop_id}' WHILE initialized")

                # Initialize results array if accumulating
                if loop_config.accumulate:
                    result[f"{loop_id}_results"] = []

            else:
                # Subsequent calls - increment iteration and update state
                new_iteration = iteration + 1
                result[f"{loop_id}_iteration"] = new_iteration
                logger.info(f"Loop '{loop_id}' controller: incrementing iteration {iteration} -> {new_iteration}")

                # Accumulate results from previous body execution
                if loop_config.accumulate:
                    if loop_config.accumulate_from:
                        accumulated_value = resolve_reference(state, loop_config.accumulate_from)
                    elif accumulate_source:
                        accumulated_value = state.get(accumulate_source)
                    else:
                        accumulated_value = None

                    if accumulated_value is not None:
                        result[f"{loop_id}_results"] = accumulated_value
                        logger.debug(f"Loop '{loop_id}' accumulated result from iteration {iteration}")

                # Update current item for FOREACH
                if loop_config.mode == LoopMode.FOREACH:
                    collection = resolve_reference(state, loop_config.collection)
                    if collection and isinstance(collection, (list, tuple)) and new_iteration < len(collection):
                        result[f"{loop_id}_item"] = collection[new_iteration]
                        result[f"{loop_id}_index"] = new_iteration
                        logger.info(f"Loop '{loop_id}' FOREACH: set item[{new_iteration}]")

            return result

        return loop_controller

    def _create_loop_routing_with_increment(
        self,
        loop_config: LoopConfig,
        actual_exit_target: Any = None,
        body_entry: Optional[str] = None,
    ) -> Callable:
        """
        Create a routing function that checks loop condition and routes accordingly.

        Note: LangGraph routing functions cannot modify state directly.
        The iteration increment happens in the loop controller node.

        Args:
            loop_config: Loop configuration
            actual_exit_target: The actual exit target (could be END constant). If None, uses loop_config.exit_target
            body_entry: Where an iteration starts, derived from container membership. Falls back
                to the retired `body_target` so a workflow saved by an older client still runs.

        Returns:
            Routing function for conditional edges
        """
        loop_id = loop_config.loop_id
        body_target = body_entry or loop_config.body_target
        # Use actual_exit_target if provided (handles END constant properly)
        exit_target = actual_exit_target if actual_exit_target is not None else loop_config.exit_target

        def loop_routing(state: Dict[str, Any]) -> Any:
            """Route based on loop condition - iteration is managed by controller"""
            iteration = state.get(f"{loop_id}_iteration", 0)
            completed = state.get(f"{loop_id}_completed", False)

            # If marked as completed, exit
            if completed:
                logger.info(f"Loop '{loop_id}' routing: completed flag set, exiting")
                return exit_target

            # Safety check
            if iteration >= loop_config.max_iterations:
                logger.warning(f"Loop '{loop_id}' routing: max_iterations ({loop_config.max_iterations}) reached, force exiting")
                return exit_target

            # Mode-specific condition checks
            if loop_config.mode == LoopMode.FOR:
                if loop_config.iterations is not None:
                    max_iter = loop_config.iterations
                elif loop_config.iterations_ref:
                    max_iter = resolve_reference(state, loop_config.iterations_ref)
                    max_iter = int(max_iter) if max_iter is not None else 0
                else:
                    max_iter = 0

                if iteration >= max_iter:
                    logger.info(f"Loop '{loop_id}' FOR: iteration {iteration} >= {max_iter}, exiting")
                    return exit_target
                else:
                    logger.info(f"Loop '{loop_id}' FOR: iteration {iteration}/{max_iter}, continuing to body")
                    return body_target

            elif loop_config.mode == LoopMode.FOREACH:
                collection_size = state.get(f"{loop_id}_collection_size", 0)

                if iteration >= collection_size:
                    logger.info(f"Loop '{loop_id}' FOREACH: iteration {iteration} >= {collection_size}, exiting")
                    return exit_target
                else:
                    logger.info(f"Loop '{loop_id}' FOREACH: iteration {iteration}/{collection_size}, continuing to body")
                    return body_target

            elif loop_config.mode == LoopMode.WHILE:
                try:
                    namespace = {"state": state}
                    should_continue = safe_eval(loop_config.condition, namespace)

                    if should_continue:
                        logger.info(f"Loop '{loop_id}' WHILE: condition True, continuing to body")
                        return body_target
                    else:
                        logger.info(f"Loop '{loop_id}' WHILE: condition False, exiting")
                        return exit_target
                except Exception as e:
                    logger.error(f"Loop '{loop_id}' WHILE: condition evaluation failed: {e}, exiting")
                    return exit_target

            # Fallback
            return exit_target

        return loop_routing

    async def _add_edge(
        self,
        graph: StateGraph,
        edge_def: EdgeDefinition
    ) -> None:
        """Add edge to graph"""
        # Handle special source/target names
        source = START if edge_def.source == "__start__" else edge_def.source
        target = END if edge_def.target == "__end__" else edge_def.target

        # Conditional edge
        if edge_def.condition:
            # Special handling for loop edges
            if edge_def.condition.type == "loop" and edge_def.condition.loop_config:
                loop_config = edge_def.condition.loop_config
                controller_node_id = f"__loop_controller_{loop_config.loop_id}"

                # Check if this is a parallel FOREACH loop
                if loop_config.mode == LoopMode.FOREACH and loop_config.parallel:
                    # Parallel execution using Send API
                    # Source -> Controller (for initialization)
                    graph.add_edge(source, controller_node_id)

                    # Controller -> Parallel Send to body nodes
                    routing_func = create_loop_parallel_routing_function(
                        loop_config, resolve_reference
                    )
                    path_map = [loop_config.body_target]
                    graph.add_conditional_edges(
                        controller_node_id,
                        routing_func,
                        path_map
                    )

                    # Body -> Exit (parallel executions converge)
                    exit_target = END if loop_config.exit_target == "__end__" else loop_config.exit_target
                    graph.add_edge(loop_config.body_target, exit_target)

                    logger.info(f"Added parallel FOREACH loop: {source} -> {controller_node_id} -> Send({loop_config.body_target}) -> {loop_config.exit_target}")
                else:
                    # Sequential loop with cycle
                    # Edge 1: Source -> Controller (entry point)
                    graph.add_edge(source, controller_node_id)
                    logger.info(f"Loop edge 1: {source} -> {controller_node_id}")

                    # Edge 2: Controller -> Body or Exit (conditional)
                    exit_target = END if loop_config.exit_target == "__end__" else loop_config.exit_target
                    # Pass actual exit_target to handle END properly
                    routing_func = self._create_loop_routing_with_increment(loop_config, exit_target)
                    path_map = [loop_config.body_target, exit_target]
                    graph.add_conditional_edges(
                        controller_node_id,
                        routing_func,
                        path_map
                    )
                    logger.info(f"Loop edge 2 (conditional): {controller_node_id} -> {path_map}")

                    # Edge 3: Body end -> Controller (cycle back)
                    # If body_end not specified, use body_target (single-node loop)
                    cycle_source = loop_config.body_end if loop_config.body_end else loop_config.body_target
                    graph.add_edge(cycle_source, controller_node_id)
                    logger.info(f"Loop edge 3 (cycle): {cycle_source} -> {controller_node_id}")

                    logger.info(f"Added sequential loop: {source} -> {controller_node_id} <-> {loop_config.body_target}...{cycle_source} -> {loop_config.exit_target} (mode={loop_config.mode.value})")

                return

            routing_func = await self._create_routing_function(edge_def.condition)

            # Build path map for conditional edges
            # LangGraph accepts either a list or a dict for routing
            if edge_def.condition.branches:
                # For branches, routing function returns target directly
                target_list = [branch.target for branch in edge_def.condition.branches]
                if edge_def.condition.default:
                    target_list.append(edge_def.condition.default)
                # Handle END in target list
                path_map = [END if t == "__end__" else t for t in target_list]
            elif edge_def.route_map:
                # For route_map (especially LLM routing), use dict mapping
                # routing_func returns key (e.g., "verify"), LangGraph maps to target
                path_map = {
                    key: (END if val == "__end__" else val)
                    for key, val in edge_def.route_map.items()
                }
            else:
                # Fallback to edge target
                path_map = [target] if target else []

            graph.add_conditional_edges(
                source,
                routing_func,
                path_map
            )
            logger.info(f"Added conditional edge: {edge_def.source} -> {path_map}")

        # Regular edge
        else:
            graph.add_edge(source, target)
            logger.info(f"Added edge: {edge_def.source} -> {edge_def.target}")

    async def _create_routing_function(
        self,
        condition_def
    ) -> Callable:
        """Create routing function from condition definition"""
        if condition_def.type == "expression":
            # Handle multi-branch conditional routing
            if condition_def.branches:
                def route(state: Dict[str, Any]) -> str:
                    """Evaluate each branch and return target of first match"""
                    namespace = {"state": state}

                    # Try each branch in order
                    for branch in condition_def.branches:
                        try:
                            result = safe_eval(branch.condition, namespace)
                            if result:
                                logger.info(f"Branch '{branch.name}' matched, routing to: {branch.target}")
                                return branch.target
                        except Exception as e:
                            logger.warning(f"Branch '{branch.name}' evaluation failed: {e}")
                            continue

                    # No branch matched, use default
                    default_target = condition_def.default or END
                    logger.info(f"No branch matched, using default: {default_target}")
                    return default_target

                return route

            # Single expression routing (legacy support)
            else:
                def route(state: Dict[str, Any]) -> str:
                    namespace = {"state": state}
                    try:
                        result = safe_eval(condition_def.expression, namespace)
                        return str(result)
                    except Exception as e:
                        logger.error(f"Routing expression failed: {e}")
                        return END

                return route

        elif condition_def.type == "llm":
            # Initialize LLM for routing
            from .llm_max_tokens_resolver import resolve_max_tokens
            scenario = self.scenario_override or "workflow_llm_node"
            max_tokens = resolve_max_tokens(
                scenario=scenario,
                integration_name=condition_def.llm.integration_name,
                model_id=condition_def.llm.model_id,
            )
            llm, credential_data = await initialize_llm(
                condition_def.llm,
                self.db,
                self.organization_id,
                self.user_id,
                max_tokens=max_tokens,
            )
            logger.info(
                f"[CONDITIONAL_EDGE_LLM] scenario={scenario} max_tokens={max_tokens}"
            )

            # Extract credential info for usage tracking
            credential_id = credential_data.get("credential_id")
            auth_type = credential_data.get("auth_type")

            async def route(state: Dict[str, Any]) -> str:
                # Safe formatting for missing keys
                class SafeDict(dict):
                    def __missing__(self, key):
                        return f"{{{key}}}"
                prompt = condition_def.prompt_template.format_map(SafeDict(state))

                # Invoke LLM with callback handler
                usage_callback = UsageMetadataCallbackHandler()
                response = await llm.ainvoke([HumanMessage(content=prompt)], config={"callbacks": [usage_callback]})

                # Log captured usage
                logger.info(f"[CALLBACK Routing] Captured usage_metadata: {usage_callback.usage_metadata}")

                # ⭐ Record LLM usage for routing (token tracking)
                try:
                    await record_llm_usage(
                        db=self.db,
                        organization_id=self.organization_id,
                        user_id=self.user_id,
                        llm_config=condition_def.llm,
                        credential_id=credential_id,
                        auth_type=auth_type,
                        response=response,
                        success=True,
                        mcp_request_identity=self.mcp_request_identity,
                    )
                except Exception as e:
                    logger.error(f"Failed to record LLM usage in routing: {e}", exc_info=True)
                    if self.mcp_request_identity is not None:
                        raise

                return response.content.strip()

            return route

        else:
            raise ValueError(f"Unsupported condition type: {condition_def.type}")
