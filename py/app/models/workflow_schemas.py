"""
Workflow Schema Models

Pydantic models for dynamic LangGraph workflow definitions.
"""
from __future__ import annotations  # Enable forward references for type hints

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing import Optional, List, Dict, Any, Literal, Union, TYPE_CHECKING
from enum import Enum


# ==================== Tool & LLM Configuration ====================

class ToolDefinition(BaseModel):
    """Tool definition for Agent Node and Tool Node.

    Parameter handling differs by node type:
    - Agent Node: Only uses parameter_defaults (LLM decides parameters autonomously)
    - Tool Node: Uses both parameter_defaults and parameter_overrides (deterministic control)

    If you need to force specific parameter values, use Tool Node instead of Agent Node.
    """
    integration_name: str = Field(..., description="Integration name (e.g., 'tavily', 'github')")
    service_name: str = Field(..., description="Service/action name (e.g., 'web_search', 'create_issue')")
    credential_id: Optional[str] = Field(None, description="Optional specific credential ID to use")
    parameter_defaults: Optional[Dict[str, Any]] = Field(
        None,
        description="Default parameter values. Used when LLM doesn't specify a value (Agent Node) or as base values (Tool Node). Supports {{nodeId.path}} references."
    )
    parameter_overrides: Optional[Dict[str, Any]] = Field(
        None,
        description="Override parameter values. ONLY used by Tool Node (ignored by Agent Node). Always applied regardless of other values. Supports {{nodeId.path}} references."
    )


class LLMConfig(BaseModel):
    """LLM configuration following the same pattern as /test endpoint"""
    integration_name: str = Field(..., description="Integration name (e.g., 'anthropic', 'openai', 'local_model')")
    provider_id: str = Field(..., description="Provider ID (e.g., 'anthropic', 'openai')")
    model_id: str = Field(..., description="Model ID (e.g., 'gpt-5.2')")
    temperature: Optional[float] = Field(0.4, description="Temperature for model generation")
    credential_id: Optional[str] = Field(None, description="Optional specific credential ID to use")


# ==================== Node Type Definitions ====================

class NodeType(str, Enum):
    """Supported node types"""
    LLM = "llm"  # LLM call node
    TOOL = "tool"  # Tool execution node
    AGENT = "agent"  # Agent with tools (LLM + tools in loop)
    FUNCTION = "function"  # Custom function node
    IF_ELSE = "if_else"  # Operator-based branch routing
    LLM_ROUTER = "llm_router"  # LLM-decided branch routing
    LOOP = "loop"  # Loop control (FOR/FOREACH/WHILE) — container, owns a body
    NOTE = "note"  # Canvas annotation — no ports, never executes
    EVALUATOR = "evaluator"  # Scores a value against named criteria
    WAIT = "wait"  # Pause before continuing
    MEMORY = "memory"  # State that outlives the run
    WORKFLOW = "workflow"  # Run another workflow as a step

    # Triggers — the ways a run can begin. Every name ends in `_trigger`, which is what keeps the
    # inbound api trigger from colliding with the outbound `api` node while meaning the opposite
    # direction, and makes the category machine-checkable instead of a convention to remember.
    MANUAL_TRIGGER = "manual_trigger"
    SCHEDULE_TRIGGER = "schedule_trigger"
    WEBHOOK_TRIGGER = "webhook_trigger"
    API_TRIGGER = "api_trigger"
    RESPONSE = "response"  # Declares the workflow's output contract; terminates the run
    INTERRUPT = "interrupt"  # Human-in-the-loop interrupt
    TRANSFORMER = "transformer"  # Data transformation node
    GUARDRAILS = "guardrails"  # Guardrails validation node
    KNOWLEDGE = "knowledge"  # Knowledge base retrieval node
    FILES = "files"  # Workspace files read/write node

    # DEPRECATED — retained for one deploy cycle so stored graphs written before the
    # if_else/llm_router/loop split still validate. Every payload carrying this type is
    # rewritten to one of the three above by NodeDefinition's `mode='before'` validator
    # (see normalize_legacy_conditional_node), so nothing downstream of validation ever
    # observes it. Removed in the follow-up PR once the data migration reports zero rows.
    CONDITIONAL = "conditional"


class StateFieldType(str, Enum):
    """Supported state field types"""
    STRING = "string"
    INTEGER = "integer"
    FLOAT = "float"
    BOOLEAN = "boolean"
    OBJECT = "object"
    ARRAY = "array"
    MESSAGES = "messages"  # Special type for message arrays


class ReducerType(str, Enum):
    """Reducer types for state fields"""
    NONE = "none"  # No reducer (replace)
    ADD = "add"  # Append to list
    UPDATE = "update"  # Update dict


# ==================== State Schema ====================

class StateField(BaseModel):
    """Definition of a state field"""
    type: StateFieldType = Field(..., description="Type of the field")
    description: Optional[str] = Field(None, description="Description of the field")
    reducer: Optional[ReducerType] = Field(ReducerType.NONE, description="Reducer type for the field")
    required: bool = Field(False, description="Whether the field is required")
    default: Optional[Any] = Field(None, description="Default value")


class StateSchema(BaseModel):
    """State schema definition"""
    fields: Dict[str, StateField] = Field(..., description="State fields")


# ==================== Node Configurations ====================

class LLMNodeConfig(BaseModel):
    """Configuration for LLM node"""
    llm: LLMConfig = Field(..., description="LLM configuration")
    system_prompt: Optional[str] = Field(None, description="System prompt for the LLM")
    user_prompt: Optional[str] = Field(None, description="User prompt/message template. Use {{nodeId.path}} or {{input}} for references")
    prompt_template: Optional[str] = Field(None, description="[DEPRECATED] Use user_prompt instead. Prompt template with {{nodeId.path}} references")
    input_keys: Optional[List[str]] = Field(None, description="[DEPRECATED] Use {{nodeId}} references instead")
    output_key: Optional[str] = Field(None, description="[DEPRECATED] Output is stored under node ID automatically")
    structured_output_schema: Optional[Dict[str, Any]] = Field(None, description="Pydantic schema for structured output")
    structured_output_strict: bool = Field(
        False,
        description=(
            "When true, with_structured_output enforces strict schema "
            "validation: model responses that don't exactly match the schema "
            "fail instead of being silently coerced. Default false preserves "
            "pre-langchain-1.3 loose-validation behaviour. Opt in per node "
            "for schemas where you want the model to fail fast on drift."
        ),
    )

    @model_validator(mode='before')
    @classmethod
    def normalize_prompt_fields(cls, data: Any) -> Any:
        """
        Normalize prompt fields: if prompt_template is set but user_prompt is not,
        copy prompt_template to user_prompt for backwards compatibility.
        """
        if not isinstance(data, dict):
            return data

        # If only prompt_template is provided, use it as user_prompt
        if data.get('prompt_template') and not data.get('user_prompt'):
            data['user_prompt'] = data['prompt_template']

        return data


class ToolNodeConfig(BaseModel):
    """Configuration for tool node"""
    tool: ToolDefinition = Field(..., description="Tool definition")
    input_mapping: Dict[str, Any] = Field(default_factory=dict, description="Mapping of tool parameters. Use {{nodeId.path}} for references")
    output_key: Optional[str] = Field(None, description="[DEPRECATED] Output is stored under node ID automatically")


class AgentNodeConfig(BaseModel):
    """Configuration for agent node (LLM + tools in loop)"""
    llm: LLMConfig = Field(..., description="LLM configuration")
    tools: List[ToolDefinition] = Field(default_factory=list, description="Tools available to the agent")
    system_prompt: str = Field(..., description="System prompt for the agent. Use {{nodeId.path}} for references")
    user_prompt: Optional[str] = Field(None, description="User prompt/message template. Use {{nodeId.path}} or {{input}} for references")
    prompt_template: Optional[str] = Field(None, description="[DEPRECATED] Use user_prompt instead. Prompt template with {{nodeId.path}} references")
    input_mapping: Dict[str, Any] = Field(default_factory=dict, description="Mapping of input parameters. Use {{nodeId.path}} for references")
    input_keys: Optional[List[str]] = Field(None, description="[DEPRECATED] Use prompt_template or input_mapping instead")
    output_key: Optional[str] = Field(None, description="[DEPRECATED] Output is stored under node ID automatically")
    max_iterations: int = Field(10, description="Maximum number of iterations")

    @model_validator(mode='before')
    @classmethod
    def normalize_prompt_fields(cls, data: Any) -> Any:
        """
        Normalize prompt fields: if prompt_template is set but user_prompt is not,
        copy prompt_template to user_prompt for backwards compatibility.
        """
        if not isinstance(data, dict):
            return data

        # If only prompt_template is provided, use it as user_prompt
        if data.get('prompt_template') and not data.get('user_prompt'):
            data['user_prompt'] = data['prompt_template']

        return data


class InterruptNodeConfig(BaseModel):
    """Configuration for interrupt node (human-in-the-loop)"""
    message: str = Field(..., description="Message to display to the user. Use {{nodeId.path}} for references")
    data_keys: List[str] = Field(default_factory=list, description="[DEPRECATED] Use {{nodeId}} references in message instead")
    output_key: Optional[str] = Field(None, description="[DEPRECATED] Output is stored under node ID automatically")
    resume_schema: Optional[Dict[str, Any]] = Field(None, description="JSON Schema defining expected resume value structure")
    examples: Optional[Dict[str, Any]] = Field(None, description="Example resume values (e.g., {'approve': {...}, 'reject': {...}})")


class FunctionNodeConfig(BaseModel):
    """Configuration for the function node — a predefined function, or authored code.

    Two modes, distinguished by which field is set. `function_name` selects one of the built-ins
    that have always been here; `code` runs the author's own Python or JavaScript in a sandbox.

    The built-ins are kept rather than migrated. They are the entire population of existing
    function nodes, they need no sandbox, and rewriting them as snippets would turn a working
    node into a slower one with a new failure mode.

    Code runs in an isolated guest. See services/code_sandbox.py for runtime limits.
    """
    function_name: Optional[str] = Field(None, description="Name of predefined function")

    # --- authored code -------------------------------------------------------------------
    language: Optional[Literal["python", "javascript"]] = Field(
        None, description="Language of `code`. Required when code is set."
    )
    code: Optional[str] = Field(
        None,
        description=(
            "Source to run in a sandbox. Values from input_mapping arrive as NAMED VARIABLES — "
            "do not interpolate references into the text."
        ),
    )
    timeout_ms: Optional[int] = Field(
        None, ge=1, le=120_000, description="Sandbox timeout. Defaults to 30s, capped at 120s."
    )
    # Opt-in and empty by default. Anything else means a snippet that needed one token could read
    # every credential the organization holds.
    credentials: List[str] = Field(
        default_factory=list,
        description="Credential ids the code may read from its environment. None unless named.",
    )
    input_mapping: Dict[str, Any] = Field(default_factory=dict, description="Mapping of function parameters. Use {{nodeId.path}} for references")
    input_keys: List[str] = Field(default_factory=list, description="[DEPRECATED] Use input_mapping with {{nodeId}} references instead")
    output_key: Optional[str] = Field(None, description="[DEPRECATED] Output is stored under node ID automatically")
    parameters: Optional[Dict[str, Any]] = Field(None, description="Additional static parameters")

    @model_validator(mode='after')
    def validate_one_mode(self):
        """Exactly one of the two modes, and `language` is not optional once code exists.

        Checked here rather than at run time because the failure is otherwise invisible: a node
        with neither field set validates cleanly, saves, and then raises three nodes into a run
        that has already spent money getting there.
        """
        if self.code and self.function_name:
            raise ValueError(
                "function node has both 'code' and 'function_name' — set one. "
                "Use 'code' to run your own program, 'function_name' for a built-in."
            )
        if not self.code and not self.function_name:
            raise ValueError("function node requires either 'code' or 'function_name'")
        if self.code and not self.language:
            raise ValueError("function node with 'code' requires 'language' (python or javascript)")
        return self


# ==================== Transformer Node Configuration ====================

class TransformOperationType(str, Enum):
    """Available transformation operations"""
    # String operations
    UPPERCASE = "uppercase"
    LOWERCASE = "lowercase"
    TRIM = "trim"
    CONCAT = "concat"
    SPLIT = "split"
    REPLACE = "replace"
    TEMPLATE = "template"
    SUBSTRING = "substring"

    # Object operations
    PICK = "pick"
    OMIT = "omit"
    RENAME = "rename"
    MERGE = "merge"
    FLATTEN = "flatten"
    NEST = "nest"
    DEFAULT = "default"
    SET = "set"

    # Array operations
    MAP = "map"
    FILTER = "filter"
    SORT = "sort"
    FIRST = "first"
    LAST = "last"
    COUNT = "count"
    SUM = "sum"
    AVG = "avg"
    GROUP_BY = "group_by"
    UNIQUE = "unique"
    REVERSE = "reverse"
    SLICE = "slice"

    # Type conversions
    TO_STRING = "to_string"
    TO_NUMBER = "to_number"
    TO_BOOLEAN = "to_boolean"
    TO_ARRAY = "to_array"
    PARSE_JSON = "parse_json"
    TO_JSON = "to_json"

    # Date operations
    FORMAT_DATE = "format_date"
    PARSE_DATE = "parse_date"

    # Math operations
    MATH = "math"
    ROUND = "round"
    ABS = "abs"
    MIN = "min"
    MAX = "max"


class TransformOperation(BaseModel):
    """Single transformation operation"""
    type: TransformOperationType = Field(..., description="Type of transformation")
    field: Optional[str] = Field(None, description="Field to apply transformation to (dot notation supported)")
    params: Optional[Dict[str, Any]] = Field(None, description="Operation-specific parameters")


class TransformerNodeConfig(BaseModel):
    """Configuration for transformer node"""
    source: Optional[str] = Field(None, description="Source reference using {{nodeId.path}} syntax")
    source_key: Optional[str] = Field(None, description="[DEPRECATED] Use 'source' with {{nodeId}} reference instead")
    operations: List[TransformOperation] = Field(..., description="List of transformation operations to apply in order")
    output_key: Optional[str] = Field(None, description="[DEPRECATED] Output is stored under node ID automatically")


# Canonical comparison operators for branch conditions.
#
# This list is the single source of truth and must stay in sync with two other places:
#   - the palette served to the builder UI (app/api/workflows.py, "condition_operators")
#   - the evaluator (app/services/workflow_engine.py, _evaluate_branch_operator)
# `test_branch_operators_are_consistent` enforces all three agree.
#
# History: the served palette advertised 15 operators while this Literal accepted only 12,
# under two different spellings for >=/<=. The five palette-only values (matches_regex,
# is_true, is_false, and the no-trailing-s spellings) were rejected here, so choosing one in
# the UI produced an HTTP 500 on save. The palette spelling is canonical; the legacy
# trailing-s spelling is accepted and normalized for the sake of already-stored graphs.
ComparisonOperator = Literal[
    "equals",
    "not_equals",
    "contains",
    "not_contains",
    "greater_than",
    "less_than",
    "greater_than_or_equal",
    "less_than_or_equal",
    "starts_with",
    "ends_with",
    "is_empty",
    "is_not_empty",
    "matches_regex",
    "is_true",
    "is_false",
]

# Operators that compare against nothing — `value` is not required for these.
UNARY_OPERATORS = frozenset({"is_empty", "is_not_empty", "is_true", "is_false"})

_LEGACY_OPERATOR_ALIASES = {
    "greater_than_or_equals": "greater_than_or_equal",
    "less_than_or_equals": "less_than_or_equal",
}


class ExpressionBranch(BaseModel):
    """One branch of an if_else node: compare `source` against `value`, route to `target`.

    Branches are evaluated in order and the first match wins.
    """
    id: str = Field(..., description="Unique branch identifier")
    source: str = Field(..., description="Source value reference (e.g., '{{input}}' or '{{nodeId.field}}')")
    operator: ComparisonOperator = Field(..., description="Comparison operator")
    value: Optional[str] = Field(None, description="Value to compare against (not needed for is_empty/is_not_empty/is_true/is_false)")
    target: str = Field(..., description="Target node ID if condition matches")

    @field_validator('operator', mode='before')
    @classmethod
    def normalize_legacy_operator(cls, v):
        """Accept the pre-split trailing-s spelling of >= and <= from stored graphs."""
        if isinstance(v, str):
            return _LEGACY_OPERATOR_ALIASES.get(v, v)
        return v


def validate_route_keys(routes: Optional[Dict[str, str]]) -> Optional[Dict[str, str]]:
    """Reject route keys containing the two characters JSON Pointer has to escape.

    A route key becomes a path segment in the RFC 6902 patches the collaborative layer emits
    (`/nodes/3/config/llm_router_config/routes/<key>`) and a connection handle id in the builder.
    `/` and `~` are the only characters that need escaping there, and escaping them cannot be made
    safe from one side: the library that writes patches unescapes `~0`/`~1`, while the in-memory
    applier splits the path on `/` and does not — so a key containing either character makes the
    two appliers disagree about which field was edited. Everyone's screen then shows an edit the
    database rejected.

    Constrained here rather than in each client because this is the only place all of them agree
    on. Everything else is allowed: spaces and non-ASCII are fine, and route keys are matched
    against free-text LLM output anyway.
    """
    if not routes:
        return routes
    bad = sorted(k for k in routes if "/" in k or "~" in k)
    if bad:
        raise ValueError(
            f"route keys may not contain '/' or '~' (offending keys: {bad}). "
            f"Those characters require JSON Pointer escaping and corrupt collaborative edits."
        )
    return routes


class IfElseNodeConfig(BaseModel):
    """Configuration for an if_else node — deterministic operator-based branch routing.

    Evaluates `expression_branches` in order and routes to the first branch whose comparison
    holds, falling back to `default_target`. The node itself does not route: it writes the
    resolved target into state and the graph builder attaches the LangGraph conditional edges
    that act on it (see workflow_engine._create_if_else_node).

    `expression` is the legacy Python-expression form, kept because stored graphs use it. Its
    result is looked up in `routes` to obtain the target.
    """
    expression_branches: Optional[List[ExpressionBranch]] = Field(None, description="Ordered branch conditions; first match wins")
    default_target: Optional[str] = Field(None, description="Target node if no branch matches")

    # Legacy Python-expression form
    expression: Optional[str] = Field(None, description="Python expression whose result is looked up in 'routes'")
    routes: Optional[Dict[str, str]] = Field(None, description="Mapping of expression results to target node IDs (used with 'expression')")

    _check_route_keys = field_validator('routes')(
        classmethod(lambda cls, v: validate_route_keys(v))
    )

    @model_validator(mode='after')
    def validate_if_else_config(self):
        # `routes` alone is accepted because the pre-split validator accepted it, and stored
        # graphs use it. Such a node cannot actually select a branch — there is no expression to
        # evaluate — so it falls through to default_target or END. Rejecting it here would make
        # a workflow that saved fine yesterday unsaveable today, which is a worse outcome than
        # preserving a degenerate config the engine already handles.
        if not self.expression_branches and not self.expression and not self.routes:
            raise ValueError(
                "if_else node requires 'expression_branches', 'expression', or 'routes'"
            )
        if self.expression and not self.routes and not self.default_target:
            raise ValueError("if_else node using 'expression' requires 'routes' or 'default_target'")
        return self


class LLMRouterNodeConfig(BaseModel):
    """Configuration for an llm_router node — an LLM picks the branch.

    The LLM is prompted with `prompt_template` (rendered against workflow state) and its reply
    is matched against the keys of `routes` to select a target node. As with if_else, the node
    writes the resolved target into state and the graph builder attaches the conditional edges.
    """
    llm: LLMConfig = Field(..., description="LLM used to make the routing decision")
    routes: Dict[str, str] = Field(..., description="Mapping of decision keys to target node IDs")
    prompt_template: Optional[str] = Field(None, description="Prompt for the routing decision; supports {{nodeId.path}} references")
    default_target: Optional[str] = Field(None, description="Target node if the decision matches no route")

    _check_route_keys = field_validator('routes')(
        classmethod(lambda cls, v: validate_route_keys(v))
    )

    @model_validator(mode='after')
    def validate_llm_router_config(self):
        if not self.routes:
            raise ValueError("llm_router node requires a non-empty 'routes' mapping")
        return self


class ConditionalNodeConfig(BaseModel):
    """DEPRECATED — the pre-split combined config for the removed `conditional` node type.

    Retained for one deploy cycle so stored graphs still validate. Payloads carrying it are
    rewritten into IfElseNodeConfig / LLMRouterNodeConfig / LoopConfig by NodeDefinition's
    `mode='before'` validator, so no runtime code path consumes this model. Removed in the
    follow-up PR once the data migration reports zero remaining rows.

    Validation is deliberately permissive: its only job is to let historical payloads through
    to the normalizer, which applies the real per-type validation.
    """
    condition_type: Literal["expression", "llm", "loop"] = Field(..., description="Type of condition")
    expression: Optional[str] = Field(None, description="Python expression for evaluation (if condition_type='expression')")
    llm: Optional[LLMConfig] = Field(None, description="LLM config for decision (if condition_type='llm')")
    prompt_template: Optional[str] = Field(None, description="Prompt for LLM decision")
    routes: Optional[Dict[str, str]] = Field(None, description="Mapping of condition values to next nodes")
    expression_branches: Optional[List[ExpressionBranch]] = Field(None, description="Visual expression branches for conditional routing")
    default_target: Optional[str] = Field(None, description="Default target node if no condition matches")
    loop_config: Optional[LoopConfig] = Field(None, description="Loop configuration (required for condition_type='loop')")


# Maps the deprecated ConditionalNodeConfig.condition_type discriminator onto the node type
# that replaced it.
LEGACY_CONDITION_TYPE_TO_NODE_TYPE = {
    "expression": "if_else",
    "llm": "llm_router",
    "loop": "loop",
}

LEGACY_CONDITIONAL_NODE_TYPE = "conditional"


def split_legacy_conditional_config(conditional_config: Dict[str, Any]) -> tuple:
    """Translate a pre-split ``conditional_config`` into ``(node_type, config_field, config)``.

    Shared by NodeDefinition's read-time normalizer and by the data migration, so a graph
    rewritten on disk and a graph normalized in memory produce identical results.

    ``condition_type`` is inferred when absent — stored graphs predate the field being
    mandatory, and guessing from the populated keys is strictly better than rejecting a
    workflow the user can still see on their canvas.

    Raises ValueError if the config cannot be classified or is missing what its target type
    requires; callers are expected to attach the offending node ID to the message.
    """
    if not isinstance(conditional_config, dict):
        raise ValueError(f"conditional_config must be an object, got {type(conditional_config).__name__}")

    condition_type = conditional_config.get("condition_type")
    if condition_type is None:
        if conditional_config.get("loop_config"):
            condition_type = "loop"
        elif conditional_config.get("llm"):
            condition_type = "llm"
        elif conditional_config.get("expression_branches") or conditional_config.get("expression"):
            condition_type = "expression"
        else:
            raise ValueError(
                "conditional_config has no 'condition_type' and none of "
                "'loop_config'/'llm'/'expression_branches'/'expression' to infer it from"
            )

    node_type = LEGACY_CONDITION_TYPE_TO_NODE_TYPE.get(condition_type)
    if node_type is None:
        raise ValueError(
            f"unknown condition_type {condition_type!r} "
            f"(expected one of {sorted(LEGACY_CONDITION_TYPE_TO_NODE_TYPE)})"
        )

    if node_type == "loop":
        # The loop payload is nested one level deeper than the other two: the replacement
        # `loop_config` field IS the inner object, not a wrapper around it.
        loop_config = conditional_config.get("loop_config")
        if not loop_config:
            raise ValueError("condition_type='loop' requires 'loop_config'")
        return "loop", "loop_config", loop_config

    if node_type == "llm_router":
        if not conditional_config.get("llm"):
            raise ValueError(
                "condition_type='llm' requires an 'llm' config. This was never enforced before "
                "the node split, so the node was saveable but could never build a graph"
            )
        config = {
            "llm": conditional_config["llm"],
            "routes": conditional_config.get("routes") or {},
        }
        for optional_key in ("prompt_template", "default_target"):
            if conditional_config.get(optional_key) is not None:
                config[optional_key] = conditional_config[optional_key]
        return "llm_router", "llm_router_config", config

    config = {}
    for key in ("expression_branches", "default_target", "expression", "routes"):
        if conditional_config.get(key) is not None:
            config[key] = conditional_config[key]
    return "if_else", "if_else_config", config


# ==================== Guardrails Node Configuration ====================

class JsonValidationConfig(BaseModel):
    """JSON Schema validation configuration"""
    enabled: bool = Field(default=False, description="Enable JSON validation")
    schema_def: Optional[Dict[str, Any]] = Field(None, description="JSON Schema definition for validation", alias="schema")
    strict_mode: bool = Field(default=False, description="Strict mode - fail on additional properties")

    model_config = ConfigDict(populate_by_name=True)


class RegexValidationConfig(BaseModel):
    """Regex pattern validation configuration"""
    enabled: bool = Field(default=False, description="Enable regex validation")
    pattern: Optional[str] = Field(None, description="Regex pattern to match against")
    flags: Optional[str] = Field(None, description="Regex flags (i=ignore case, m=multiline, s=dotall)")
    match_mode: Literal["full_match", "contains", "search"] = Field(
        default="contains",
        description="Match mode: full_match (entire string), contains (pattern anywhere), search (first match)"
    )
    negate: bool = Field(
        default=False,
        description="Negate the match result (useful for 'must NOT contain' patterns like content safety)"
    )
    error_message: Optional[str] = Field(None, description="Custom error message on validation failure")


class HallucinationCheckConfig(BaseModel):
    """Hallucination detection configuration (placeholder for future knowledge base integration)"""
    enabled: bool = Field(default=False, description="Enable hallucination check")
    knowledge_base_id: Optional[str] = Field(None, description="Knowledge base ID for grounding (future feature)")
    model: Optional[str] = Field(None, description="Model to use for hallucination detection")
    confidence_threshold: float = Field(
        default=0.7,
        description="Confidence threshold (0.0-1.0) - below this is considered potential hallucination",
        ge=0.0,
        le=1.0
    )
    method: Literal["self_check", "knowledge_base", "hybrid"] = Field(
        default="self_check",
        description="Detection method: self_check (LLM self-evaluation), knowledge_base (RAG-based), hybrid (both)"
    )


class PIIType(str, Enum):
    """Supported PII types for detection"""
    EMAIL = "email"
    PHONE = "phone"
    CREDIT_CARD = "credit_card"
    SSN = "ssn"
    IP_ADDRESS = "ip_address"
    MAC_ADDRESS = "mac_address"
    IBAN = "iban"
    URL = "url"
    DATE_OF_BIRTH = "date_of_birth"
    PASSPORT = "passport"
    DRIVERS_LICENSE = "drivers_license"
    TAX_ID = "tax_id"  # TCKN, vergi no, etc.
    CUSTOM = "custom"  # Custom regex patterns


class PIIDetectionConfig(BaseModel):
    """PII (Personally Identifiable Information) detection configuration"""
    enabled: bool = Field(default=False, description="Enable PII detection")
    pii_types: List[PIIType] = Field(
        default_factory=lambda: [PIIType.EMAIL, PIIType.PHONE, PIIType.CREDIT_CARD],
        description="PII types to detect"
    )
    action: Literal["block", "mask", "flag"] = Field(
        default="mask",
        description="Action on PII detection: block (fail), mask (replace with ***), flag (warn but continue)"
    )
    custom_patterns: Optional[Dict[str, str]] = Field(
        None,
        description="Custom regex patterns for PII detection: {'pattern_name': 'regex_pattern'}"
    )
    language: str = Field(default="en", description="Language for locale-specific PII patterns (en, tr, de, etc.)")
    mask_char: str = Field(default="*", description="Character to use for masking")
    mask_preserve_length: bool = Field(default=True, description="Preserve original length when masking")


class GuardrailsAction(str, Enum):
    """Action to take when guardrail validation fails"""
    BLOCK = "block"  # Stop execution and return error
    WARN = "warn"  # Log warning but continue
    TRANSFORM = "transform"  # Transform the data (e.g., mask PII)
    ROUTE = "route"  # Route to a different node


class GuardrailsNodeConfig(BaseModel):
    """Configuration for guardrails validation node"""
    source: str = Field(..., description="Source data reference using {{nodeId.path}} syntax")

    # Validation configurations
    json_validation: Optional[JsonValidationConfig] = Field(None, description="JSON schema validation")
    regex_validation: Optional[RegexValidationConfig] = Field(None, description="Regex pattern validation")
    hallucination_check: Optional[HallucinationCheckConfig] = Field(None, description="Hallucination detection")
    pii_detection: Optional[PIIDetectionConfig] = Field(None, description="PII detection and handling")

    # Action configuration
    on_failure: GuardrailsAction = Field(
        default=GuardrailsAction.BLOCK,
        description="Action when any validation fails"
    )
    failure_route: Optional[str] = Field(
        None,
        description="Target node when on_failure=route"
    )
    continue_on_partial_failure: bool = Field(
        default=False,
        description="Continue if some validations pass (only fail if all fail)"
    )


# ==================== Knowledge Node Configuration ====================

class KnowledgeProviderType(str, Enum):
    """Knowledge provider types.

    Native ModuleX knowledge bases only. External vector databases
    (Qdrant, Pinecone, Weaviate, MongoDB Atlas) are regular integrations
    used through integration nodes, not through the knowledge node.
    """
    MODULEXDB = "modulexdb"  # ModulexDB knowledge base


class KnowledgeOutputFormat(str, Enum):
    """Output format for knowledge retrieval"""
    CHUNKS = "chunks"  # Return individual chunks with metadata
    CONTEXT = "context"  # Return formatted context string for RAG
    BOTH = "both"  # Return both chunks and formatted context


class KnowledgeNodeConfig(BaseModel):
    """Configuration for knowledge retrieval node.

    Retrieves relevant information from native ModuleX knowledge bases
    for RAG workflows. Use credential_id linked to a ModulexDB knowledge base.

    External vector databases (Qdrant, Pinecone, Weaviate, MongoDB Atlas)
    are regular integrations — query them with integration nodes instead.

    The query can reference previous node outputs using {{nodeId.path}} syntax.
    """
    # Connection
    credential_id: str = Field(
        ...,
        description="Credential ID for the ModuleX knowledge base"
    )
    provider_type: KnowledgeProviderType = Field(
        default=KnowledgeProviderType.MODULEXDB,
        description="Type of knowledge provider"
    )

    # Query configuration
    query: str = Field(
        ...,
        description="Search query. Supports {{nodeId.path}} references for dynamic queries"
    )
    query_from_input: bool = Field(
        default=False,
        description="If true, use the workflow input as the query instead of the query field"
    )

    # Retrieval settings
    top_k: int = Field(
        default=5,
        description="Number of results to retrieve",
        ge=1,
        le=50
    )
    min_score: float = Field(
        default=0.3,
        description="Minimum similarity score threshold (0-1)",
        ge=0.0,
        le=1.0
    )
    max_tokens: int = Field(
        default=2000,
        description="Maximum tokens in formatted context (for CONTEXT output format)",
        ge=100,
        le=10000
    )

    # Filtering
    document_ids: Optional[List[str]] = Field(
        None,
        description="Filter to specific document IDs"
    )

    # Output configuration
    output_format: KnowledgeOutputFormat = Field(
        default=KnowledgeOutputFormat.CONTEXT,
        description="Output format for retrieved knowledge"
    )
    include_metadata: bool = Field(
        default=True,
        description="Include chunk metadata in results"
    )
    include_source: bool = Field(
        default=True,
        description="Include source document info in formatted context"
    )


class SimpleKnowledgeConfig(BaseModel):
    """Simplified knowledge configuration for simple LLM requests.

    Used when making direct LLM calls with RAG support via the /run endpoint.
    This is a lighter configuration compared to full KnowledgeNodeConfig.

    Example:
        {
            "credential_id": "939f74dc-7b2f-473c-b87d-b95c30c32fd3",
            "provider_type": "modulexdb",
            "top_k": 5,
            "min_score": 0.3
        }
    """
    credential_id: str = Field(
        ...,
        description="Credential ID for the ModuleX knowledge base"
    )
    provider_type: KnowledgeProviderType = Field(
        default=KnowledgeProviderType.MODULEXDB,
        description="Type of knowledge provider"
    )

    # Optional retrieval settings
    top_k: int = Field(
        default=5,
        description="Number of results to retrieve",
        ge=1,
        le=20
    )
    min_score: float = Field(
        default=0.3,
        description="Minimum similarity score threshold (0-1)",
        ge=0.0,
        le=1.0
    )
    max_tokens: int = Field(
        default=2000,
        description="Maximum tokens in formatted context",
        ge=100,
        le=8000
    )


# ==================== Files Node Configuration ====================

class FilesOperation(str, Enum):
    """What a Files node does to the organization's workspace files."""
    READ = "read"  # One bound file's metadata + a serve URL
    LIST = "list"  # Metadata for the files in a folder — discovery, no content
    GET_CONTENT = "get_content"  # One bound file's text content
    WRITE = "write"  # Create a NEW file from a string
    APPEND = "append"  # Append a string to an existing file


class FilesNodeConfig(BaseModel):
    """Configuration for the Files node — read from and write to the org's workspace files.

    One node type covering four operations, selected by ``operation`` (the transformer node's
    shape), rather than four node types: the inputs overlap heavily and the palette stays small.

    Every input except ``operation`` accepts ``{{nodeId.path}}`` references, resolved against the
    run state at execution. That is what lets a file created earlier in the run be used later —
    ``file_id: "{{writeStep.id}}"`` reads back what ``writeStep`` just wrote.

    All access is organization-scoped and enforced by the service layer, not here: a file id
    belonging to another organization is indistinguishable from one that does not exist.
    """
    operation: FilesOperation = Field(
        ...,
        description="Which file operation to perform"
    )

    file_id: Optional[str] = Field(
        None,
        description=(
            "Target file, for read / get_content / append. Accepts a {{nodeId.path}} reference, "
            "e.g. '{{writeStep.id}}' to act on a file created earlier in this run."
        )
    )
    file_name: Optional[str] = Field(
        None,
        description="Display name of the file to create, for write. Supports {{nodeId.path}}."
    )
    content: Optional[str] = Field(
        None,
        description=(
            "Text to write or append, for write / append. Supports {{nodeId.path}}, "
            "e.g. '{{summarize.content}}'."
        )
    )
    folder_id: Optional[str] = Field(
        None,
        description=(
            "Optional folder. For write, the destination; for list, the folder to list. Omit for "
            "the workspace root in both cases. Supports {{nodeId.path}}."
        )
    )
    limit: Optional[str] = Field(
        None,
        description=(
            "Optional maximum number of files to return, for list. Defaults to 50 and is capped "
            "server-side. Supports {{nodeId.path}}."
        )
    )

    @field_validator('limit', mode='before')
    @classmethod
    def coerce_limit_to_string(cls, v):
        """Accept a JSON number as well as a string.

        ``limit`` is typed ``str`` so it can carry a ``{{nodeId.path}}`` reference like every other
        field on this node, but a config panel has every reason to send ``50`` rather than ``"50"``
        for something described as a maximum — and Pydantic v2 does not coerce int to str, so that
        would be a validation error on save. The executor parses and clamps it either way.
        """
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return str(int(v))
        return v

    @model_validator(mode='after')
    def check_required_fields_for_operation(self) -> 'FilesNodeConfig':
        """Enforce the per-operation inputs.

        Caught here rather than at execution because a node missing its target is a BUILD error —
        surfacing it when the workflow is saved is far cheaper than surfacing it halfway through a
        run that has already made LLM calls.

        Identifiers must be non-blank; ``content`` need only be PRESENT. An empty string is a
        meaningful value ("create an empty file"), and rejecting it would confuse an empty upstream
        result with an unconfigured node.

        ``list`` requires nothing at all — both of its inputs are optional, and the default (the
        workspace root, bounded) is a complete, useful configuration on its own.
        """
        def _blank(value: Optional[str]) -> bool:
            return value is None or not value.strip()

        missing: List[str] = []
        if self.operation in (FilesOperation.READ, FilesOperation.GET_CONTENT,
                              FilesOperation.APPEND):
            if _blank(self.file_id):
                missing.append("file_id")
        if self.operation is FilesOperation.WRITE and _blank(self.file_name):
            missing.append("file_name")
        if self.operation in (FilesOperation.WRITE, FilesOperation.APPEND) and self.content is None:
            missing.append("content")

        if missing:
            raise ValueError(
                f"Files node operation '{self.operation.value}' requires: {', '.join(missing)}"
            )
        return self


# ==================== Node Definition ====================

class RetryConfig(BaseModel):
    """Configuration for node retry behavior"""
    max_attempts: int = Field(
        default=3,
        description="Maximum number of attempts (1 = no retry, 3 = 2 retries)",
        ge=1,
        le=10
    )
    initial_interval: float = Field(
        default=1.0,
        description="Initial delay between retries in seconds",
        ge=0.1,
        le=60.0
    )
    backoff_factor: float = Field(
        default=2.0,
        description="Multiplier for delay between retries (exponential backoff)",
        ge=1.0,
        le=5.0
    )
    retry_on_error_types: List[str] = Field(
        default_factory=lambda: ["TimeoutError", "ConnectionError", "HTTPError"],
        description="Error types that trigger retry"
    )


# Maps each node type to the NodeDefinition field holding its configuration.
#
# Module-level rather than inlined in the validator so the data migration and the registry
# consistency tests can import it instead of restating the mapping. `test_node_type_registries`
# asserts every NodeType member appears here.
NODE_TYPE_TO_CONFIG_FIELD = {
    'tool': 'tool_config',
    'llm': 'llm_config',
    'agent': 'agent_config',
    'interrupt': 'interrupt_config',
    'function': 'function_config',
    'if_else': 'if_else_config',
    'llm_router': 'llm_router_config',
    'loop': 'loop_config',
    'note': 'note_config',
    'evaluator': 'evaluator_config',
    'wait': 'wait_config',
    'memory': 'memory_config',
    'workflow': 'sub_workflow_config',
    'manual_trigger': 'manual_trigger_config',
    'schedule_trigger': 'schedule_trigger_config',
    'webhook_trigger': 'webhook_trigger_config',
    'api_trigger': 'api_trigger_config',
    'response': 'response_config',
    'transformer': 'transformer_config',
    'guardrails': 'guardrails_config',
    'knowledge': 'knowledge_config',
    'files': 'files_config',
    # DEPRECATED — see NodeType.CONDITIONAL. Kept so the nested/flat config shapes are still
    # hoisted to root before normalize_legacy_conditional_node rewrites them.
    'conditional': 'conditional_config',
}

# Node types whose configuration drives graph topology. For these, a missing config is not a
# half-filled form the builder can still save — it produces a workflow that cannot compile at
# all, so it is rejected at validation where the error names the node.
ROUTING_NODE_TYPES = frozenset({'if_else', 'llm_router', 'loop'})

# Types that own a body of member nodes, which declare membership via `parent_id`.
#
# One entry, and the set stays because the membership relation is the general mechanism rather than
# a loop detail — `parent_id`, derived entry/tails, container-relative coordinates and the box the
# canvas draws are all written against this, not against `loop`.
CONTAINER_NODE_TYPES = frozenset({'loop'})

# Types that never become a LangGraph node. `note` is the whole category today: it is excluded
# from the graph build, from state fields, and from reachability — a workflow must not fail to run
# because someone left a comment on the canvas.
NON_EXECUTING_NODE_TYPES = frozenset({'note'})

# Where a run can begin. Derived from the naming rule rather than listed, so a trigger type cannot
# be added to the enum and forgotten here — the suffix IS the membership test.
TRIGGER_NODE_TYPES = frozenset(
    member.value for member in NodeType if member.value.endswith('_trigger')
)

# The namespace a trigger's event is exposed under to its input_mapping, so `{{event.body.x}}`
# reads the incoming payload while `{{someNode.field}}` keeps meaning what it always did.
TRIGGER_EVENT_NAMESPACE = 'event'


class NodeDefinition(BaseModel):
    """Complete node definition"""
    id: str = Field(..., description="Unique node identifier")
    type: NodeType = Field(..., description="Type of node")
    name: Optional[str] = Field(None, description="Human-readable node name")
    description: Optional[str] = Field(None, description="Description of what the node does")

    # Node execution control
    enabled: bool = Field(
        default=True,
        description="Whether this node is enabled. Disabled nodes are skipped during execution but remain visible in the workflow definition."
    )

    @field_validator('enabled', mode='before')
    @classmethod
    def enabled_default_true(cls, v):
        """Treat None/null as True (enabled by default)"""
        if v is None:
            return True
        return v

    @model_validator(mode='before')
    @classmethod
    def transform_config_to_type_specific(cls, data: Any) -> Any:
        """
        Transform generic 'config' key to type-specific configuration key.

        The frontend sends node configuration in two possible formats:
        1. Direct: {"tool_config": {...}} at root level
        2. Wrapped: {"config": {"tool_config": {...}}} with nested structure

        This validator handles both cases and normalizes to the expected format.
        """
        if not isinstance(data, dict):
            return data

        node_type = data.get('type')
        config = data.get('config')

        if not config or not node_type or not isinstance(config, dict):
            # A legacy conditional node may carry its config only at root level, with no
            # 'config' key at all, so it still needs rewriting before the enum coercion below.
            return cls.normalize_legacy_conditional_node(data)

        config_field = NODE_TYPE_TO_CONFIG_FIELD.get(node_type)
        if not config_field:
            return data

        # Skip if type-specific config already exists at root level. Still hand off to the
        # legacy normalizer: for a stored `conditional` node this branch IS the common case
        # (root-level conditional_config alongside an unrelated `config` payload), and
        # returning early here would leave it on the dead type with no routing at all.
        if config_field in data:
            return cls.normalize_legacy_conditional_node(data)

        # Check if config contains the type-specific key (nested structure)
        # e.g., {"config": {"tool_config": {...}}}
        if config_field in config:
            # Extract the nested config to root level
            data[config_field] = config[config_field]
        else:
            # Config is the actual configuration (flat structure)
            # e.g., {"config": {"tool": {...}, "input_mapping": {...}}}
            data[config_field] = config

        return cls.normalize_legacy_conditional_node(data)

    @classmethod
    def normalize_legacy_conditional_node(cls, data: Any) -> Any:
        """Rewrite a pre-split `conditional` node into if_else / llm_router / loop.

        Runs while `type` is still a raw string, before enum coercion, so the deprecated value
        never reaches the rest of the system: the engine, the graph builder and every predicate
        downstream see only the three replacement types. That is what keeps the compatibility
        shim confined to this one function instead of duplicating every routing predicate in
        workflow_engine.py.

        Removed in the follow-up PR, together with NodeType.CONDITIONAL and
        ConditionalNodeConfig, once the data migration reports zero remaining rows.
        """
        if not isinstance(data, dict) or data.get('type') != LEGACY_CONDITIONAL_NODE_TYPE:
            return data

        # Root level wins over nested — this mirrors the precedence applied above, and matches
        # what the composer's config-key stripping assumes about "WS echo commit" rows.
        conditional_config = data.get('conditional_config')
        if not conditional_config:
            config = data.get('config')
            if isinstance(config, dict):
                conditional_config = config.get('conditional_config') or config

        # An unconfigured or unclassifiable legacy node is left exactly as it is, on the
        # deprecated type, rather than rejected.
        #
        # These exist in production: the collaborative layer writes workflow_schema without
        # validating, so a `conditional` node dropped on the canvas and never configured reaches
        # the database. Before the split those rows loaded and saved fine and only failed when a
        # graph was built. Raising here would make them unreadable — the user could no longer
        # open the workflow to fix the node, which is strictly worse than the status quo. A read
        # path must never make previously-readable data unreadable.
        #
        # They still cannot run: NodeType.CONDITIONAL has no builder, and create_node_function
        # rejects it by name. That matches the pre-split failure point exactly.
        if not conditional_config:
            return data

        try:
            node_type, config_field, new_config = split_legacy_conditional_config(conditional_config)
        except ValueError:
            return data

        data['type'] = node_type
        data[config_field] = new_config
        data.pop('conditional_config', None)
        return data

    # Visual positioning for frontend workflow diagram
    x: int = Field(..., description="X coordinate for horizontal positioning (workflow flow direction)")
    y: int = Field(..., description="Y coordinate for vertical positioning")

    # Container membership. A node inside a `loop` names its container here, and
    # that single fact replaces the pair of endpoint ids the container used to carry.
    #
    # A member's `x`/`y` are RELATIVE TO ITS CONTAINER, not to the canvas. That is the renderer's
    # native convention for nested nodes, and adopting it means dragging a container moves its
    # body for free instead of requiring every read and write to convert frames. The trade is
    # that x/y means something different for a member than for a top-level node, so anything
    # computing absolute positions must add the container's origin — see
    # services/workflow_layout_geometry.py, which the canvas mirrors.
    parent_id: Optional[str] = Field(None, description="Id of the container node (loop) this node belongs to. This node's x/y are relative to it.")

    # Which edges of the node its ports sit on. Per node rather than per workflow: a canvas mixes
    # a left-to-right main line with a container body that reads top-to-bottom.
    port_orientation: Literal["horizontal", "vertical"] = Field("horizontal", description="Which edges of the node its input and output ports sit on")

    # Last rendered height in pixels, reported by the canvas. The layout engine prefers it over
    # its own estimate; it is never required, because a node that has never been drawn still has
    # to be placeable.
    render_height: Optional[int] = Field(None, ge=1, description="Last measured node height in pixels, reported by the canvas")

    # Retry configuration
    retry_config: Optional[RetryConfig] = Field(
        default=None,
        description="Retry configuration for error handling. If not set, defaults to 2 retries."
    )

    # Node-specific configurations (only one should be set based on type)
    llm_config: Optional[LLMNodeConfig] = None
    tool_config: Optional[ToolNodeConfig] = None
    agent_config: Optional[AgentNodeConfig] = None
    interrupt_config: Optional[InterruptNodeConfig] = None
    function_config: Optional[FunctionNodeConfig] = None
    if_else_config: Optional[IfElseNodeConfig] = None
    llm_router_config: Optional[LLMRouterNodeConfig] = None
    loop_config: Optional[LoopConfig] = None
    note_config: Optional[NoteNodeConfig] = None
    evaluator_config: Optional[EvaluatorNodeConfig] = None
    wait_config: Optional[WaitNodeConfig] = None
    memory_config: Optional[MemoryNodeConfig] = None
    sub_workflow_config: Optional[SubWorkflowNodeConfig] = None
    manual_trigger_config: Optional[ManualTriggerConfig] = None
    schedule_trigger_config: Optional[ScheduleTriggerConfig] = None
    webhook_trigger_config: Optional[WebhookTriggerConfig] = None
    api_trigger_config: Optional[ApiTriggerConfig] = None
    response_config: Optional[ResponseNodeConfig] = None
    transformer_config: Optional[TransformerNodeConfig] = None
    guardrails_config: Optional[GuardrailsNodeConfig] = None
    knowledge_config: Optional[KnowledgeNodeConfig] = None
    files_config: Optional[FilesNodeConfig] = None

    # DEPRECATED — see NodeType.CONDITIONAL. Never populated after validation: the read-time
    # normalizer moves it into one of the three fields above and drops the key.
    conditional_config: Optional[ConditionalNodeConfig] = None

    @model_validator(mode='after')
    def validate_routing_node_has_config(self):
        """Reject a routing node whose config is missing.

        Without this, an unrecognised type or a dropped config field validates cleanly with all
        `*_config` fields None and only fails much later during graph construction — as an
        opaque 500 on run/deploy rather than a named error on save.
        """
        node_type = self.type.value if isinstance(self.type, NodeType) else self.type
        if node_type in ROUTING_NODE_TYPES:
            config_field = NODE_TYPE_TO_CONFIG_FIELD[node_type]
            if getattr(self, config_field, None) is None:
                raise ValueError(
                    f"node {self.id!r} has type {node_type!r} but no {config_field}"
                )
        return self


# ==================== Loop Configuration ====================

class LoopMode(str, Enum):
    """Loop execution modes"""
    FOR = "for"  # Fixed iteration count
    FOREACH = "foreach"  # Iterate over collection
    WHILE = "while"  # Condition-based loop


class LoopConfig(BaseModel):
    """Configuration for loop edges.

    Loop edges create cycles in the graph, allowing repeated execution of nodes.
    The loop state is managed automatically via special state fields.

    State fields created automatically:
    - {loop_id}_iteration: Current iteration index (0-based)
    - {loop_id}_item: Current item (FOREACH mode only)
    - {loop_id}_results: Accumulated results (if accumulate=True)
    - {loop_id}_completed: Whether loop has finished
    """
    loop_id: str = Field(..., description="Unique identifier for this loop (used for state field naming)")
    mode: LoopMode = Field(..., description="Loop mode: for, foreach, or while")

    # FOR mode configuration
    iterations: Optional[int] = Field(None, description="Number of iterations (FOR mode)")
    iterations_ref: Optional[str] = Field(None, description="Reference to state field for iterations, e.g., '{{input.count}}' (FOR mode)")

    # FOREACH mode configuration
    collection: Optional[str] = Field(None, description="Reference to collection/array, e.g., '{{node_1.items}}' (FOREACH mode)")
    parallel: bool = Field(False, description="Execute iterations in parallel using LangGraph Send API (FOREACH mode)")

    # WHILE mode configuration
    condition: Optional[str] = Field(None, description="Python expression that evaluates to boolean, e.g., 'state.get(\"score\", 0) < 80' (WHILE mode)")

    # Common configuration
    max_iterations: int = Field(100, description="Safety limit to prevent infinite loops")

    # RETIRED as authoring fields. The body is declared by its members — each body node carries
    # `parent_id = <this loop's node id>` — and where it starts and ends is derived from that plus
    # the edges (see services/workflow_containers.py). Both remain OPTIONAL and readable because
    # editing clients still write them during the rollout, and because a document may hold one
    # migrated loop and one unmigrated one at the same time.
    #
    # Deriving them is not a tidier spelling of the same thing. `body_end` is a single id, so a
    # body containing an `if_else` had one tail per branch and only one of them could cycle back;
    # the rest silently left the loop. Membership expresses every tail.
    body_target: Optional[str] = Field(None, description="DEPRECATED — first node in loop body. Declare membership with `parent_id` on the body nodes instead.")
    body_end: Optional[str] = Field(None, description="DEPRECATED — last node in loop body. Derived from membership; a body may now have several tails.")
    exit_target: str = Field(default="__end__", description="Target node when loop completes. Defaults to '__end__' (workflow termination) if not specified")
    accumulate: bool = Field(True, description="Whether to accumulate results from each iteration")
    accumulate_from: Optional[str] = Field(None, description="Reference to value to accumulate, e.g., '{{loop_body.result}}'. If not set, the output of the body's last node is accumulated.")

    @field_validator('exit_target', mode='before')
    @classmethod
    def normalize_exit_target(cls, v):
        """Normalize exit_target: empty string or None becomes '__end__'"""
        if v is None or v == "":
            return "__end__"
        return v

    @model_validator(mode='after')
    def validate_mode_config(self):
        """Validate that required fields are present for each mode"""
        if self.mode == LoopMode.FOR:
            if self.iterations is None and self.iterations_ref is None:
                raise ValueError("FOR mode requires 'iterations' or 'iterations_ref'")
        elif self.mode == LoopMode.FOREACH:
            if self.collection is None:
                raise ValueError("FOREACH mode requires 'collection'")
        elif self.mode == LoopMode.WHILE:
            if self.condition is None:
                raise ValueError("WHILE mode requires 'condition'")
        return self


class SubWorkflowNodeConfig(BaseModel):
    """Configuration for a `workflow` node — run another workflow of the same organization.

    It changes what "which run is executing" means: a run becomes a TREE, with its own depth, its
    own cycle question and its own execution history. No `tool` node touches any of that, which is
    why this is a type rather than an integration.

    Three rules are non-negotiable and each has a reason that has already cost somebody money
    somewhere:

    - The call chain is INHERITED across every hop and never reset. A → B → A otherwise burns
      resources until a timeout, and the timeout is per-run, so a cycle produces one dying run per
      level rather than one failure.
    - The parent pins the child's DEPLOYED version. Reading the child's draft would mean editing a
      workflow silently changes every parent that calls it, and deployment immutability would mean
      nothing.
    - The child must belong to the same organization, checked against the RUN's organization and
      not against anything in this config.
    """
    workflow_id: str = Field(..., description="Id of the workflow to run. Same organization only.")
    input_mapping: Dict[str, Any] = Field(
        default_factory=dict,
        description="Maps values into the child's declared input parameters, e.g. {{nodeId.field}}",
    )
    # Deliberately low. Depth is a design smell long before it is a limit: a workflow that needs
    # five levels of nesting is usually one that wants a loop.
    max_depth: int = Field(
        default=5, ge=1, le=10, description="How deep a chain of sub-workflows may go"
    )
    timeout_seconds: int = Field(
        default=600, ge=1, le=3600, description="How long to wait for the child run"
    )


class TriggerNodeConfig(BaseModel):
    """Shared configuration for every trigger — the ways a run can begin.

    A trigger does NOT declare its own payload schema. It MAPS its event into the workflow's
    already-declared input parameters, using the same `input_mapping` shape every other node uses.

    That is the load-bearing decision of the whole category. `set_workflow_input_parameters` is the
    contract consumed by Projects, the MCP server, deployments and the sub-workflow node; giving
    each trigger its own schema would fragment all four, and a workflow's answer to "what do you
    need?" would depend on how you happened to arrive. It also buys a clean symmetry: input
    parameters are the way in, `response` is the way out, and triggers and callers are both just
    ways of arriving.

    The event is exposed to the mapping under `event`, so `{{event.body.email}}` reads the incoming
    payload while `{{someNode.field}}` keeps meaning what it always did.
    """
    input_mapping: Dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Maps this trigger's event onto the workflow's declared input parameters. "
            "Reference the event with {{event.<path>}}."
        ),
    )
    enabled: bool = Field(
        default=True,
        description="Whether this trigger may start a run. A disabled trigger stays on the canvas.",
    )


class ScheduleTriggerConfig(TriggerNodeConfig):
    """A run started by the clock.

    The node carries the SPECIFICATION; `workflow_schedules` keeps the registration and every piece
    of runtime state (next_run_at, last_run_at, total_runs, …). That split is deliberate: runtime
    state must survive an edit to the specification, and a workflow document is not where a
    counter belongs.
    """
    schedule_type: Literal["interval", "cron"] = Field(
        default="interval", description="Fixed spacing, or a cron expression"
    )
    interval_seconds: Optional[int] = Field(
        None, ge=60, description="Seconds between runs (interval type). Minimum 60."
    )
    cron_expression: Optional[str] = Field(
        None, description="Standard 5-field cron expression (cron type)"
    )
    timezone: str = Field(default="UTC", description="Timezone the cron expression is read in")

    @model_validator(mode='after')
    def validate_schedule(self):
        if self.schedule_type == "interval" and not self.interval_seconds:
            raise ValueError("schedule trigger of type 'interval' requires 'interval_seconds'")
        if self.schedule_type == "cron" and not self.cron_expression:
            raise ValueError("schedule trigger of type 'cron' requires 'cron_expression'")
        return self


class WebhookTriggerConfig(TriggerNodeConfig):
    """A run started by an inbound HTTP call.

    New PUBLIC, UNAUTHENTICATED ingress, so nothing here is optional by accident. The URL token and
    the signing secret are minted server-side at deploy and are NOT part of this config: a secret
    that lives in the workflow document is readable by every collaborator, survives in edit history,
    and leaves in every export.
    """
    # Which signature scheme the sender uses. `none` is accepted because some senders cannot sign,
    # but it means the URL token is the ONLY thing standing between the internet and a run.
    verification: Literal["hmac_sha256", "none"] = Field(
        default="hmac_sha256", description="How the caller's signature is verified"
    )
    signature_header: str = Field(
        default="X-Signature", description="Header carrying the signature"
    )
    max_body_bytes: int = Field(
        default=1_048_576, ge=1024, le=10_485_760,
        description="Reject a larger body outright rather than truncating it",
    )
    allowed_methods: List[Literal["POST", "PUT", "PATCH"]] = Field(
        default_factory=lambda: ["POST"],
        description="Methods that may start a run. GET is never allowed — a run is not idempotent.",
    )


class ManualTriggerConfig(TriggerNodeConfig):
    """A run started by a person, from the builder or an API key.

    Replaces the virtual `__start__` as the canvas's entry point. It carries no configuration of
    its own beyond the shared mapping — the point is that "where does a run begin" becomes one
    concept with one representation instead of a node type and a special-cased string.
    """


class ApiTriggerConfig(TriggerNodeConfig):
    """A run started by a direct call to the deployment's endpoint.

    Named with the `_trigger` suffix like every other, which is what keeps it from colliding with
    the outbound `api` node while meaning the opposite direction.

    Its presence does NOT currently gate callability: every deployed workflow is callable today, and
    making this node the thing that grants it would break every existing deployment until one was
    minted for each. So it documents and maps the entry point rather than authorising it.
    """


class EvaluationCriterion(BaseModel):
    """One named thing an `evaluator` scores."""
    name: str = Field(..., description="Identifier used in references, e.g. 'accuracy'")
    description: str = Field(..., description="What a high score means for this criterion")
    weight: float = Field(default=1.0, gt=0, description="Relative weight in the overall score")


class EvaluatorNodeConfig(BaseModel):
    """Configuration for an `evaluator` — scores a value against named criteria.

    It is the only node whose output TYPE is known before the run: numbers, one per named
    criterion. That is what makes it worth a type rather than an `llm` node with a structured
    output schema, which is how the generate/evaluate/revise loop is hand-built today — the
    schema, the parsing and the failure handling get rewritten in every workflow that wants it.

    Knowing the shape in advance is what lets the two control-flow nodes consume it directly:
    `if_else` compares `{{nodeId.scores.accuracy}}` against a number, and a `loop` runs
    `while` on the same reference. Neither can be written against a free-form LLM answer.
    """
    source: str = Field(..., description="What to score, as a {{nodeId.path}} reference")
    criteria: List[EvaluationCriterion] = Field(
        ..., min_length=1, description="The named criteria to score against"
    )
    llm: LLMConfig = Field(..., description="Model that performs the scoring")

    # Fixed rather than configurable. A comparison written against one node (`score >= 7`) would
    # silently change meaning if another node scored out of 100, and the author would have no way
    # to see it from the branch.
    scale_max: int = Field(default=10, ge=2, le=100, description="Top of the score range")
    reference_material: Optional[str] = Field(
        None,
        description="Optional {{nodeId.path}} the value should be judged against, e.g. the source text",
    )


class WaitNodeConfig(BaseModel):
    """Configuration for a `wait` — pause before continuing.

    Held INLINE, so the run stays alive for the duration. That bounds it: `DEFAULT_WORKFLOW_TIMEOUT`
    is 3600s (workflow_executor_service.py), and a wait that can consume the entire budget would
    turn a mis-typed number into a run that dies at the timeout with no output and full cost.

    A genuinely long pause — hours, days — must not hold a run at all; it belongs on the
    interrupt/resume path, which suspends the run and releases its resources. That path needs
    something to schedule the wake-up, which does not exist today, so it is deliberately NOT
    offered here rather than approximated with a long sleep.
    """
    seconds: float = Field(
        ..., gt=0, le=300,
        description=(
            "How long to pause, up to 300s. Longer pauses need a suspended run, which is not "
            "supported yet — poll with a loop instead."
        ),
    )
    reason: Optional[str] = Field(
        None, description="Why this pause exists, e.g. 'provider rate limit'"
    )


class MemoryOperation(str, Enum):
    """What a `memory` node does to the store."""
    GET = "get"
    SET = "set"
    DELETE = "delete"
    # Atomic test-and-set. The reason the type exists: "have I already processed this?" is only a
    # correct question if asking it and claiming it are one operation.
    CLAIM = "claim"


class MemoryScope(str, Enum):
    """How widely a memory entry is shared."""
    WORKFLOW = "workflow"  # visible to every run of this workflow
    ORGANIZATION = "organization"  # visible to every workflow in the organization


class MemoryNodeConfig(BaseModel):
    """Configuration for a `memory` node — state that outlives the run.

    Every other node is a function of this run's state: state in, state out, and the state dict is
    the run's entire world. A memory node is the first whose output can depend on a PREVIOUS run,
    which is what makes it a node type rather than a tool — the workflow stops being a function of
    its input, and that is a property of the graph worth seeing on the canvas.

    Isolation is app-layer only here, as everywhere: there is no row-level security and the
    application connects as superuser. Every query is therefore scoped by organization id taken
    from the run, never from configuration — a key is author-controlled input and must not be able
    to select which tenant's row is read.
    """
    operation: MemoryOperation = Field(..., description="get / set / delete / claim")
    key: str = Field(
        ..., max_length=512,
        description="Entry key. Supports {{nodeId.path}} references, e.g. 'seen:{{item.id}}'",
    )
    scope: MemoryScope = Field(
        default=MemoryScope.WORKFLOW,
        description="workflow = this workflow's runs; organization = every workflow in the org",
    )
    value: Optional[Any] = Field(
        None, description="Value to store (set). Supports {{nodeId.path}} references"
    )
    ttl_seconds: Optional[int] = Field(
        None, ge=1, description="Expire the entry after this long. Kept forever if unset"
    )

    @model_validator(mode='after')
    def validate_operation_inputs(self):
        if self.operation == MemoryOperation.SET and self.value is None:
            raise ValueError("memory node with operation='set' requires 'value'")
        return self


class NoteNodeConfig(BaseModel):
    """Configuration for a `note` — a canvas annotation that never runs.

    It is the only node type whose absence from execution is the point. A note saying "don't touch
    this branch, a customer integration depends on it" is intent that exists nowhere else in the
    system: not in the graph, not in the code, not in git. That is precisely the context the
    composer should read before rearranging something, which is why a note is excluded from the
    topology but NOT from the model's view of the workflow.
    """
    text: str = Field(
        default="",
        max_length=4000,
        description="The annotation. Free prose; not resolved, not templated, never executed.",
    )
    # Grouping colour only. Deliberately not an enum: the canvas owns its palette, and pinning a
    # closed set here would mean a backend release to add a shade.
    color: Optional[str] = Field(None, description="Canvas colour hint, e.g. '#f5a623'")


class ResponseNodeConfig(BaseModel):
    """Configuration for a `response` — the workflow's declared OUTPUT contract.

    We have had an input contract since `set_workflow_input_parameters` and no output contract at
    all: a deployment declares `input` and nothing about what comes back. That gap is felt hardest
    where a workflow IS an external API — a project's runtime and the MCP server both publish
    workflows to callers who have no way to learn the response shape.

    Symmetry is the point: input parameters are the way in, this is the way out, and a trigger and
    a caller are both just ways of arriving.
    """
    status_code: int = Field(
        default=200, ge=100, le=599, description="HTTP status for callers that speak HTTP"
    )
    headers: Dict[str, str] = Field(
        default_factory=dict,
        description="Response headers. Values support {{nodeId.path}} references",
    )
    body: Dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "The response body, as a mapping of names to {{nodeId.path}} references or literals. "
            "Resolved against run state when the node executes."
        ),
    )
    # A run that reaches END without passing through a response node keeps returning what it
    # always returned — the whole final state. Declaring the shape is opt-in, so adding this node
    # type cannot change what any existing deployment returns.
    passthrough_state: bool = Field(
        default=False,
        description="Also include the full run state alongside the declared body",
    )


# ==================== Edge Definitions ====================

class ConditionBranch(BaseModel):
    """Branch definition for conditional routing"""
    name: str = Field(..., description="Branch name")
    condition: str = Field(..., description="Python expression that evaluates to boolean")
    target: str = Field(..., description="Target node if condition is true")


class ConditionDefinition(BaseModel):
    """Condition definition for conditional edges.

    Supports four condition types:
    - expression: Python expression that returns target node name
    - llm: LLM-based decision making
    - function: Predefined routing function
    - loop: Loop control with FOR/FOREACH/WHILE modes
    """
    type: Literal["expression", "llm", "function", "loop"] = Field(..., description="Type of condition")
    expression: Optional[str] = Field(None, description="Python expression (returns node name)")
    llm: Optional[LLMConfig] = Field(None, description="LLM for decision")
    prompt_template: Optional[str] = Field(None, description="Prompt template for LLM")
    function_name: Optional[str] = Field(None, description="Name of predefined routing function")
    branches: Optional[List[ConditionBranch]] = Field(None, description="Multiple branches with conditions (for expression type)")
    default: Optional[str] = Field(None, description="Default target if no branch matches")

    # Loop configuration
    loop_config: Optional[LoopConfig] = Field(None, description="Loop configuration (for loop type)")

    @model_validator(mode='after')
    def validate_loop_config(self):
        """Validate that loop_config is present when type is loop"""
        if self.type == "loop" and self.loop_config is None:
            raise ValueError("loop type requires 'loop_config'")
        return self


class EdgeDefinition(BaseModel):
    """Edge definition"""
    source: str = Field(..., description="Source node ID (or '__start__')")
    target: Optional[str] = Field(None, description="Target node ID. Note: '__end__' edges are optional - nodes without outgoing edges auto-terminate.")
    condition: Optional[ConditionDefinition] = Field(None, description="Condition for routing (if conditional)")
    route_map: Optional[Dict[str, str]] = Field(None, description="Mapping of condition results to target nodes")


# ==================== Workflow Configuration ====================

class WorkflowMetadata(BaseModel):
    """Workflow metadata"""
    name: str = Field(..., description="Workflow name")
    description: Optional[str] = Field(None, description="Workflow description")
    version: str = Field("1.0", description="Workflow version")
    author: Optional[str] = Field(None, description="Workflow author")
    tags: List[str] = Field(default_factory=list, description="Tags for categorization")


class WorkflowConfig(BaseModel):
    """Global workflow configuration"""
    default_llm: Optional[LLMConfig] = Field(None, description="Default LLM for nodes")
    default_tools: List[ToolDefinition] = Field(default_factory=list, description="Default tools available")
    recursion_limit: int = Field(500, description="Maximum recursion depth for workflow execution. Each node transition counts as 1. Default 500 supports loops with ~100 iterations.")
    enable_checkpointing: bool = Field(default=True, description="State persistence (always enabled, value ignored)")
    checkpointer_type: str = Field(default="postgres", description="Checkpointer type (always postgres, value ignored)")
    stream_mode: str = Field(default="updates", description="Stream mode (always updates, value ignored)")
    enable_subgraph_streaming: bool = Field(default=True, description="Subgraph streaming (always enabled, value ignored)")

    @field_validator('enable_checkpointing', mode='before')
    @classmethod
    def force_checkpointing(cls, v):
        """Always return True regardless of input"""
        return True

    @field_validator('checkpointer_type', mode='before')
    @classmethod
    def force_postgres(cls, v):
        """Always return postgres regardless of input"""
        return "postgres"

    @field_validator('stream_mode', mode='before')
    @classmethod
    def force_updates(cls, v):
        """Always return updates regardless of input"""
        return "updates"

    @field_validator('enable_subgraph_streaming', mode='before')
    @classmethod
    def force_subgraph_streaming(cls, v):
        """Always return True regardless of input"""
        return True


# ==================== Canvas / Visual ====================

class Position(BaseModel):
    """A canvas coordinate in pixels. Purely visual; never read during execution."""
    x: int = Field(..., description="X coordinate")
    y: int = Field(..., description="Y coordinate")


# ==================== Workflow Definition ====================

class WorkflowDefinition(BaseModel):
    """Complete workflow definition.

    Note: end_points field was removed (deprecated).
    Terminal nodes are auto-detected as nodes without outgoing edges.
    """
    model_config = ConfigDict(extra='ignore')  # Ignore deprecated fields like end_points

    metadata: WorkflowMetadata = Field(..., description="Workflow metadata")
    config: WorkflowConfig = Field(default_factory=WorkflowConfig, description="Workflow configuration")
    state_schema: StateSchema = Field(..., description="State schema definition")
    nodes: List[NodeDefinition] = Field(..., description="Node definitions")
    edges: List[EdgeDefinition] = Field(..., description="Edge definitions")
    entry_point: str = Field("__start__", description="Entry point node ID")
    start_position: Optional[Position] = Field(
        None,
        description=(
            "Canvas position of the virtual __start__ node. None on older or "
            "never-dragged workflows (the frontend derives a default). Purely "
            "visual — never read during execution."
        ),
    )


# ==================== Execution Request ====================

class ExecutionConfig(BaseModel):
    """Execution-specific configuration"""
    thread_id: Optional[str] = Field(None, description="Thread ID for stateful execution")
    recursion_limit: Optional[int] = Field(None, description="Override recursion limit")
    checkpoint_id: Optional[str] = Field(None, description="Resume from checkpoint")


class WorkflowExecutionRequest(BaseModel):
    """Request model for workflow execution"""
    workflow: WorkflowDefinition = Field(..., description="Workflow definition")
    input: Dict[str, Any] = Field(..., description="Initial state values")
    config: Optional[ExecutionConfig] = Field(default_factory=ExecutionConfig, description="Execution configuration")
    stream: bool = Field(default=True, description="Streaming (always enabled, value ignored)")

    @field_validator('stream', mode='before')
    @classmethod
    def force_streaming(cls, v):
        """Always return True regardless of input"""
        return True


# ==================== Response Models ====================

class WorkflowExecutionResponse(BaseModel):
    """Response model for non-streaming workflow execution"""
    success: bool = Field(..., description="Execution success")
    final_state: Dict[str, Any] = Field(..., description="Final state")
    run_id: Optional[str] = Field(None, description="Unique execution run ID (generated by LangGraph)")
    thread_id: Optional[str] = Field(None, description="Thread ID for conversation persistence")
    steps_executed: int = Field(..., description="Number of steps executed")
    error: Optional[str] = Field(None, description="Error message if failed")
