"""
Workflows API Endpoints

Dynamic LangGraph workflow execution endpoints with Redis-based event streaming.
Also includes CRUD endpoints for saving/managing workflows in the database.
"""
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Query, Request
from fastapi.responses import StreamingResponse, Response
from typing import AsyncGenerator, Dict, Any, Optional, List, get_args
import logging
import json
import uuid
import asyncio
import copy
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, or_, and_, Text
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.attributes import flag_modified
from langchain_core.messages import HumanMessage, SystemMessage

from ..core.auth import organization_admin_required, AuthResult
from ..services.workflow_compile import (
    WorkflowNotRunnable,
    load_runnable_definition,
    load_runnable_entry,
)
from ..services.workflow_run_service import get_run_by_run_id
from ..core.database import get_db, engine, async_session_maker
from ..models.workflow import Workflow
from ..models.workflow_deployment import WorkflowDeployment
from ..models.mcp_publishing import McpInvocation, McpWorkflowTool
from ..models.chat import Chat
from ..models.workflow_schemas import (
    WorkflowExecutionRequest,
    WorkflowExecutionResponse,
    WorkflowDefinition,
    WorkflowMetadata,
    WorkflowConfig,
    NodeDefinition,
    NodeType,
    EdgeDefinition,
    StateSchema,
    StateField,
    StateFieldType,
    ReducerType,
    LLMConfig,
    LLMNodeConfig,
    AgentNodeConfig,
    GuardrailsAction,
    KnowledgeOutputFormat,
    ComparisonOperator,
    UNARY_OPERATORS,
    GuardrailsNodeConfig,
    KnowledgeNodeConfig,
    MemoryNodeConfig,
    ScheduleTriggerConfig,
    WebhookTriggerConfig,
)
from ..models.workflow_builder_details import WorkflowBuilderDetail
from ..models.integration import IntegrationCatalog
from ..services.workflow_engine import WorkflowBuilder
import os
from pathlib import Path
from ..services.workflow_executor_service import (
    execute_workflow_in_background,
    resume_workflow_in_background
)
from ..services.redis_event_service import get_redis_service
from ..services.run_authorization import assert_run_in_org, assert_thread_in_org
from ..tools import create_tools_from_db_list
from ..services.credential_resolution_service import get_credential_for_integration
from ..services.model_resolution_service import resolve_model_name
from ..services.composer.composer_tools import _sanitize_node_configs
from ..services.usage_gate import consume_sync_exec
from ..services.mcp.deployment_sync import (
    lock_mcp_publication_scope,
    transition_workflow_publications,
)
from ..core.limit_errors import LimitExceeded
from ..core.db_errors import postgres_sqlstate
from ..core.redis_client import redis_client
from langchain.chat_models import init_chat_model

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/workflows", tags=["Workflows"])


def _snapshot_png(value):
    """Only local PNG previews can be persisted and rendered on other members' devices."""
    if not value:
        return None
    import base64
    prefix = "data:image/png;base64,"
    if not isinstance(value, str) or len(value) > 4_194_304 or not value.startswith(prefix):
        raise HTTPException(422, "Expected a PNG snapshot of at most 3 MiB")
    try:
        image = base64.b64decode(value[len(prefix):], validate=True)
        if not image.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError
    except ValueError:
        raise HTTPException(422, "Invalid PNG snapshot") from None
    return value



def _raise_if_mcp_publication_busy(error: BaseException) -> None:
    if postgres_sqlstate(error) in {"55P03", "57014"}:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "PUBLICATION_BUSY",
                "message": "MCP publishing is busy; retry the operation",
                "retryable": True,
            },
        ) from error

# ==================== Node Default Schemas ====================
# These schemas define the default configuration for each node type in the workflow builder

# Human labels for the branch operators. Cosmetic only — the LIST of operators is derived from
# ComparisonOperator below, so an operator added to the Literal without a label here still
# reaches the dropdown (titleized) instead of silently vanishing from it.
_CONDITION_OPERATOR_LABELS = {
    "equals": "Equals",
    "not_equals": "Not Equals",
    "contains": "Contains",
    "not_contains": "Not Contains",
    "greater_than": "Greater Than",
    "less_than": "Less Than",
    "greater_than_or_equal": ">=",
    "less_than_or_equal": "<=",
    "starts_with": "Starts With",
    "ends_with": "Ends With",
    "is_empty": "Is Empty",
    "is_not_empty": "Is Not Empty",
    "matches_regex": "Matches Regex",
    "is_true": "Is True",
    "is_false": "Is False",
}

# Operator dropdown for if_else branches, DERIVED from the model's own Literal rather than
# restated. The two lists were maintained by hand and drifted: the palette advertised five
# operators ExpressionBranch rejected, so choosing one of them made the save return HTTP 500.
# Deriving makes that class of drift unrepresentable.
CONDITION_OPERATORS = [
    {
        "value": operator,
        "label": _CONDITION_OPERATOR_LABELS.get(operator, operator.replace("_", " ").title()),
        # Unary operators compare against nothing; the config panel should hide the value input
        # rather than collect a value the evaluator ignores.
        "unary": operator in UNARY_OPERATORS,
    }
    for operator in get_args(ComparisonOperator)
]

# Loop palette pieces, shared by the `loop` entry and the deprecated `conditional` entry's
# nested loop branch. Defined once so the two shapes served during the migration window cannot
# disagree about what a loop config looks like. Inlined back into `loop` when `conditional` goes.
_LOOP_DEFAULT_CONFIG = {
    "loop_id": "",
    "mode": "for",
    "iterations": 5,
    "iterations_ref": None,
    "collection": None,
    "parallel": False,
    "condition": None,
    "max_iterations": 100,
    # body_target / body_end are NOT in the default palette any more: a new loop declares its body
    # through `parent_id` on the body nodes. They remain readable on stored configs (see
    # _LOOP_CONFIG_FIELDS) so a canvas that has not shipped the change can still open one.
    "exit_target": "",
    "accumulate": True,
    "accumulate_from": None
}

_CONTAINER_MEMBERSHIP = {
    "declared_by": "parent_id",
    "description": "A node belongs to a container when its parent_id is the container's node id.",
    "derived_edges": "The edge into the body and the edge back out are derived from membership and must not be authored.",
    "child_coordinates": "relative_to_container"
}

_LOOP_MODES = [
    {
        "value": "for",
        "label": "FOR Loop",
        "description": "Fixed number of iterations",
        "required_fields": ["iterations or iterations_ref"]
    },
    {
        "value": "foreach",
        "label": "FOREACH Loop",
        "description": "Iterate over collection/array",
        "required_fields": ["collection"],
        "optional_fields": ["parallel"]
    },
    {
        "value": "while",
        "label": "WHILE Loop",
        "description": "Continue while condition is true",
        "required_fields": ["condition"]
    }
]

_LOOP_CONFIG_FIELDS = {
    "loop_id": {
        "type": "string",
        "required": True,
        "description": "Unique identifier for this loop (used for state field naming)"
    },
    "mode": {
        "type": "enum",
        "required": True,
        "options": ["for", "foreach", "while"],
        "description": "Loop execution mode"
    },
    "iterations": {
        "type": "integer",
        "required": False,
        "for_mode": "for",
        "description": "Fixed number of iterations (FOR mode)"
    },
    "iterations_ref": {
        "type": "reference",
        "required": False,
        "for_mode": "for",
        "description": "Reference to state field for dynamic iterations, e.g., '{{input.count}}'"
    },
    "collection": {
        "type": "reference",
        "required": False,
        "for_mode": "foreach",
        "description": "Reference to collection/array to iterate, e.g., '{{node_1.items}}'"
    },
    "parallel": {
        "type": "boolean",
        "required": False,
        "default": False,
        "for_mode": "foreach",
        "description": "Execute iterations in parallel (FOREACH mode only)"
    },
    "condition": {
        "type": "expression",
        "required": False,
        "for_mode": "while",
        "description": "Python expression that evaluates to boolean, e.g., 'state.get(\"score\", 0) < 80'"
    },
    "max_iterations": {
        "type": "integer",
        "required": True,
        "default": 100,
        "description": "Safety limit to prevent infinite loops"
    },
    "body_target": {
        "type": "node_id",
        "required": False,
        "deprecated": True,
        "description": "DEPRECATED - declare the body with parent_id on the body nodes instead. Still read on stored configs."
    },
    "body_end": {
        "type": "node_id",
        "required": False,
        "deprecated": True,
        "default": None,
        "description": "DEPRECATED - the body's last node is derived from membership, and a branching body has one per branch."
    },
    "exit_target": {
        "type": "node_id",
        "required": True,
        "description": "Target node when loop completes"
    },
    "accumulate": {
        "type": "boolean",
        "required": False,
        "default": True,
        "description": "Whether to accumulate results from each iteration into {loop_id}_results"
    },
    "accumulate_from": {
        "type": "reference",
        "required": False,
        "description": "Reference to value to accumulate, e.g., '{{loop_body.result}}'. If not set, the output of the body's last node is accumulated. Required when the body branches, because there is then no single last node."
    }
}

_LOOP_STATE_FIELDS_CREATED = [
    "{loop_id}_iteration - Current iteration index (0-based)",
    "{loop_id}_initialized - Whether loop has been initialized (internal)",
    "{loop_id}_completed - Whether loop has finished",
    "{loop_id}_results - Accumulated results (if accumulate=true)",
    "{loop_id}_item - Current item (FOREACH only)",
    "{loop_id}_index - Current index (FOREACH only)",
    "{loop_id}_collection_size - Collection size (FOREACH only)"
]

# Both routing nodes publish their decision the same way, and the graph builder attaches the
# LangGraph conditional edges that act on it. Referencing it is optional — the run already
# followed the branch — but a downstream node can read which way it went.
_ROUTING_OUTPUT_SCHEMA = {
    "type": "object",
    "description": "Routing decision stored under node ID. The graph follows it automatically.",
    "properties": {
        "matched_target": {
            "type": "string",
            "description": "ID of the node this run routed to"
        }
    }
}

def _choices(model: type, field: str) -> List[str]:
    """The values a field actually accepts, read off the validator that enforces them.

    A select shipped without options is unrenderable — a builder can only offer the current value,
    so a webhook could never be switched to unsigned and a schedule could never become a cron. But
    listing them by hand is how the list silently drifts from the validator: the builder ends up
    offering a value the API rejects, or hiding one it accepts, and nothing fails on either side.

    Both shapes in use here are handled — an `Enum` subclass and a bare `Literal` — plus `Optional`
    around either.
    """
    import enum
    import typing

    annotation = model.model_fields[field].annotation
    if typing.get_origin(annotation) is typing.Union:
        annotation = next(
            (arg for arg in typing.get_args(annotation) if arg is not type(None)), annotation
        )
    if isinstance(annotation, type) and issubclass(annotation, enum.Enum):
        return [member.value for member in annotation]
    return [arg for arg in typing.get_args(annotation) if isinstance(arg, str)]


NODE_DEFAULT_SCHEMAS = {
    "llm": {
        "label": "LLM",
        "description": "Call LLM for text generation",
        "default_schema": {
            "nodeType": "llm",
            "llm_config": {
                "llm": {
                    "integration_name": "",
                    "provider_id": "",
                    "model_id": None,
                },
                "system_prompt": "You are a helpful assistant.",
                "user_prompt": None,
                "structured_output_schema": None
            }
        },
        "output_schema": {
            "type": "dynamic",
            "description": "LLM response stored under node ID. String by default, or object if structured_output_schema is set.",
            "default_type": "string"
        },
        "reference_syntax": "{{nodeId}} or {{nodeId.field}}"
    },
    "agent": {
        "label": "Agent",
        "description": "LLM with tools (agentic loop)",
        "default_schema": {
            "nodeType": "agent",
            "agent_config": {
                "llm": {
                    "integration_name": "",
                    "provider_id": "",
                    "model_id": None,
                },
                "tools": [],
                "system_prompt": "You are a helpful agent. Use {{nodeId.field}} to reference previous outputs.",
                "user_prompt": None,
                "max_iterations": 10
            }
        },
        "output_schema": {
            "type": "string",
            "description": "Final agent response stored under node ID"
        },
        "reference_syntax": "{{nodeId}}"
    },
    "tool": {
        "label": "Tool",
        "description": "Execute external tool/API action",
        "default_schema": {
            "nodeType": "tool",
            "tool_config": {
                "tool": {
                    "integration_name": "",
                    "service_name": "",
                    "credential_id": None
                },
                "input_mapping": {}
            }
        },
        "output_schema": {
            "type": "dynamic",
            "description": "Output stored under node ID. Schema depends on selected action."
        },
        "reference_syntax": "{{nodeId}} or {{nodeId.field}}"
    },
    "function": {
        "label": "Function",
        "description": "Execute predefined function",
        "default_schema": {
            "nodeType": "function",
            "function_config": {
                "function_name": "",
                "input_mapping": {},
                "parameters": {}
            }
        },
        "output_schema": {
            "type": "dynamic",
            "description": "Output stored under node ID. Schema depends on selected function."
        },
        "reference_syntax": "{{nodeId}} or {{nodeId.field}}"
    },
    "transformer": {
        "label": "Transformer",
        "description": "Transform data with chainable operations",
        "default_schema": {
            "nodeType": "transformer",
            "transformer_config": {
                "source": "",
                "operations": []
            }
        },
        "output_schema": {
            "type": "dynamic",
            "description": "Transformed data stored under node ID"
        },
        "reference_syntax": "{{nodeId}}"
    },
    # Triggers — a category, not just four more types. Every name ends in `_trigger`, which is what
    # keeps the inbound api trigger from colliding with the outbound `api` node while meaning the
    # opposite direction, and lets a palette group them without a hand-kept list.
    "workflow": {
        "label": "Sub-workflow",
        "description": "Run another workflow of this organization as a single step",
        "default_schema": {
            "nodeType": "workflow",
            "sub_workflow_config": {
                "workflow_id": None, "input_mapping": {}, "max_depth": 5,
                "timeout_seconds": 600,
            }
        },
        "field_specs": {
            "workflow_id": {"input": "workflow_picker", "value_type": "string",
                            "requires": "live_deployment"},
            "input_mapping": {"input": "key_value", "value_type": "object", "templatable": True},
            "max_depth": {"input": "text", "value_type": "integer", "default": 5, "max": 10},
            "timeout_seconds": {"input": "text", "value_type": "integer", "default": 600},
        },
        # The picker must offer only DEPLOYED workflows: the child runs its live deployment, so an
        # undeployed one is selectable but unrunnable, and the failure surfaces mid-run.
        "constraint_note": "Only workflows with a live deployment can be called.",
        "output_schema": {
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "output": {"type": "any"},
                "run_id": {"type": "string"},
            }
        },
        "reference_syntax": "{{nodeId.output}}"
    },
    "manual_trigger": {
        "label": "Manual",
        "category": "trigger",
        "description": "Start a run by hand — from the builder or an API key",
        "default_schema": {
            "nodeType": "manual_trigger",
            "manual_trigger_config": {"input_mapping": {}, "enabled": True}
        },
        "field_specs": {
            "input_mapping": {"input": "key_value", "value_type": "object", "templatable": True},
            "enabled": {"input": "toggle", "value_type": "boolean", "default": True},
        },
        "is_entry_point": True,
    },
    "schedule_trigger": {
        "label": "Schedule",
        "category": "trigger",
        "description": "Start a run on a timer — every N seconds, or on a cron expression",
        "default_schema": {
            "nodeType": "schedule_trigger",
            "schedule_trigger_config": {
                "input_mapping": {}, "enabled": True, "schedule_type": "interval",
                "interval_seconds": 3600, "cron_expression": None, "timezone": "UTC",
            }
        },
        "field_specs": {
            "schedule_type": {"input": "select", "value_type": "string", "default": "interval",
                              "options": _choices(ScheduleTriggerConfig, "schedule_type")},
            "interval_seconds": {"input": "text", "value_type": "integer", "min": 60,
                                 "default": 3600},
            "cron_expression": {"input": "text", "value_type": "string"},
            "timezone": {"input": "timezone", "value_type": "string", "default": "UTC"},
            "input_mapping": {"input": "key_value", "value_type": "object", "templatable": True},
            "enabled": {"input": "toggle", "value_type": "boolean", "default": True},
        },
        "schedule_types": [
            {"value": "interval", "label": "Every N seconds", "required_fields": ["interval_seconds"]},
            {"value": "cron", "label": "Cron expression", "required_fields": ["cron_expression"]},
        ],
        # The node carries the specification; the schedule row keeps next-run, last-status and the
        # counters. Said here so a panel does not try to render runtime state from the document.
        "runtime_state_note": "Next run, last status and counters live on the schedule, not here.",
        "is_entry_point": True,
    },
    "webhook_trigger": {
        "label": "Webhook",
        "category": "trigger",
        "description": "Start a run when something calls a URL we give you",
        "default_schema": {
            "nodeType": "webhook_trigger",
            "webhook_trigger_config": {
                "input_mapping": {}, "enabled": True, "verification": "hmac_sha256",
                "signature_header": "X-Signature", "max_body_bytes": 1048576,
                "allowed_methods": ["POST"],
            }
        },
        "field_specs": {
            "verification": {"input": "select", "value_type": "string", "default": "hmac_sha256",
                             "options": _choices(WebhookTriggerConfig, "verification")},
            "signature_header": {"input": "text", "value_type": "string", "default": "X-Signature"},
            "max_body_bytes": {"input": "text", "value_type": "integer", "default": 1048576},
            "allowed_methods": {"input": "multi_select", "value_type": "array",
                                "options": ["POST", "PUT", "PATCH"], "default": ["POST"]},
            "input_mapping": {"input": "key_value", "value_type": "object", "templatable": True},
            "enabled": {"input": "toggle", "value_type": "boolean", "default": True},
        },
        # The URL token and signing secret are minted server-side at deploy. A secret stored in the
        # workflow document is readable by every collaborator, survives in edit history and leaves
        # in every export — so the panel must show them, never store them.
        "secrets_note": "The URL and signing secret are issued on deploy and are not part of this config.",
        "is_entry_point": True,
    },
    "api_trigger": {
        "label": "API",
        "category": "trigger",
        "description": "Start a run by calling the deployment's endpoint directly",
        "default_schema": {
            "nodeType": "api_trigger",
            "api_trigger_config": {"input_mapping": {}, "enabled": True}
        },
        "field_specs": {
            "input_mapping": {"input": "key_value", "value_type": "object", "templatable": True},
            "enabled": {"input": "toggle", "value_type": "boolean", "default": True},
        },
        # Deliberately does NOT gate callability: every deployed workflow is already callable, and
        # making this the thing that grants it would break every existing deployment until one was
        # minted for each.
        "grants_callability": False,
        "is_entry_point": True,
    },
    "evaluator": {
        "label": "Evaluator",
        "description": "Score something against named criteria and get numbers back",
        "default_schema": {
            "nodeType": "evaluator",
            "evaluator_config": {
                "source": "",
                "criteria": [],
                "llm": {"integration_name": "", "provider_id": "", "model_id": None},
                "scale_max": 10,
                "reference_material": None,
            }
        },
        "field_specs": {
            "source": {"input": "text", "value_type": "string", "templatable": True},
            "criteria": {"input": "criteria_list", "value_type": "array",
                         "item_fields": ["name", "description", "weight"]},
            # Required by the config and read by the node, so an evaluator without one saves
            # cleanly and then fails at run time inside `initialize_llm`. It had no spec at all,
            # which left a metadata-driven inspector nothing to render the picker from — the node
            # was authorable and unconfigurable at the same time.
            "llm": {"input": "llm", "value_type": "object", "required": True},
            "scale_max": {"input": "text", "value_type": "integer", "default": 10,
                          "min": 2, "max": 100},
            "reference_material": {"input": "text", "value_type": "string", "templatable": True},
        },
        "output_schema": {
            "type": "object",
            "properties": {
                "scores": {"type": "object", "description": "One number per criterion name"},
                "overall": {"type": "number", "description": "Weighted average"},
                "reasoning": {"type": "string"},
            }
        },
        "reference_syntax": "{{nodeId.scores.<criterion>}} or {{nodeId.overall}}"
    },
    "wait": {
        "label": "Wait",
        "description": "Pause for a number of seconds before continuing",
        "default_schema": {"nodeType": "wait", "wait_config": {"seconds": 5, "reason": None}},
        "field_specs": {
            "seconds": {"input": "text", "value_type": "number", "default": 5, "min": 0.1,
                        "max": 300},
            "reason": {"input": "text", "value_type": "string"},
        },
        # Surfaced so the panel can say why the ceiling exists rather than just rejecting a number:
        # the run is held alive and charged for the whole pause.
        "constraint_note": "The run stays alive for the whole pause, so waits are capped at 300s.",
        "output_schema": {
            "type": "object",
            "properties": {"waited_seconds": {"type": "number"}, "reason": {"type": "string"}}
        },
        "reference_syntax": "{{nodeId.waited_seconds}}"
    },
    "memory": {
        "label": "Memory",
        "description": "Remember something across runs",
        "default_schema": {
            "nodeType": "memory",
            "memory_config": {
                "operation": "get",
                "key": "",
                "scope": "workflow",
                "value": None,
                "ttl_seconds": None,
            }
        },
        "field_specs": {
            "operation": {"input": "select", "value_type": "string", "default": "get",
                          "options": _choices(MemoryNodeConfig, "operation")},
            "key": {"input": "text", "value_type": "string", "templatable": True,
                    "max_length": 512},
            "scope": {"input": "select", "value_type": "string", "default": "workflow",
                      "options": _choices(MemoryNodeConfig, "scope")},
            "value": {"input": "textarea", "value_type": "any", "templatable": True},
            "ttl_seconds": {"input": "text", "value_type": "integer"},
        },
        "operations": [
            {"value": "get", "label": "Get", "required_fields": ["key"]},
            {"value": "set", "label": "Set", "required_fields": ["key", "value"]},
            {"value": "delete", "label": "Delete", "required_fields": ["key"]},
            {"value": "claim", "label": "Claim",
             "required_fields": ["key"],
             "description": "Take the key only if nobody has. The only operation that is atomic — "
                            "a get followed by a set lets two simultaneous runs both proceed."},
        ],
        "scopes": [
            {"value": "workflow", "label": "This workflow"},
            {"value": "organization", "label": "Whole organization"},
        ],
        "output_schema": {
            "type": "object",
            "properties": {
                "found": {"type": "boolean", "description": "get"},
                "value": {"type": "any"},
                "claimed": {"type": "boolean", "description": "claim — true only for the first run"},
                "times_seen": {"type": "integer", "description": "claim — how often the key was taken"},
            }
        },
        "reference_syntax": "{{nodeId.value}}, {{nodeId.found}} or {{nodeId.claimed}}"
    },
    "note": {
        "label": "Note",
        "description": "Pin a comment to the canvas. Never runs, connects to nothing",
        "default_schema": {
            "nodeType": "note",
            "note_config": {"text": "", "color": None}
        },
        "field_specs": {
            "text": {"input": "textarea", "value_type": "string", "max_length": 4000},
            "color": {"input": "color", "value_type": "string"},
        },
        # No ports and no output: the canvas must not offer connection handles, and nothing can
        # reference a note. Served rather than inferred so a renderer does not have to special-case
        # the type by name.
        "connectable": False,
        "executes": False,
        "output_schema": None,
    },
    "response": {
        "label": "Response",
        "description": "Declare what this workflow returns — status, headers and a named body",
        "default_schema": {
            "nodeType": "response",
            "response_config": {
                "status_code": 200,
                "headers": {},
                "body": {},
                "passthrough_state": False,
            }
        },
        "field_specs": {
            "status_code": {"input": "text", "value_type": "integer", "default": 200,
                            "min": 100, "max": 599},
            "headers": {"input": "key_value", "value_type": "object", "templatable": True},
            "body": {"input": "key_value", "value_type": "object", "templatable": True},
            "passthrough_state": {"input": "toggle", "value_type": "boolean", "default": False},
        },
        # It ends the run, so the canvas should not offer it an outgoing handle.
        "terminal": True,
        "output_schema": {
            "type": "object",
            "properties": {
                "status_code": {"type": "integer"},
                "headers": {"type": "object"},
                "body": {"type": "object"},
            }
        },
        "reference_syntax": "{{nodeId.body}} or {{nodeId.status_code}}"
    },
    # `guardrails` and `knowledge` were executable, authorable by the composer and described in the
    # model-facing knowledge file, but absent from this palette — so the two node types the canvas
    # could never offer were also the two nobody noticed were missing. Added when a registry test
    # started enumerating from NodeType instead of from each registry's own contents.
    "guardrails": {
        "label": "Guardrails",
        "description": "Validate data before it continues — JSON shape, patterns, PII, or grounding",
        "default_schema": {
            "nodeType": "guardrails",
            "guardrails_config": {
                "source": "",
                "on_failure": "block",
                "failure_route": None,
                "continue_on_partial_failure": False,
            }
        },
        "field_specs": {
            "source": {"input": "text", "value_type": "string", "templatable": True},
            "on_failure": {"input": "select", "value_type": "string", "default": "block",
                           "options": _choices(GuardrailsNodeConfig, "on_failure")},
            "failure_route": {"input": "node_picker", "value_type": "string"},
            "continue_on_partial_failure": {"input": "toggle", "value_type": "boolean", "default": False},
        },
        # Read off the GuardrailsAction enum rather than restated, so a new action cannot appear in
        # the validator and be missing from the panel that has to offer it.
        "failure_actions": [
            {"value": action.value, "label": action.value.title()} for action in GuardrailsAction
        ],
        # Each check is optional and independent; a node with none configured validates nothing,
        # which the config panel should discourage rather than the validator reject.
        "validations": [
            {"key": "json_validation", "label": "JSON schema", "description": "Validate the value against a JSON schema"},
            {"key": "regex_validation", "label": "Pattern", "description": "Require or forbid a regular expression"},
            {"key": "hallucination_check", "label": "Grounding", "description": "Check the answer against its source material"},
            {"key": "pii_detection", "label": "PII", "description": "Detect and optionally mask personal data"},
        ],
        "output_schema": {
            "type": "object",
            "description": "The validated value plus the verdict",
            "properties": {
                "valid": {"type": "boolean"},
                "data": {"type": "any", "description": "The value, transformed when on_failure=transform"},
                "violations": {"type": "array", "description": "One entry per failed check"},
            }
        },
        "reference_syntax": "{{nodeId.valid}} or {{nodeId.data}}"
    },
    "knowledge": {
        "label": "Knowledge",
        "description": "Retrieve relevant passages from a ModuleX knowledge base",
        "default_schema": {
            "nodeType": "knowledge",
            "knowledge_config": {
                "credential_id": None,
                "provider_type": "modulexdb",
                "query": "",
                "query_from_input": False,
                "top_k": 5,
                "min_score": 0.3,
                "max_tokens": 2000,
                "output_format": "context",
                "include_metadata": True,
            }
        },
        "field_specs": {
            "credential_id": {"input": "credential_picker", "value_type": "string",
                              "integration": "modulexdb"},
            "query": {"input": "textarea", "value_type": "string", "templatable": True},
            "query_from_input": {"input": "toggle", "value_type": "boolean", "default": False},
            "top_k": {"input": "text", "value_type": "integer", "default": 5, "min": 1, "max": 50},
            "min_score": {"input": "text", "value_type": "number", "default": 0.3, "min": 0, "max": 1},
            "max_tokens": {"input": "text", "value_type": "integer", "default": 2000,
                           "min": 100, "max": 10000},
            "output_format": {"input": "select", "value_type": "string", "default": "context",
                              "options": _choices(KnowledgeNodeConfig, "output_format")},
            "include_metadata": {"input": "toggle", "value_type": "boolean", "default": True},
        },
        "output_formats": [
            {"value": fmt.value, "label": fmt.value.title()} for fmt in KnowledgeOutputFormat
        ],
        # A knowledge node is native-only by design: external vector databases are ordinary catalog
        # integrations reached through the `tool` node, not a second provider surface here.
        "output_schema": {
            "type": "object",
            "properties": {
                "context": {"type": "string", "description": "Formatted passages, for CONTEXT/BOTH"},
                "chunks": {"type": "array", "description": "Individual passages with scores, for CHUNKS/BOTH"},
            }
        },
        "reference_syntax": "{{nodeId.context}} or {{nodeId.chunks}}"
    },
    "files": {
        "label": "Files",
        "description": "Read, create, or append to your organization's files",
        "default_schema": {
            "nodeType": "files",
            "files_config": {
                "operation": "read",
                "file_id": None,
                "file_name": None,
                "content": None,
                "folder_id": None,
                "limit": None
            }
        },
        # What each field IS, so a config panel can render a field it has not seen before without
        # a code change. `operations[].required_fields`/`optional_fields` carry only names, so
        # without this every new field needs a matching frontend release just to get an input box.
        "field_specs": {
            "file_id": {"input": "file_picker", "value_type": "string", "templatable": True},
            "file_name": {"input": "text", "value_type": "string", "templatable": True},
            "content": {"input": "textarea", "value_type": "string", "templatable": True},
            "folder_id": {"input": "folder_picker", "value_type": "string", "templatable": True},
            "limit": {"input": "text", "value_type": "integer", "templatable": True,
                      "default": 50, "max": 200},
        },
        # Which inputs each operation needs. Served so the config panel can drive the conditional
        # fields off the backend's own rules instead of re-encoding them and drifting from the
        # FilesNodeConfig validator that actually enforces them at save time.
        "operations": [
            {
                "value": "read",
                "label": "Read",
                "description": "Get a file's name, size, type and URL — not its content",
                "required_fields": ["file_id"],
                "optional_fields": []
            },
            {
                "value": "list",
                "label": "List",
                "description": (
                    "List the files in a folder — names, sizes and URLs, not content. Defaults to "
                    "the workspace root; pick a folder to list that one instead. The output is "
                    "iterable: point a loop at {{nodeId.files}} to act on every file it found."
                ),
                "required_fields": [],
                "optional_fields": ["folder_id", "limit"]
            },
            {
                "value": "get_content",
                "label": "Get Content",
                "description": "Read a file's text content",
                "required_fields": ["file_id"],
                "optional_fields": []
            },
            {
                "value": "write",
                "label": "Write",
                "description": "Create a new file from text",
                "required_fields": ["file_name", "content"],
                "optional_fields": ["folder_id"]
            },
            {
                "value": "append",
                "label": "Append",
                "description": "Add text to the end of an existing file",
                "required_fields": ["file_id", "content"],
                "optional_fields": []
            }
        ],
        "output_schema": {
            "type": "dynamic",
            "description": "Output stored under node ID. Shape depends on the operation.",
            "by_operation": {
                "read": {
                    "type": "object",
                    "properties": {
                        "files": {
                            "type": "array",
                            "description": "Always exactly one file in v1",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "id": {"type": "string"},
                                    "name": {"type": "string"},
                                    "url": {"type": "string"},
                                    "size": {"type": "integer"},
                                    "type": {"type": "string", "nullable": True}
                                }
                            }
                        }
                    }
                },
                "list": {
                    "type": "object",
                    "properties": {
                        "files": {
                            "type": "array",
                            "description": (
                                "Same item shape as read. Iterable — a loop can take "
                                "{{nodeId.files}} directly."
                            ),
                            "items": {
                                "type": "object",
                                "properties": {
                                    "id": {"type": "string"},
                                    "name": {"type": "string"},
                                    "url": {"type": "string"},
                                    "size": {"type": "integer"},
                                    "type": {"type": "string", "nullable": True}
                                }
                            }
                        },
                        "total": {
                            "type": "integer",
                            "description": (
                                "Files matching before the limit was applied — compare with "
                                "files.length to detect truncation."
                            )
                        }
                    }
                },
                "get_content": {
                    "type": "object",
                    "properties": {
                        "contents": {
                            "type": "array",
                            "description": "Always exactly one text entry in v1",
                            "items": {"type": "string"}
                        }
                    }
                },
                "write": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "name": {"type": "string"},
                        "size": {"type": "integer"},
                        "url": {"type": "string"}
                    }
                },
                "append": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "name": {"type": "string"},
                        "size": {"type": "integer"},
                        "url": {"type": "string"}
                    }
                }
            }
        },
        # Machine tokens published on node_error, so the canvas can explain a failure precisely.
        "error_codes": ["file_not_found", "storage_quota_exceeded", "file_too_large",
                        "file_not_text", "file_invalid"],
        "reference_syntax": (
            "{{nodeId.files[0].url}} / {{nodeId.contents[0]}} / {{nodeId.url}}"
        )
    },
    "interrupt": {
        "label": "Interrupt",
        "description": "Human-in-the-loop checkpoint",
        "default_schema": {
            "nodeType": "interrupt",
            "interrupt_config": {
                "message": "Please provide input to continue",
                "resume_schema": None,
                "examples": None
            }
        },
        "output_schema": {
            "type": "dynamic",
            "description": "User input stored under node ID. Schema defined by resume_schema."
        },
        "reference_syntax": "{{nodeId}} or {{nodeId.field}}"
    },
    "if_else": {
        "label": "If / Else",
        "description": "Route on operator comparisons - first matching branch wins",
        "default_schema": {
            "nodeType": "if_else",
            "if_else_config": {
                "expression_branches": [],
                "default_target": None
            }
        },
        "output_schema": _ROUTING_OUTPUT_SCHEMA,
        "condition_operators": CONDITION_OPERATORS,
        "reference_syntax": "{{nodeId.matched_target}}"
    },
    "llm_router": {
        "label": "LLM Router",
        "description": "Route based on LLM decision",
        "default_schema": {
            "nodeType": "llm_router",
            "llm_router_config": {
                "llm": {
                    "integration_name": "",
                    "provider_id": "",
                    "model_id": None
                },
                # Both are REQUIRED by LLMRouterNodeConfig, and `routes` must end up non-empty.
                # Seeded here so the config panel starts from the shape the model expects.
                "routes": {},
                "prompt_template": "",
                "default_target": None
            }
        },
        "output_schema": _ROUTING_OUTPUT_SCHEMA,
        "reference_syntax": "{{nodeId.matched_target}}"
    },
    "loop": {
        "label": "Loop",
        "description": "Create iteration cycles in workflow",
        "default_schema": {
            "nodeType": "loop",
            # One level shallower than the pre-split shape: `loop_config` IS the LoopConfig,
            # not a wrapper carrying a condition_type discriminator around it.
            "loop_config": _LOOP_DEFAULT_CONFIG
        },
        "loop_modes": _LOOP_MODES,
        "config_fields": _LOOP_CONFIG_FIELDS,
        "state_fields_created": _LOOP_STATE_FIELDS_CREATED,
        "container": _CONTAINER_MEMBERSHIP,
        # The loop node stores nothing under its own node ID: it is replaced during graph build
        # by a controller that writes the {loop_id}_* state fields listed above.
        "output_schema": {
            "type": "state_fields",
            "description": "Writes {loop_id}_* state fields (see state_fields_created), not a node-ID output"
        },
        "reference_syntax": "{{loopId_item}} or {{loopId_iteration}} or {{loopId_results}}"
    },
    # DEPRECATED — the pre-split combined entry, kept for THIS PR only so a frontend that has
    # not shipped the split still renders a working palette. A node saved from it is rewritten
    # into if_else / llm_router / loop at validation time (see NodeDefinition's
    # normalize_legacy_conditional_node), so it stays functional meanwhile. Its loop pieces and
    # operator list are the same objects the entries above serve, so the two shapes cannot drift
    # while both are published. Removed in the follow-up PR together with NodeType.CONDITIONAL.
    "conditional": {
        "label": "Conditional",
        "description": "Branch workflow based on conditions",
        "deprecated": True,
        "replaced_by": ["if_else", "llm_router", "loop"],
        "default_schema": {
            "nodeType": "conditional",
            "conditional_config": {
                "default_target": None
            }
        },
        "output_schema": None,
        "condition_types": {
            "expression": {
                "label": "Expression",
                "description": "Route based on Python expression evaluation",
                "replaced_by": "if_else",
                "default_schema": {
                    "type": "expression",
                    "branches": [],
                    "default": None
                }
            },
            "llm": {
                "label": "LLM Decision",
                "description": "Route based on LLM decision",
                "replaced_by": "llm_router",
                "default_schema": {
                    "type": "llm",
                    "llm": {
                        "integration_name": "",
                        "provider_id": "",
                        "model_id": None
                    },
                    "prompt_template": ""
                }
            },
            "loop": {
                "label": "Loop",
                "description": "Create iteration cycles in workflow",
                "replaced_by": "loop",
                "default_schema": {
                    "type": "loop",
                    "loop_config": _LOOP_DEFAULT_CONFIG
                },
                "loop_modes": _LOOP_MODES,
                "config_fields": _LOOP_CONFIG_FIELDS,
                "state_fields_created": _LOOP_STATE_FIELDS_CREATED
            }
        },
        "condition_operators": CONDITION_OPERATORS
    }
}


# ==================== CRUD Endpoints ====================

@router.post("", status_code=201)
async def create_workflow(
    workflow_data: Dict[str, Any],
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """
    Create a new workflow and save it to the database.

    **Requires**: Organization admin or owner role

    Request body should contain:
        - workflow_schema: Complete WorkflowDefinition (required)
        - name: Workflow name (optional, will be extracted from metadata if not provided)
        - slug: URL-friendly identifier (optional, auto-generated from name if not provided)
        - description: Description (optional)
        - category: Category (optional)
        - status: Status (default: "draft")
        - visibility: Visibility level (default: "organization")
        - tags: Tags array (optional)
        - input: Default input parameters (optional)
        - config: Default execution config (optional)

    Returns:
        Created workflow object with all fields
    """
    try:
        # Validate and parse workflow_schema
        workflow_schema_dict = workflow_data.get("workflow_schema")
        if not workflow_schema_dict:
            raise HTTPException(status_code=400, detail="Missing 'workflow_schema' in request")

        # Validate workflow schema using Pydantic
        try:
            workflow_def = WorkflowDefinition.model_validate(workflow_schema_dict)
        except ValueError:
            raise HTTPException(422, "Check the workflow fields and node positions.") from None

        _sanitize_node_configs(workflow_schema_dict)

        # Extract or use provided metadata
        name = workflow_data.get("name") or workflow_def.metadata.name
        description = workflow_data.get("description") or workflow_def.metadata.description
        tags = workflow_data.get("tags") or workflow_def.metadata.tags
        version = workflow_data.get("version") or workflow_def.metadata.version

        # Create workflow instance
        workflow = Workflow(
            organization_id=user.organization_id,
            creator_id=user.user_id,
            name=name,
            description=description,
            version=version,
            tags=tags or [],
            category=workflow_data.get("category"),
            status=workflow_data.get("status", "draft"),
            visibility=workflow_data.get("visibility", "organization"),
            workflow_schema=workflow_schema_dict,
            input=workflow_data.get("input", {}),
            config=workflow_data.get("config", {}),
        )

        db.add(workflow)
        await db.commit()
        await db.refresh(workflow)

        logger.info(f"Created workflow: {workflow.id} - {workflow.name}")

        return {
            "id": str(workflow.id),
            "organization_id": str(workflow.organization_id),
            "creator_id": str(workflow.creator_id) if workflow.creator_id else None,
            "name": workflow.name,
            "description": workflow.description,
            "version": workflow.version,
            "tags": workflow.tags,
            "category": workflow.category,
            "status": workflow.status,
            "visibility": workflow.visibility,
            "workflow_schema": workflow.workflow_schema,
            "input": workflow.input,
            "config": workflow.config,
            "created_at": workflow.created_at.isoformat(),
            "updated_at": workflow.updated_at.isoformat(),
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to create workflow: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to create workflow: {str(e)}")


@router.get("")
async def list_workflows(
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
    status: Optional[str] = Query(None, description="Filter by status"),
    category: Optional[str] = Query(None, description="Filter by category"),
    visibility: Optional[str] = Query(None, description="Filter by visibility"),
    search: Optional[str] = Query(None, description="Search in name and description"),
    page: Optional[int] = Query(None, ge=1, description="Page number (optional, for pagination)"),
    page_size: Optional[int] = Query(None, ge=1, le=100, description="Items per page (optional, for pagination)")
):
    """
    List workflows for the organization with filtering and optional pagination.

    Query parameters:
        - status: Filter by status (draft, active, archived)
        - category: Filter by category
        - visibility: Filter by visibility level
        - search: Search in name and description
        - page: Page number (optional)
        - page_size: Items per page (optional, max: 100)

    Returns:
        List of workflows (all by default, or paginated if page_size is provided)
    """
    try:
        # Build base query
        stmt = select(Workflow).where(Workflow.organization_id == user.organization_id)

        # Apply filters
        if status:
            stmt = stmt.where(Workflow.status == status)
        if category:
            stmt = stmt.where(Workflow.category == category)
        if visibility:
            stmt = stmt.where(Workflow.visibility == visibility)
        if search:
            search_pattern = f"%{search}%"
            stmt = stmt.where(
                or_(
                    Workflow.name.ilike(search_pattern),
                    Workflow.description.ilike(search_pattern)
                )
            )

        # Count total
        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = await db.scalar(count_stmt)

        # Apply ordering
        stmt = stmt.order_by(Workflow.created_at.desc())

        # Apply pagination only if page_size is provided
        if page_size is not None:
            current_page = page if page is not None else 1
            stmt = stmt.offset((current_page - 1) * page_size).limit(page_size)

        # Execute query
        result = await db.execute(stmt)
        workflows = result.scalars().all()

        # Format response
        workflows_list = [
            {
                "id": str(w.id),
                "name": w.name,
                "description": w.description,
                "category": w.category,
                "status": w.status,
                "visibility": w.visibility,
                "tags": w.tags,
                "version": w.version,
                "creator_id": str(w.creator_id) if w.creator_id else None,
                "input": w.input,  # Default input parameters
                "created_at": w.created_at.isoformat(),
                "updated_at": w.updated_at.isoformat(),
            }
            for w in workflows
        ]

        response = {
            "workflows": workflows_list,
            "total": total,
        }

        # Include pagination info only if pagination is used
        if page_size is not None:
            current_page = page if page is not None else 1
            response["page"] = current_page
            response["page_size"] = page_size
            response["total_pages"] = (total + page_size - 1) // page_size

        return response

    except Exception as e:
        logger.error(f"Failed to list workflows: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to list workflows: {str(e)}")


@router.get("/{workflow_id}")
async def get_workflow(
    workflow_id: str,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """
    Get a single workflow by ID.

    Returns:
        Complete workflow object including workflow_schema
    """
    try:
        stmt = select(Workflow).where(
            and_(
                Workflow.id == uuid.UUID(workflow_id),
                Workflow.organization_id == user.organization_id
            )
        )
        result = await db.execute(stmt)
        workflow = result.scalar_one_or_none()

        if not workflow:
            raise HTTPException(status_code=404, detail=f"Workflow not found: {workflow_id}")

        # Strip root-level config duplicates (may be introduced by WS echo)
        schema = workflow.workflow_schema
        if schema:
            schema = copy.deepcopy(schema)
            _sanitize_node_configs(schema)

        return {
            "id": str(workflow.id),
            "organization_id": str(workflow.organization_id),
            "creator_id": str(workflow.creator_id) if workflow.creator_id else None,
            "name": workflow.name,
            "description": workflow.description,
            "version": workflow.version,
            "tags": workflow.tags,
            "category": workflow.category,
            "status": workflow.status,
            "visibility": workflow.visibility,
            "workflow_schema": schema,
            "input": workflow.input,
            "config": workflow.config,
            "edit_version": workflow.edit_version,
            "last_edited_by": str(workflow.last_edited_by) if workflow.last_edited_by else None,
            "last_edited_at": workflow.last_edited_at.isoformat() if workflow.last_edited_at else None,
            "created_at": workflow.created_at.isoformat(),
            "updated_at": workflow.updated_at.isoformat(),
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get workflow: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get workflow: {str(e)}")


@router.put("/{workflow_id}")
async def update_workflow(
    workflow_id: str,
    workflow_data: Dict[str, Any],
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """
    Update an existing workflow.

    **Requires**: Organization admin or owner role

    All fields are optional. Only provided fields will be updated.
    """
    # ── Ghost-commit hunt: log every PUT call ──
    incoming_keys = list(workflow_data.keys()) if isinstance(workflow_data, dict) else []
    logger.warning(
        "PUT /workflows/%s CALLED — keys=%s, user=%s",
        workflow_id, incoming_keys, user.user_id,
    )
    try:
        status_transition_requested = "status" in workflow_data
        if status_transition_requested:
            await lock_mcp_publication_scope(db, uuid.UUID(user.organization_id))
        # Get existing workflow
        stmt = select(Workflow).where(
            and_(
                Workflow.id == uuid.UUID(workflow_id),
                Workflow.organization_id == user.organization_id
            )
        )
        if status_transition_requested:
            stmt = stmt.with_for_update()
        result = await db.execute(stmt)
        workflow = result.scalar_one_or_none()

        if not workflow:
            raise HTTPException(status_code=404, detail=f"Workflow not found: {workflow_id}")

        # Update fields if provided
        if "name" in workflow_data:
            new_name = workflow_data["name"]
            workflow.name = new_name

            # Also update name in workflow_schema if it exists
            if workflow.workflow_schema and isinstance(workflow.workflow_schema, dict):
                schema = copy.deepcopy(workflow.workflow_schema)

                # Update workflow_schema.metadata.name (standard format)
                if "metadata" in schema and isinstance(schema["metadata"], dict):
                    schema["metadata"]["name"] = new_name

                # Update workflow_schema.workflow.metadata.name (alternative format)
                if "workflow" in schema and isinstance(schema["workflow"], dict):
                    if "metadata" in schema["workflow"] and isinstance(schema["workflow"]["metadata"], dict):
                        schema["workflow"]["metadata"]["name"] = new_name

                workflow.workflow_schema = schema
                flag_modified(workflow, "workflow_schema")
        if "description" in workflow_data:
            workflow.description = workflow_data["description"]
        if "version" in workflow_data:
            workflow.version = workflow_data["version"]
        if "tags" in workflow_data:
            workflow.tags = workflow_data["tags"]
        if "category" in workflow_data:
            workflow.category = workflow_data["category"]
        previous_status = workflow.status
        if status_transition_requested:
            workflow.status = workflow_data["status"]
        if "visibility" in workflow_data:
            workflow.visibility = workflow_data["visibility"]
        if "workflow_schema" in workflow_data:
            # Validate workflow schema
            WorkflowDefinition(**workflow_data["workflow_schema"])
            # Strip root-level config duplicates before saving
            clean_schema = copy.deepcopy(workflow_data["workflow_schema"])
            _sanitize_node_configs(clean_schema)
            workflow.workflow_schema = clean_schema
            # Increment edit version for schema changes
            workflow.edit_version = (workflow.edit_version or 0) + 1
            workflow.last_edited_by = uuid.UUID(user.user_id)
            workflow.last_edited_at = datetime.now(timezone.utc)
        if "input" in workflow_data:
            workflow.input = workflow_data["input"]
        if "config" in workflow_data:
            workflow.config = workflow_data["config"]

        if status_transition_requested and workflow.status != previous_status:
            live_deployment = None
            if workflow.live_deployment_id is not None:
                live_deployment = (
                    await db.execute(
                        select(WorkflowDeployment).where(
                            WorkflowDeployment.id == workflow.live_deployment_id,
                            WorkflowDeployment.workflow_id == workflow.id,
                            WorkflowDeployment.organization_id == user.organization_id,
                        )
                    )
                ).scalar_one_or_none()
            await transition_workflow_publications(
                db,
                organization_id=uuid.UUID(user.organization_id),
                workflow=workflow,
                live_deployment=live_deployment,
                actor_user_id=uuid.UUID(user.user_id),
                cause="workflow_status_changed",
            )

        await db.commit()
        await db.refresh(workflow)

        logger.info(f"Updated workflow: {workflow.id} - {workflow.name}")

        # Publish change event for real-time sync
        if "workflow_schema" in workflow_data:
            try:
                from ..services.redis_event_service import get_redis_service
                redis_service = await get_redis_service()
                await redis_service._redis.publish(
                    f"workflow:{workflow_id}:changes",
                    json.dumps({
                        "type": "workflow_updated",
                        "workflow_id": workflow_id,
                        "edit_version": workflow.edit_version,
                        "edited_by": user.user_id,
                        "source": "api",
                        "timestamp": datetime.now(timezone.utc).isoformat()
                    })
                )
            except Exception as e:
                logger.warning(f"Failed to publish workflow change: {e}")

        # Sanitize return value
        return_schema = workflow.workflow_schema
        if return_schema:
            return_schema = copy.deepcopy(return_schema)
            _sanitize_node_configs(return_schema)

        return {
            "id": str(workflow.id),
            "organization_id": str(workflow.organization_id),
            "creator_id": str(workflow.creator_id) if workflow.creator_id else None,
            "name": workflow.name,
            "description": workflow.description,
            "version": workflow.version,
            "tags": workflow.tags,
            "category": workflow.category,
            "status": workflow.status,
            "visibility": workflow.visibility,
            "workflow_schema": return_schema,
            "input": workflow.input,
            "config": workflow.config,
            "created_at": workflow.created_at.isoformat(),
            "updated_at": workflow.updated_at.isoformat(),
        }

    except HTTPException:
        raise
    except Exception as e:
        _raise_if_mcp_publication_busy(e)
        logger.error(f"Failed to update workflow: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to update workflow: {str(e)}")


@router.delete("/{workflow_id}")
async def delete_workflow(
    workflow_id: str,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """
    Delete a workflow (hard delete).

    **Requires**: Organization admin or owner role
    """
    try:
        await lock_mcp_publication_scope(db, uuid.UUID(user.organization_id))
        # Get workflow
        stmt = select(Workflow).where(
            and_(
                Workflow.id == uuid.UUID(workflow_id),
                Workflow.organization_id == user.organization_id
            )
        ).with_for_update()
        result = await db.execute(stmt)
        workflow = result.scalar_one_or_none()

        if not workflow:
            raise HTTPException(status_code=404, detail=f"Workflow not found: {workflow_id}")

        publication_history = (
            await db.execute(
                select(McpWorkflowTool.id)
                .where(
                    McpWorkflowTool.workflow_id == workflow.id,
                    McpWorkflowTool.organization_id == user.organization_id,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        invocation_history = (
            await db.execute(
                select(McpInvocation.id)
                .where(
                    McpInvocation.accepted_workflow_id == workflow.id,
                    McpInvocation.organization_id == user.organization_id,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if publication_history is not None or invocation_history is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "WORKFLOW_RETAINED_BY_MCP_HISTORY",
                    "message": "Workflow is retained by MCP publication history",
                },
            )

        # A `workflow` node pins its child's DEPLOYED version, so a caller's reference lives in a
        # deployment snapshot rather than in any draft. Deleting the child leaves every caller
        # failing mid-run with "no workflow <id> in this organization" — after they have already
        # spent whatever it took to reach that node.
        #
        # Checked against LIVE deployments only. A superseded snapshot still names the child, but
        # it will never run again, and refusing on it would make a workflow undeletable forever
        # because something once called it.
        callers = (
            await db.execute(
                select(Workflow.name)
                .join(WorkflowDeployment, Workflow.live_deployment_id == WorkflowDeployment.id)
                .where(
                    Workflow.organization_id == user.organization_id,
                    Workflow.id != workflow.id,
                    WorkflowDeployment.workflow_schema.cast(Text).like(f"%{workflow_id}%"),
                )
                .limit(5)
            )
        ).scalars().all()
        if callers:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "WORKFLOW_CALLED_BY_ANOTHER_WORKFLOW",
                    "message": (
                        "This workflow is called by "
                        + ", ".join(repr(name) for name in callers)
                        + ". Remove the sub-workflow node there, or redeploy without it, first."
                    ),
                    "callers": list(callers),
                },
            )

        # Delete workflow
        await db.delete(workflow)
        await db.commit()

        logger.info(f"Deleted workflow: {workflow_id}")

        return {
            "status": "deleted",
            "workflow_id": workflow_id,
            "message": "Workflow successfully deleted"
        }

    except HTTPException:
        raise
    except Exception as e:
        _raise_if_mcp_publication_busy(e)
        logger.error(f"Failed to delete workflow: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to delete workflow: {str(e)}")


@router.post("/{workflow_id}/layout")
async def layout_workflow(
    workflow_id: str,
    payload: Optional[Dict[str, Any]] = None,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    """
    Arrange this workflow's nodes on the canvas.

    **Requires**: Organization admin or owner role

    Body (all optional):
    - `mode`: `"full"` reorganises everything; `"incremental"` places only nodes that have no
      usable coordinates and leaves the arrangement the user made alone. Default `"full"`.
    - `measured_heights`: `{node_id: pixels}` observed by the canvas. Layout prefers these over
      its own estimate, which is what stops a tall node overlapping its neighbour.
    - `measured_widths`: `{node_id: pixels}`, same idea. Needed because a node inside a container
      is drawn compact, so assuming the full width sizes a body for boxes that were never that
      wide. Omit it and the default for the node's position is used.
    - `persist`: write the positions back. Default `true`. Pass `false` to preview.

    Returns `positions`, plus `container_sizes` — a `loop` box is sized from where
    its body ended up, so the renderer cannot compute it before drawing.
    """
    from ..services.workflow_graph_projection import project_schema
    from ..services.workflow_layout import layout_impact, layout_incremental, layout_with_sizes

    payload = payload or {}
    mode = payload.get("mode") or "full"
    if mode not in ("full", "incremental"):
        raise HTTPException(status_code=422, detail="mode must be 'full' or 'incremental'")
    measured = payload.get("measured_heights") or {}
    # Widths matter now that a node inside a container is drawn compact: sizing a body from the
    # full-width default leaves a box wider than anything in it.
    measured_widths = payload.get("measured_widths") or {}
    persist = payload.get("persist", True)

    workflow = (
        await db.execute(
            select(Workflow).where(
                and_(
                    Workflow.id == uuid.UUID(workflow_id),
                    Workflow.organization_id == user.organization_id,
                )
            )
        )
    ).scalar_one_or_none()
    if not workflow:
        raise HTTPException(status_code=404, detail=f"Workflow not found: {workflow_id}")

    schema = copy.deepcopy(workflow.workflow_schema or {})
    node_rows, edge_rows = project_schema(schema)
    for row in node_rows:
        height = measured.get(row["id"])
        if isinstance(height, int) and height > 0:
            row["measured_height"] = height
        width = measured_widths.get(row["id"])
        if isinstance(width, int) and width > 0:
            row["measured_width"] = width

    if mode == "full":
        positions, container_sizes = layout_with_sizes(node_rows, edge_rows)
    else:
        # Nothing "before" to diff against, so the impact is computed against the same graph:
        # what comes back is exactly the set with no usable coordinates.
        impact = layout_impact([], [], node_rows, edge_rows)
        positions = layout_incremental(node_rows, edge_rows, impact)
        container_sizes = layout_with_sizes(node_rows, edge_rows)[1]

    moved = 0
    if persist and positions:
        for node in schema.get("nodes") or []:
            placed = positions.get(node.get("id"))
            if not placed:
                continue
            if node.get("x") != placed["x"] or node.get("y") != placed["y"]:
                moved += 1
            node["x"], node["y"] = placed["x"], placed["y"]

        if moved:
            workflow.workflow_schema = schema
            # Flag it explicitly: SQLAlchemy does not detect in-place mutation of a JSONB column,
            # and the deep copy above means the attribute is a new object anyway.
            flag_modified(workflow, "workflow_schema")
            workflow.edit_version = (workflow.edit_version or 0) + 1
            workflow.last_edited_by = uuid.UUID(user.user_id)
            workflow.last_edited_at = datetime.now(timezone.utc)
            await db.commit()

            # Tell open canvases, or a collaborator watches nodes not move.
            try:
                from ..services.redis_event_service import get_redis_service

                redis_service = await get_redis_service()
                await redis_service._redis.publish(
                    f"workflow:{workflow_id}:changes",
                    json.dumps({
                        "type": "workflow_updated",
                        "workflow_id": workflow_id,
                        "edit_version": workflow.edit_version,
                        "edited_by": user.user_id,
                        "source": "layout",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    }),
                )
            except Exception as exc:
                logger.warning(f"Failed to publish layout change: {exc}")

    return {
        "workflow_id": workflow_id,
        "mode": mode,
        "positions": positions,
        "container_sizes": container_sizes,
        "moved": moved,
        "persisted": bool(persist and moved),
        "edit_version": workflow.edit_version,
    }


@router.get("/{workflow_id}/changes")
async def subscribe_to_workflow_changes(
    workflow_id: str,
    user: AuthResult = Depends(organization_admin_required),
):
    """
    SSE endpoint to subscribe to real-time workflow changes.

    Use this to receive notifications when:
    - Workflow schema is modified (by canvas or composer)
    - Workflow metadata is updated
    - Collaborative edits occur

    Event Types:
    - workflow_updated: Schema or metadata changed
    - user_joined: Another user started viewing
    - user_left: Another user stopped viewing

    **Connection**: Keep-alive SSE stream
    """
    from ..services.redis_event_service import get_redis_service

    # Validate workflow access in a SHORT-LIVED session. A Depends(get_db)
    # session would stay checked out for the ENTIRE SSE lifetime — FastAPI tears
    # down yield-dependencies only after the StreamingResponse completes — which
    # pins one pooled connection per open stream and exhausts the pool at scale.
    # Scope validation to its own session and copy out the primitives the
    # generator needs before closing it.
    async with async_session_maker() as db:
        stmt = select(Workflow).where(
            and_(
                Workflow.id == uuid.UUID(workflow_id),
                Workflow.organization_id == user.organization_id
            )
        )
        result = await db.execute(stmt)
        workflow = result.scalar_one_or_none()

        if not workflow:
            raise HTTPException(status_code=404, detail="Workflow not found")

        # Copy the only primitive the generator needs before the session closes.
        edit_version = workflow.edit_version

    redis_service = await get_redis_service()

    async def event_generator():
        channel_name = f"workflow:{workflow_id}:changes"

        # Send initial state
        yield f"data: {json.dumps({'type': 'connected', 'workflow_id': workflow_id, 'edit_version': edit_version})}\n\n"

        # Subscribe to changes
        pubsub = redis_service._redis.pubsub()
        await pubsub.subscribe(channel_name)

        logger.info(f"[WF Changes] Subscribed to {channel_name}")

        try:
            async for message in pubsub.listen():
                if message["type"] == "message":
                    yield f"data: {message['data']}\n\n"
        finally:
            await pubsub.unsubscribe(channel_name)
            await pubsub.close()
            logger.info(f"[WF Changes] Unsubscribed from {channel_name}")

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )


# ==================== Helper Functions ====================


async def _load_system_workflow(workflow_name: str) -> Dict[str, Any]:
    """
    Load a system workflow JSON from system_workflows folder.

    Args:
        workflow_name: Name of the workflow file (without .json extension)

    Returns:
        Workflow schema dictionary
    """
    try:
        # Get the path to system_workflows folder
        # Works both in Docker (/app) and local development
        current_file = Path(__file__)

        # Try multiple possible locations
        # system_workflows is inside py/ folder (same level as app/)
        possible_roots = [
            current_file.parent.parent.parent,  # py/app/api/workflows.py -> py/
            Path("/app"),  # Docker container root (/app/system_workflows)
        ]

        # Sanitize workflow name (prevent path traversal)
        safe_name = workflow_name.replace("/", "").replace("\\", "").replace("..", "")

        # Add .json extension if not present
        if not safe_name.endswith(".json"):
            safe_name = f"{safe_name}.json"

        workflow_path = None
        checked_paths = []

        for root in possible_roots:
            candidate = root / "system_workflows" / safe_name
            checked_paths.append(str(candidate))
            if candidate.exists():
                workflow_path = candidate
                break

        if not workflow_path:
            # List available system workflows for helpful error
            available = []
            for root in possible_roots:
                system_workflows_dir = root / "system_workflows"
                if system_workflows_dir.exists():
                    available = [f.stem for f in system_workflows_dir.glob("*.json")]
                    break

            logger.error(
                f"System workflow '{workflow_name}' not found. "
                f"Checked paths: {checked_paths}"
            )
            raise FileNotFoundError(
                f"System workflow '{workflow_name}' not found. "
                f"Available: {', '.join(available) if available else 'none'}. "
                f"Checked: {checked_paths}"
            )

        logger.info(f"Loading system workflow from: {workflow_path}")

        with open(workflow_path, "r", encoding="utf-8") as f:
            workflow_data = json.load(f)

        return workflow_data.get("workflow", workflow_data)

    except FileNotFoundError:
        raise
    except Exception as e:
        logger.error(f"Failed to load system workflow '{workflow_name}': {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to load system workflow: {str(e)}"
        )


def normalize_workflow_input(input_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normalize workflow input from nested format to flat format.

    Deployment/workflow input may be stored in nested format:
        {"query": {"type": "string", "value": "actual value"}}

    But workflow execution expects flat format:
        {"query": "actual value"}

    This function converts nested format to flat format.
    """
    if not input_data or not isinstance(input_data, dict):
        return input_data or {}

    normalized = {}
    for key, value in input_data.items():
        if isinstance(value, dict) and "value" in value and "type" in value:
            # Nested format: extract the actual value
            normalized[key] = value["value"]
        else:
            # Already flat or different structure, keep as-is
            normalized[key] = value

    return normalized


def emit_event(event: Dict[str, Any]) -> str:
    """Format event as SSE data"""
    return f"data: {json.dumps(event)}\n\n"


async def get_workflow_with_visibility_check(
    workflow_id: str,
    user: AuthResult,
    db: AsyncSession
) -> Workflow:
    """
    Fetch workflow from database and check visibility permissions.

    Permission Rules:
    1. Workflow must belong to the user's organization
    2. Visibility is effectively org-level: every workflow (incl. legacy
       `private`) is accessible to all admins/owners of the owning org.
       There is no per-user creator restriction.

    Args:
        workflow_id: UUID of the workflow
        user: Authenticated user info (from AuthResult)
        db: Database session

    Returns:
        Workflow object if authorized

    Raises:
        HTTPException 404: Workflow not found
        HTTPException 403: User doesn't have permission to access this workflow
    """
    try:
        # Fetch workflow by ID
        stmt = select(Workflow).where(Workflow.id == uuid.UUID(workflow_id))
        result = await db.execute(stmt)
        workflow = result.scalar_one_or_none()

        if not workflow:
            raise HTTPException(
                status_code=404,
                detail=f"Workflow not found: {workflow_id}"
            )

        # Check organization match (convert both to string for comparison)
        workflow_org_id = str(workflow.organization_id)
        user_org_id = str(user.organization_id)

        logger.info(
            f"Organization check: workflow_org={workflow_org_id}, "
            f"user_org={user_org_id}, match={workflow_org_id == user_org_id}"
        )

        if workflow_org_id != user_org_id:
            raise HTTPException(
                status_code=403,
                detail=f"You don't have permission to access this workflow (organization mismatch)"
            )

        # Visibility is effectively org-level: every workflow (incl. legacy
        # `private`) is viewable/runnable by all admins+owners of the owning
        # org. Tenant isolation is the organization_id match checked above;
        # there is no per-user creator restriction (no per-user "private"
        # concept). The `visibility` enum value is retained but no longer gates
        # access here.

        logger.info(
            f"Workflow access granted: {workflow_id} "
            f"(visibility: {workflow.visibility}, user: {user.user_id})"
        )

        return workflow

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to fetch workflow {workflow_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to fetch workflow: {str(e)}"
        )


# ==================== Advanced Endpoint: /run ====================

@router.post("/run")
async def execute_workflow(
    request_data: Dict[str, Any],
    background_tasks: BackgroundTasks,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """
    Execute a LangGraph workflow (returns immediately, workflow runs in background).

    This endpoint supports three execution modes:
    1. **System Workflow mode**: Run pre-built workflows from system_workflows folder
    2. **Database mode**: Provide workflow_id to run a saved workflow
    3. **Ad-hoc mode**: Provide workflow schema directly in the request

    NOTE: the former "LLM mode" (a single-node chat / knowledge-RAG over this
    endpoint) has been REMOVED. A request carrying only `llm` now returns 410 —
    use the agentic assistant chat instead: POST /assistant/chat.

    **System Workflow Mode Example:**
    ```json
    {
        "system_workflow": "my_workflow",
        "input": {
            "query": "Your input here"
        },
        "config": {
            "thread_id": null
        }
    }
    ```

    **System Workflow Rules:**
    - `system_workflow`: Name of the workflow file in system_workflows folder (without .json)
    - `input` and `config` are REQUIRED fields

    **Database Mode Example:**
    ```json
    {
        "workflow_id": "550e8400-e29b-41d4-a716-446655440000",
        "input": {
            "query": "What are the latest trends in AI?"
        },
        "config": {
            "thread_id": "optional-thread-id",
            "recursion_limit": 50
        }
    }
    ```

    **Ad-hoc Mode Example:**
    ```json
    {
        "workflow": {
            "metadata": {"name": "Research", "version": "1.0"},
            "state_schema": {...},
            "nodes": [...],
            "edges": [...]
        },
        "input": {"query": "What are the latest trends in AI?"},
        "config": {"recursion_limit": 50}
    }
    ```

    **Ephemeral Mode:**
    - Set `ephemeral: true` to skip chat record creation
    - Workflow executes normally, SSE events are still published
    - No chat, human_message, or ai_message records are created
    - Useful for background tasks, webhooks, or one-off executions
    - Default: false (chat records are created)

    **Database Mode Rules:**
    - If workflow_id is provided, workflow schema is loaded from database
    - Input: Request input overrides database default input
    - Config: Request config is merged with database config (request takes priority)
    - Visibility: Private workflows can only be run by creator, others by org members

    Returns:
        JSON with run_id and thread_id. Use /workflows/listen/{run_id} to track progress.
    """
    try:
        # Generate unique run_id early for event publishing (e.g., knowledge retrieval)
        run_id = str(uuid.uuid4())
        logger.info(f"Generated run_id: {run_id}")

        workflow_id = request_data.get("workflow_id")
        system_workflow = request_data.get("system_workflow")
        llm_config = request_data.get("llm")
        stream = request_data.get("stream", True)  # Default to True if not provided
        ephemeral = request_data.get("ephemeral", False)  # If True, skip chat record creation
        is_private = request_data.get("is_private", False)  # If True, create private chat (only creator can view)
        # Track C run attribution: stamp an ad-hoc (inline-schema) run with the
        # workflow it belongs to WITHOUT switching to DB-load mode (builder "Run"
        # on the live/unsaved canvas). is_ad_hoc = an inline `workflow` schema ran.
        attribution_workflow_id = request_data.get("attribution_workflow_id")
        is_ad_hoc = request_data.get("workflow") is not None

        # Which entry point this run came in through. Optional, and omitting it stays correct for
        # every workflow that has one trigger or none — the resolver takes the single one. It is
        # required only where the answer is genuinely unknowable: a workflow offering both a manual
        # button and a schedule has two starts, and this endpoint is how the person pressing the
        # button says which one they meant.
        requested_trigger_id = request_data.get("trigger_node_id")

        # ===== SYSTEM WORKFLOW MODE =====
        # Load workflow from system_workflows folder
        if system_workflow:
            logger.info(f"Running system workflow: {system_workflow}")

            # Validate required fields
            if "input" not in request_data:
                raise HTTPException(
                    status_code=400,
                    detail="Missing required 'input' field for system workflow"
                )
            if "config" not in request_data:
                raise HTTPException(
                    status_code=400,
                    detail="Missing required 'config' field for system workflow"
                )

            # Load system workflow from file
            try:
                workflow_schema_dict = await _load_system_workflow(system_workflow)
            except FileNotFoundError as e:
                raise HTTPException(status_code=404, detail=str(e))

            input_data = request_data.get("input", {})
            config_data = request_data.get("config", {})

            workflow_def, fired_trigger_id = load_runnable_entry(
                workflow_schema_dict, requested_trigger_id
            )

        # ===== LLM MODE: REMOVED =====
        # The single-node "LLM mode" (plain chat / knowledge-RAG over /workflows/run)
        # is superseded by the agentic assistant surface. A request carrying only
        # `llm` (no workflow / workflow_id / system_workflow) is now rejected with
        # a pointer to the replacement endpoint.
        elif llm_config and not workflow_id and not request_data.get("workflow"):
            raise HTTPException(
                status_code=410,
                detail=(
                    "LLM mode on /workflows/run has been removed. Use the agentic "
                    "assistant chat instead: POST /assistant/chat "
                    "{message, llm?} and stream via the returned stream_url. "
                    "Knowledge Q&A is now the assistant's search_knowledge tool."
                ),
            )

        # ===== DATABASE MODE: Load workflow from DB =====
        elif workflow_id:
            logger.info(f"Running workflow from database: {workflow_id}")

            # Fetch workflow with permission check
            workflow = await get_workflow_with_visibility_check(workflow_id, user, db)

            # Check if there's a live deployment
            if workflow.live_deployment_id:
                # Load schema from live deployment
                deployment = await db.get(WorkflowDeployment, workflow.live_deployment_id)
                if deployment:
                    workflow_schema_dict = deployment.workflow_schema

                    # Input handling: Request overrides deployment default
                    if "input" in request_data:
                        input_data = request_data["input"]
                    else:
                        # Normalize nested input format to flat format
                        input_data = normalize_workflow_input(deployment.input)

                    # Config handling: Merge deployment config + Request config
                    config_data = deployment.config.copy()
                    if request_data.get("config"):
                        config_data.update(request_data["config"])

                    logger.info(
                        f"Using live deployment - "
                        f"deployment_id: {deployment.id}, "
                        f"name: {deployment.name}, "
                        f"input_source: {'request' if 'input' in request_data else 'deployment'}"
                    )
                else:
                    # Fallback to workflow if deployment not found (should not happen)
                    logger.warning(
                        f"Live deployment {workflow.live_deployment_id} not found, "
                        f"falling back to workflow schema"
                    )
                    workflow_schema_dict = workflow.workflow_schema
                    if "input" in request_data:
                        input_data = request_data["input"]
                    else:
                        # Normalize nested input format to flat format
                        input_data = normalize_workflow_input(workflow.input)
                    config_data = workflow.config.copy()
                    if request_data.get("config"):
                        config_data.update(request_data["config"])
            else:
                # No live deployment - workflow must be deployed first
                raise HTTPException(
                    status_code=400,
                    detail="Workflow has no active deployment. Deploy the workflow first using POST /workflows/{workflow_id}/deploy"
                )

        # ===== AD-HOC MODE: Use workflow from request =====
        else:
            workflow_schema_dict = request_data.get("workflow")
            if not workflow_schema_dict:
                raise HTTPException(
                    status_code=400,
                    detail="Must provide one of: 'workflow_id', 'workflow' schema, or 'llm' config"
                )

            input_data = request_data.get("input", {})
            config_data = request_data.get("config", {})

            logger.info("Running ad-hoc workflow from request")

        # Gate on the compile boundary rather than on a whole-document parse. Same acceptance set
        # — verified identical across all 211 production workflows — but a rejection names the node
        # and the field instead of reporting a Pydantic location the author cannot act on.
        workflow_def, fired_trigger_id = load_runnable_entry(
            workflow_schema_dict, requested_trigger_id
        )

        # A manual or api trigger's `input_mapping` is authored on the canvas and served in the
        # builder palette, so ignoring it here would render an editor that silently does nothing.
        # The event is the call: what was sent, and who sent it — `{{event.user_id}}` stamps the
        # person who pressed Run onto a declared input, which nothing else can express.
        from ..services.workflow_triggers import apply_trigger_mapping

        input_data = apply_trigger_mapping(
            workflow_schema_dict,
            fired_trigger_id,
            {
                "input": input_data,
                "user_id": str(user.user_id) if user.user_id else None,
                "auth_method": user.auth_method,
            },
            input_data,
        )

        logger.info(f"Starting workflow: {workflow_def.metadata.name}")

        if user.auth_method == "api_key":
            await consume_sync_exec(
                organization_id=user.organization_id, user_id=user.user_id,
                api_key_id=user.api_key_id,
            )

        # Prepare execution config
        # Note: thread_id will be set during chat integration (chat.id = thread_id)
        thread_id = config_data.get("thread_id") if config_data else None

        config = {
            "configurable": {
                "thread_id": thread_id
            } if thread_id else {},
            "recursion_limit": config_data.get("recursion_limit")
                if config_data and config_data.get("recursion_limit")
                else workflow_def.config.recursion_limit
        }

        # Determine workflow source. (LLM mode removed — see the 410 above.)
        is_system_workflow = bool(system_workflow)

        if is_system_workflow:
            workflow_source = f"system:{system_workflow}"
        elif workflow_id:
            workflow_source = "database"
        else:
            workflow_source = "request"

        # Extract batch_interval_ms from config (default: 500ms)
        batch_interval_ms = config_data.get("batch_interval_ms", 500) if config_data else 500

        # ⚡ Performance timing (debug)
        import time
        timing_start = time.time()
        timing_checkpoints = []

        # Track chat-related variables (will be None if ephemeral=True)
        chat_id = None
        chat_object = None
        human_message_db = None
        ai_message_db = None

        # ===== CHAT INTEGRATION (Skip if ephemeral=True) =====
        if not ephemeral:
            from ..services.chat_service import ChatService
            from datetime import datetime

            organization_uuid = uuid.UUID(user.organization_id)
            user_uuid = uuid.UUID(user.user_id)

            # Extract user message from input. Title from workflow name + input.
            user_message = None
            chat_title = f"{workflow_def.metadata.name}"
            if input_data:
                input_preview = str(input_data)[:30]
                if input_preview and input_preview != "{}":
                    chat_title = f"{workflow_def.metadata.name}: {input_preview}"

                user_message = {
                    "role": "human",
                    "content": input_data
                }

            if not chat_title:
                chat_title = "New Chat"

            # If thread_id exists in request, try to find existing chat
            if thread_id:
                try:
                    thread_uuid = uuid.UUID(thread_id)
                    existing_chat = await ChatService.get_chat_by_id(
                        chat_id=thread_uuid,
                        organization_id=organization_uuid,
                        user_id=user_uuid,
                        load_messages=False,
                        db=db,
                    )

                    if existing_chat:
                        chat_id = str(existing_chat.id)
                        chat_object = existing_chat
                        timing_checkpoints.append(("existing_chat_found", time.time() - timing_start))

                        if user_message:
                            human_message_db = await ChatService.add_message_to_chat(
                                chat_id=thread_uuid,
                                role=user_message.get("role", "human"),
                                content=user_message.get("content", ""),
                                defer_cache_invalidation=True,
                                db=db,
                            )
                            await db.commit()
                            timing_checkpoints.append(("existing_chat_msg_commit", time.time() - timing_start))
                            logger.info(f"Added human message to existing chat {chat_id}")

                        logger.info(f"Using existing chat {chat_id} for thread {thread_id}")
                except Exception as e:
                    logger.warning(f"Could not find chat for thread_id {thread_id}: {e}")

            # If no existing chat found, create new chat
            if not chat_id:
                try:
                    new_chat = await ChatService.create_chat(
                        organization_id=organization_uuid,
                        creator_id=user_uuid,
                        title=chat_title,
                        is_private=is_private,
                        db=db,
                    )

                    chat_id = str(new_chat.id)
                    chat_object = new_chat
                    timing_checkpoints.append(("new_chat_created", time.time() - timing_start))

                    thread_id = chat_id
                    config["configurable"]["thread_id"] = thread_id

                    if user_message:
                        human_message_db = await ChatService.add_message_to_chat(
                            chat_id=new_chat.id,
                            role=user_message.get("role", "human"),
                            content=user_message.get("content", ""),
                            defer_cache_invalidation=True,
                            db=db,
                        )
                        await db.commit()
                        timing_checkpoints.append(("new_chat_msg_commit", time.time() - timing_start))
                        logger.info(f"Added human message to new chat {chat_id}")

                    logger.info(f"Created new chat {chat_id}, thread_id={thread_id}")
                except Exception as e:
                    logger.error(f"Failed to create chat: {e}", exc_info=True)

            # Add AI message placeholder to chat
            if chat_id:
                try:
                    chat_uuid = uuid.UUID(chat_id)

                    workflow_with_input = None
                    workflow_size_estimate = len(str(workflow_schema_dict)) + len(str(input_data))
                    if workflow_size_estimate < 50000:
                        workflow_with_input = {
                            "schema": workflow_schema_dict,
                            "input": input_data
                        }

                    initial_metadata_content = [
                        {
                            "type": "metadata",
                            "data": {
                                "run_id": run_id,
                                "thread_id": thread_id,
                                "workflow_name": workflow_def.metadata.name,
                                "workflow_version": workflow_def.metadata.version,
                                "workflow_type": "workflow",
                                "timestamp": datetime.utcnow().isoformat() + "Z"
                            }
                        }
                    ]

                    ai_message_db = await ChatService.add_message_to_chat(
                        chat_id=chat_uuid,
                        role="ai",
                        content=initial_metadata_content,
                        workflow=workflow_with_input,
                        run_id=run_id,
                        running_status="running",
                        defer_cache_invalidation=True,
                        db=db,
                    )

                    await ChatService.set_chat_running(
                        chat_id=chat_uuid,
                        run_id=run_id,
                        defer_cache_invalidation=True,
                        db=db,
                    )

                    timing_checkpoints.append(("ai_message_added", time.time() - timing_start))
                    logger.info(f"Added AI message placeholder to chat {chat_id}")
                except Exception as e:
                    logger.error(f"Failed to add AI message placeholder: {e}", exc_info=True)

            # Commit all chat operations
            if chat_id and chat_object:
                try:
                    await db.commit()
                    timing_checkpoints.append(("final_commit", time.time() - timing_start))
                    logger.info(f"Committed chat operations for chat {chat_id}")

                    await ChatService._invalidate_chat_cache(chat_object, event_type="message_add")
                    timing_checkpoints.append(("cache_invalidated", time.time() - timing_start))
                except Exception as e:
                    logger.error(f"Failed to commit chat operations: {e}", exc_info=True)
                    await db.rollback()
        else:
            # Ephemeral mode: Skip chat creation, but ensure thread_id exists for checkpointer
            if not thread_id:
                thread_id = str(uuid.uuid4())
                config["configurable"]["thread_id"] = thread_id
            logger.info(f"Ephemeral mode: Skipping chat record, thread_id={thread_id}")

        # Start background task for workflow execution
        timing_checkpoints.append(("before_background_task", time.time() - timing_start))
        background_tasks.add_task(
            execute_workflow_in_background,
            workflow_def=workflow_def,
            input_data=input_data,
            config=config,
            run_id=run_id,
            thread_id=thread_id,
            organization_id=user.organization_id,
            user_id=user.user_id,
            db_session_maker=async_session_maker,
            enable_token_streaming=False,  # token-level streaming was an LLM-mode (chat) feature; removed
            batch_interval_ms=batch_interval_ms,  # ⭐ Chunk batching interval
            chat_id=chat_id,  # ⭐ Chat ID for all workflow types
            knowledge_config=None,  # knowledge-RAG injection moved to the assistant surface
            # Durable run-record context (Track C workflow_runs)
            workflow_id=(workflow_id or attribution_workflow_id),  # DB-load id, else ad-hoc attribution
            trigger_type=("api_key" if user.auth_method == "api_key" else "manual"),
            trigger_node_id=fired_trigger_id,
            api_key_id=user.api_key_id,
            is_ad_hoc=is_ad_hoc,
        )
        # Wallet-overage settlement runs AFTER the executor (which never propagates) and AFTER the
        # response — OFF the first-token path (see composer.py for the rationale). Best-effort.
        timing_checkpoints.append(("background_task_added", time.time() - timing_start))

        # Log timing breakdown
        total_time = time.time() - timing_start
        timing_log = " | ".join([f"{name}: {duration*1000:.0f}ms" for name, duration in timing_checkpoints])
        logger.info(f"[Performance] /workflows/run total: {total_time*1000:.0f}ms | {timing_log}")

        logger.info(f"Workflow execution started in background: {run_id}")

        # Return immediately with run_id and thread_id
        # Note: thread_id = chat_id (same UUID) when ephemeral=False
        # When ephemeral=True, chat_id is None
        return {
            "status": "running",
            "run_id": run_id,
            "thread_id": thread_id,
            "chat_id": chat_id,  # None if ephemeral=True
            "ephemeral": ephemeral,
            "stream": stream,
            "workflow_name": workflow_def.metadata.name,
            "workflow_version": workflow_def.metadata.version,
            "workflow_source": workflow_source,
            "elapsed_ms": round(total_time * 1000, 2),
            "human_message": {
                "id": str(human_message_db.id),
                "chat_id": str(human_message_db.chat_id),
                "role": human_message_db.role,
                "content": human_message_db.content,
                "workflow": human_message_db.workflow,
                "run_id": human_message_db.run_id,
                "running_status": human_message_db.running_status,
                "created_at": human_message_db.created_at.isoformat() + "Z" if human_message_db.created_at else None,
                "updated_at": human_message_db.updated_at.isoformat() + "Z" if human_message_db.updated_at else None,
                "deleted_at": human_message_db.deleted_at.isoformat() + "Z" if human_message_db.deleted_at else None,
            } if human_message_db else None,
            "ai_message": {
                "id": str(ai_message_db.id),
                "chat_id": str(ai_message_db.chat_id),
                "role": ai_message_db.role,
                "content": ai_message_db.content,
                "workflow": ai_message_db.workflow,
                "run_id": ai_message_db.run_id,
                "running_status": ai_message_db.running_status,
                "created_at": ai_message_db.created_at.isoformat() + "Z" if ai_message_db.created_at else None,
                "updated_at": ai_message_db.updated_at.isoformat() + "Z" if ai_message_db.updated_at else None,
                "deleted_at": ai_message_db.deleted_at.isoformat() + "Z" if ai_message_db.deleted_at else None,
            } if ai_message_db else None,
            "message": "Workflow execution started in background. Use /workflows/listen/{run_id} to track progress."
        }

    except (LimitExceeded, HTTPException):
        raise
    except Exception as e:
        logger.error(f"Failed to start workflow execution: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to start workflow: {str(e)}"
        ) from e


# ==================== Workflow State Management ====================

@router.get("/state/{thread_id}")
async def get_workflow_state(
    thread_id: str,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """
    Get the current state of a workflow execution.

    This endpoint retrieves the latest checkpoint state for a given thread_id.
    The workflow must have been executed with checkpointing enabled.

    Returns:
        - thread_id: Thread ID for the conversation
        - run_id: Unique execution run ID (generated by LangGraph)
        - checkpoint_id: Unique checkpoint ID
        - state: Current state field values
        - next: Next node(s) to be executed
        - metadata: Checkpoint metadata (step, writes, run_id, etc.)
        - pending_writes: Number of pending writes
    """
    try:
        # IDOR guard (CWE-639): the LangGraph checkpoint table has no tenant
        # column, so bind thread_id to the caller's org BEFORE reading any
        # state (channel_values leak full inputs + per-node outputs).
        await assert_thread_in_org(thread_id, user.organization_id)

        from ..services.checkpointer_service import get_checkpointer

        # Get checkpointer
        checkpointer = await get_checkpointer(engine)

        # Get state using thread_id
        config = {"configurable": {"thread_id": thread_id}}

        # Retrieve checkpoint tuple
        checkpoint_tuple = await checkpointer.aget_tuple(config)

        if checkpoint_tuple is None:
            raise HTTPException(
                status_code=404,
                detail=f"No checkpoint found for thread_id: {thread_id}"
            )

        # Extract checkpoint data
        checkpoint_data = checkpoint_tuple.checkpoint
        metadata = checkpoint_tuple.metadata
        pending_writes = checkpoint_tuple.pending_writes

        # Extract run_id from metadata (LangGraph stores it there)
        run_id = metadata.get("run_id") if metadata else None

        logger.info(f"Retrieved state for thread: {thread_id}, run_id: {run_id}")

        return {
            "thread_id": thread_id,
            "run_id": run_id,
            "checkpoint_id": checkpoint_tuple.config.get("configurable", {}).get("checkpoint_id"),
            "state": checkpoint_data.get("channel_values", {}),
            "next": list(checkpoint_tuple.pending_sends) if checkpoint_tuple.pending_sends else [],
            "metadata": metadata,
            "pending_writes": len(pending_writes) if pending_writes else 0
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to retrieve state for thread {thread_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to retrieve workflow state: {str(e)}"
        )


@router.post("/resume/{thread_id}")
async def resume_workflow(
    thread_id: str,
    resume_request: Dict[str, Any],
    background_tasks: BackgroundTasks,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """
    Resume a workflow from an interrupt (returns immediately, workflow continues in background).

    This endpoint supports two modes:
    1. **Database mode**: Provide workflow_id to load workflow schema from database
    2. **Ad-hoc mode**: Provide workflow schema directly in the request

    **Database Mode Example:**
    ```json
    {
        "workflow_id": "550e8400-e29b-41d4-a716-446655440000",
        "resume_value": {"approved": true, "notes": "Approved by manager"},
        "run_id": "6a7b8c9d-1e2f-3g4h-5i6j-7k8l9m0n1o2p"
    }
    ```

    **Ad-hoc Mode Example:**
    ```json
    {
        "workflow": {...original workflow definition...},
        "resume_value": {"approved": true, "notes": "Approved by manager"},
        "run_id": "6a7b8c9d-1e2f-3g4h-5i6j-7k8l9m0n1o2p"
    }
    ```

    **IMPORTANT - Database Mode Rules:**
    - Only workflow schema is loaded from database
    - Database default input and config are IGNORED (resume uses checkpoint state)
    - resume_value is the interrupt response (not default input)
    - thread_id comes from URL parameter (identifies the checkpoint)

    **Required Fields:**
    - resume_value: Value to pass to the interrupt (required)
    - run_id: Run ID of the interrupted workflow (required)
    - Either workflow_id OR workflow schema (required)

    Returns:
        JSON response with status "resumed" (workflow continues in background)
    """
    try:
        # IDOR guard (CWE-639): the thread being resumed must belong to the
        # caller's org — checked FIRST, before any workflow load/parse. The
        # run_id carried in the body is additionally bound below.
        await assert_thread_in_org(thread_id, user.organization_id)

        workflow_id = resume_request.get("workflow_id")
        stream = resume_request.get("stream", True)  # Default to True if not provided

        # ===== DATABASE MODE: Load workflow schema from DB =====
        if workflow_id:
            logger.info(f"Resuming workflow from database: {workflow_id}")

            # Fetch workflow with permission check
            workflow = await get_workflow_with_visibility_check(workflow_id, user, db)

            # ⚠️ CRITICAL: ONLY use workflow schema from DB
            # Do NOT use DB input (state is in checkpoint)
            # Do NOT use DB config (thread_id is from URL parameter)
            workflow_def_dict = workflow.workflow_schema

            logger.info(
                f"DB workflow loaded for resume - "
                f"name: {workflow.name}, "
                f"using checkpoint state (not DB input/config)"
            )

        # ===== AD-HOC MODE: Use workflow from request =====
        else:
            workflow_def_dict = resume_request.get("workflow")
            if not workflow_def_dict:
                raise HTTPException(
                    status_code=400,
                    detail="Either 'workflow_id' or 'workflow' schema must be provided"
                )

            logger.info("Resuming ad-hoc workflow from request")

        # Extract resume value and run_id
        resume_value = resume_request.get("resume_value")
        run_id = resume_request.get("run_id")

        if resume_value is None:
            raise HTTPException(
                status_code=400,
                detail="Missing 'resume_value' in request body"
            )

        if not run_id:
            raise HTTPException(
                status_code=400,
                detail="Missing 'run_id' in request body"
            )

        # Which trigger the paused run entered through, read back from its own row rather than
        # taken from the request. A resume REBUILDS the graph, and the trigger decides that graph:
        # the fired one collapses into `__start__` and the others are pruned away. Letting the
        # caller name it would let a resume continue a checkpoint inside a different graph than the
        # one that paused — the interrupted node might not even exist there. The row is org-scoped,
        # so a foreign run_id reads as absent here and is refused outright a few lines below.
        #
        # Absent row → None, which is still correct for every workflow with one trigger or none.
        # A multi-trigger workflow whose run record is genuinely missing cannot be resumed, and the
        # compile boundary refuses it by name.
        original_trigger_id = None
        if run_id:
            run_row = await get_run_by_run_id(
                db, organization_id=user.organization_id, run_id=run_id
            )
            if run_row:
                original_trigger_id = run_row.get("trigger_node_id")

        # Same gate as /run: a resume rebuilds the graph, so it can fail for the same reasons.
        workflow_def = load_runnable_definition(workflow_def_dict, original_trigger_id)

        logger.info(f"Resuming workflow for thread: {thread_id}, run_id: {run_id}")

        # IDOR guard (CWE-639, cont.): the run carried forward must ALSO belong
        # to the caller's org. Fail-closed (DB-authoritative + Redis fallback)
        # — replaces the prior fail-open check that allowed the resume whenever
        # the Redis status was missing or had no organization_id (aged-out /
        # not-yet-written), which let a foreign run_id be resumed.
        redis_service = await get_redis_service()
        await assert_run_in_org(run_id, user.organization_id, redis_service)

        # Validate that the thread has a checkpoint (workflow was interrupted)
        if workflow_def.config.enable_checkpointing:
            from ..services.checkpointer_service import get_checkpointer
            checkpointer = await get_checkpointer(engine)

            config_for_check = {"configurable": {"thread_id": thread_id}}
            checkpoint_tuple = await checkpointer.aget_tuple(config_for_check)

            if not checkpoint_tuple or not checkpoint_tuple.checkpoint:
                raise HTTPException(
                    status_code=404,
                    detail=f"No checkpoint found for thread_id '{thread_id}'. "
                           f"Make sure you're using the correct thread_id (not run_id) from the original workflow execution."
                )

        # Prepare execution config (use thread_id from URL, not from DB or request)
        config = {
            "configurable": {"thread_id": thread_id},
            "recursion_limit": workflow_def.config.recursion_limit
        }

        # Publish "resumed" event immediately to Redis
        # Note: redis_service already obtained above for org check
        from datetime import datetime, timezone
        resumed_event = {
            "type": "resumed",
            "data": {
                "run_id": run_id,
                "thread_id": thread_id,
                "resume_value": resume_value,
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
        }
        await redis_service.publish_event(run_id, resumed_event)

        # Append resumed event to chat (thread_id = chat_id)
        from ..services.workflow_executor_service import _append_event_to_chat
        await _append_event_to_chat(thread_id, run_id, resumed_event, async_session_maker)

        # Start background task for workflow resumption
        # Note: thread_id = chat_id (guaranteed by our architecture)
        background_tasks.add_task(
            resume_workflow_in_background,
            workflow_def=workflow_def,
            resume_value=resume_value,
            config=config,
            run_id=run_id,
            thread_id=thread_id,
            chat_id=thread_id,  # thread_id = chat_id
            organization_id=user.organization_id,
            user_id=user.user_id,
            db_session_maker=async_session_maker
        )

        logger.info(f"Resume request accepted for run_id: {run_id}")

        # Return immediately
        return {
            "status": "resumed",
            "run_id": run_id,
            "thread_id": thread_id,
            "stream": stream,
            "workflow_source": "database" if workflow_id else "request",
            "message": "Workflow resume started in background. Use /workflows/listen/{run_id} to track progress."
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to resume workflow for thread {thread_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to resume workflow: {str(e)}"
        )


@router.get("/listen/{run_id}")
async def listen_to_workflow(
    run_id: str,
    user: AuthResult = Depends(organization_admin_required)
):
    """
    Listen to workflow execution events via Server-Sent Events (SSE).

    Subscribes to Redis pub/sub events for the given run_id and streams them to the client.
    Multiple clients can listen to the same run_id.

    Args:
        run_id: Unique workflow execution ID
        user: Authenticated user

    Returns:
        StreamingResponse with SSE events

    Event Types:
        - metadata: Initial execution metadata (run_id, thread_id, workflow info)
        - node_update: Node execution update (node name, output)
        - interrupt: Workflow interrupted (interrupt message, value)
        - resumed: Workflow resumed (resume_value)
        - done: Workflow completed successfully
        - error: Workflow execution failed
    """
    try:
        redis_service = await get_redis_service()

        # IDOR guard (CWE-639): only stream a run that belongs to the caller's
        # org. This runs BEFORE subscribe_to_events, so it gates both the
        # buffered-history replay and the live subscription that follow.
        await assert_run_in_org(run_id, user.organization_id, redis_service)

        async def event_generator():
            """Generate SSE events from Redis subscription"""
            try:
                async for event in redis_service.subscribe_to_events(run_id):
                    # Format as SSE event
                    yield f"data: {json.dumps(event)}\n\n"

                    # Stop after terminal event
                    if event.get("type") in ["done", "error"]:
                        break

            except Exception as e:
                logger.error(f"Error in event stream for run_id {run_id}: {e}", exc_info=True)
                # Send error event to client
                error_event = {
                    "type": "error",
                    "message": f"Stream error: {str(e)}"
                }
                yield f"data: {json.dumps(error_event)}\n\n"

        logger.info(f"Client listening to run_id: {run_id}")

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",  # Disable nginx buffering
                "Access-Control-Allow-Origin": "*",  # CORS for SSE
            }
        )

    except HTTPException:
        # Ownership denial (404) and other HTTP errors must propagate as-is,
        # not be masked as a generic 500 by the handler below.
        raise
    except Exception as e:
        logger.error(f"Failed to start listening to run_id {run_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to start event stream: {str(e)}"
        )


@router.post("/cancel/{run_id}")
async def cancel_workflow(
    run_id: str,
    cancel_request: Dict[str, Any] = None,
    user: AuthResult = Depends(organization_admin_required)
):
    """
    Cancel a running workflow execution.

    This endpoint sets a cancellation flag that the workflow executor checks
    between node executions. The workflow will gracefully stop and publish
    a cancellation event.

    Args:
        run_id: Unique workflow run ID to cancel
        cancel_request: Optional request body with reason
        user: Authenticated user

    Request body (optional):
        ```json
        {
            "reason": "User requested cancellation"
        }
        ```

    Returns:
        JSON response confirming cancellation request

    Note:
        - Cancellation is graceful - the current node will complete
        - The workflow will stop before executing the next node
        - A "cancelled" event will be published to Redis
        - Interrupted workflows can still be resumed (cancellation flag is separate)
    """
    try:
        redis_service = await get_redis_service()

        # Get cancellation reason from request body
        reason = "User requested cancellation"
        if cancel_request and "reason" in cancel_request:
            reason = cancel_request["reason"]

        # IDOR guard (CWE-639): only the owning org may cancel this run.
        # Centralized, fail-closed, returns a consistent 404 (does not confirm
        # existence cross-tenant) — replaces the prior fail-open 403 that
        # allowed a cancel when the Redis status had no organization_id.
        await assert_run_in_org(run_id, user.organization_id, redis_service)

        # Re-read the live status to decide cancellability (ownership is
        # already proven above).
        status = await redis_service.get_status(run_id)

        if not status:
            raise HTTPException(
                status_code=404,
                detail=f"No workflow found with run_id '{run_id}'"
            )

        current_status = status.get("status")

        # Can only cancel running or interrupted workflows
        if current_status not in ["running", "interrupted"]:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot cancel workflow with status '{current_status}'. "
                       f"Only running or interrupted workflows can be cancelled."
            )

        # Set cancellation flag in Redis
        await redis_service.set_cancel_flag(run_id, reason)

        logger.info(f"Cancellation requested for run_id {run_id}: {reason}")

        return {
            "status": "cancellation_requested",
            "run_id": run_id,
            "reason": reason,
            "message": "Workflow cancellation has been requested. The workflow will stop gracefully after the current node completes."
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to cancel workflow {run_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to cancel workflow: {str(e)}"
        )


# ==================== Workflow Builder Details ====================

@router.get("/builder/details")
async def get_workflow_builder_details(
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
    node_type: Optional[str] = Query(
        None,
        description="Filter by node type (llm, agent, tool, function, transformer, files, interrupt, if_else, llm_router, loop)"
    ),
    category: Optional[str] = Query(
        None,
        description="Filter by category (for tools: communication, developer-tools, etc. | for functions/transformers: string, array, object, etc.)"
    ),
    integration_name: Optional[str] = Query(
        None,
        description="Filter tools by integration name (e.g., slack, github)"
    )
):
    """
    Get comprehensive workflow builder details for all node types.

    This endpoint returns complete metadata about all available node types,
    their default configurations, output schemas, and available options.
    Response is cached globally for 60 minutes.

    Query parameters:
        - node_type: Filter by node type (llm, agent, tool, function, transformer, files,
          interrupt, if_else, llm_router, loop). Unknown values are rejected with 422.
        - category: Filter by category
        - integration_name: Filter tools by specific integration

    Returns:
        node_types: Object containing all node type definitions with:
            - label: Display name
            - description: What the node does
            - default_schema: Default configuration for new nodes
            - output_schema: Expected output structure
            - Additional type-specific data (providers, integrations, functions, operations, etc.)

        categories: Available categories grouped by type
        counts: Count of items per type
    """
    # Reject a node_type this palette does not serve instead of answering 200 with an empty
    # palette. A frontend asking for a type this backend does not have yet (either side of a
    # deploy) otherwise gets a blank builder and no error anywhere to explain it. The check is
    # deliberately against the PALETTE rather than NodeType even though the two sets are identical
    # today: a type can be added to the enum and validated long before it has a builder entry (both
    # `knowledge` and `guardrails` sat in that state for months), and in that window this must
    # reject rather than serve a type with no configurable fields.
    # Raised BEFORE the try below, whose broad `except Exception` would rewrite a 422 into a 500.
    if node_type is not None and node_type not in NODE_DEFAULT_SCHEMAS:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "UNKNOWN_NODE_TYPE",
                "message": f"node_type '{node_type}' is not served by the workflow builder",
                "valid_node_types": sorted(NODE_DEFAULT_SCHEMAS),
            },
        )

    try:
        # Build cache key with all filters. Bump this version segment on ANY change to the
        # served payload — it is independent of RedisClient._BUILDER_CACHE_VERSION and both must
        # move together, or one of them keeps claiming a shape the response no longer has. There
        # is no EFFECTIVE deploy-time flush — invalidate_workflow_builder_cache is called by
        # sync_workflow_builder_details, but that runs before redis_client.connect() and so
        # returns 0 — and an un-bumped key serves the previous deploy's payload for its full
        # 60-minute TTL.
        # v3 = conditional split into if_else / llm_router / loop.
        cache_key_parts = ["v3"]
        if node_type:
            cache_key_parts.append(f"node:{node_type}")
        if category:
            cache_key_parts.append(f"cat:{category}")
        if integration_name:
            cache_key_parts.append(f"int:{integration_name}")

        # Check Redis cache first (global cache, 60 min TTL). The payload is large (the
        # full tool catalog), so return the cached BYTES directly — skipping json.loads
        # + FastAPI's re-encode, which dominated the warm-cache latency. This is safe
        # because the cache key is FORMAT-VERSIONED (_build_workflow_builder_cache_key):
        # a read only ever returns a blob THIS code wrote (compact, with "cached": true
        # baked in — see the cache write below), so the raw bytes are byte-identical to a
        # fresh response. NOTE: there is no deploy-time invalidation of this cache — the
        # version segment is what prevents serving a prior deploy's stale-format blob.
        cached_raw = await redis_client.get_workflow_builder_cache_raw(
            node_type=":".join(cache_key_parts) if cache_key_parts else None,
            category=None  # We're using node_type param for the full cache key
        )
        if cached_raw:
            return Response(content=cached_raw, media_type="application/json")

        # ==================== Fetch All Data ====================

        # 1. Fetch functions and transformers from workflow_builder_details
        builder_stmt = select(WorkflowBuilderDetail).order_by(
            WorkflowBuilderDetail.node_type,
            WorkflowBuilderDetail.category,
            WorkflowBuilderDetail.display_name
        )

        # Apply category filter for functions/transformers
        if category and node_type in ["function", "transformer"]:
            builder_stmt = builder_stmt.where(WorkflowBuilderDetail.category == category)

        builder_result = await db.execute(builder_stmt)
        builder_details = builder_result.scalars().all()

        functions = []
        transformers = []
        for detail in builder_details:
            item = {
                "name": detail.name,
                "display_name": detail.display_name,
                "description": detail.description,
                "category": detail.category,
                "parameters": detail.parameters,
                "examples": detail.examples,
                "extra_info": detail.extra_info,
            }
            if detail.node_type == "function":
                functions.append(item)
            elif detail.node_type == "transformer":
                transformers.append(item)

        # 2. Fetch tool integrations from integration_catalog
        tools_stmt = select(IntegrationCatalog).where(
            IntegrationCatalog.integration_type == "tool",
            IntegrationCatalog.status == "active"
        ).order_by(IntegrationCatalog.display_name)

        # Apply integration_name filter if provided
        if integration_name:
            tools_stmt = tools_stmt.where(IntegrationCatalog.name == integration_name)

        # Apply category filter for tools (categories is a JSON array)
        if category and node_type == "tool":
            tools_stmt = tools_stmt.where(
                IntegrationCatalog.categories.contains([category])
            )

        tools_result = await db.execute(tools_stmt)
        tools_data = tools_result.scalars().all()

        integrations = []
        tool_categories_set = set()
        for tool in tools_data:
            # Extract categories for the summary
            if tool.categories:
                tool_categories_set.update(tool.categories)

            integrations.append({
                "name": tool.name,
                "display_name": tool.display_name,
                "description": tool.description,
                "logo": tool.logo,
                "categories": tool.categories or [],
                "actions": tool.actions or [],  # Actions include output_schema
            })

        # 3. Fetch LLM providers from integration_catalog
        llms_stmt = select(IntegrationCatalog).where(
            IntegrationCatalog.integration_type == "llm_provider",
            IntegrationCatalog.status == "active"
        ).order_by(IntegrationCatalog.display_name)

        llms_result = await db.execute(llms_stmt)
        llms_data = llms_result.scalars().all()

        providers = []
        for llm in llms_data:
            providers.append({
                "name": llm.name,
                "display_name": llm.display_name,
                "description": llm.description,
                "logo": llm.logo,
                "models": llm.models or [],
            })

        # ==================== Build Response ====================

        # Get unique categories
        function_categories = sorted(list(set(f["category"] for f in functions if f.get("category"))))
        transformer_categories = sorted(list(set(t["category"] for t in transformers if t.get("category"))))
        tool_categories = sorted(list(tool_categories_set))

        # Build node_types response

        # Only include requested node_type if filter is applied, otherwise include all
        include_all = node_type is None

        # Catalogs fetched above, merged into the entries that need one. Everything absent from
        # this map (files, interrupt, if_else, loop) is served from the palette as-is — files
        # because its operand is the org's own files, chosen in the config panel via the Files
        # API rather than from a list shipped with the palette.
        catalog_injections = {
            "llm": {"providers": providers},
            # Agents also use LLM providers, plus a tool list to choose from
            "agent": {"providers": providers, "available_tools": integrations},
            "tool": {"integrations": integrations},
            "function": {"functions": functions},
            "transformer": {"operations": transformers},
            # llm_router picks a model exactly as the llm node does. The pre-split `conditional`
            # entry was never given providers, so its LLM-decision branch had no model list to
            # render at all — part of why LLM routing was never usable.
            "llm_router": {"providers": providers},
            # The evaluator picks a model exactly as the llm node does — it is an LLM call with a
            # known output shape — so it needs the same list to choose from.
            "evaluator": {"providers": providers},
        }

        # Driven off the palette rather than one branch per type: a node type added to
        # NODE_DEFAULT_SCHEMAS is served automatically instead of silently missing from the
        # response until someone remembers to add its branch here.
        #
        # deepcopy, not .copy(): entries nest dicts that are SHARED between palette entries (the
        # loop pieces appear in both `loop` and the deprecated `conditional`), so a shallow copy
        # hands out live references into a module-level structure that outlives the request.
        node_types = {
            name: {**copy.deepcopy(entry), **catalog_injections.get(name, {})}
            for name, entry in NODE_DEFAULT_SCHEMAS.items()
            if include_all or name == node_type
        }

        response_data = {
            "node_types": node_types,
            "categories": {
                "tools": tool_categories,
                "functions": function_categories,
                "transformers": transformer_categories,
            },
            "counts": {
                "integrations": len(integrations),
                "functions": len(functions),
                "transformers": len(transformers),
                "providers": len(providers),
            },
            # Capability flags so the FE can gate optional builder affordances and
            # keep graceful fallbacks for older backends.
            "features": {
                # `{{...nodeId.path}}` array-spread in list params / input_mapping:
                # a spread item splices a referenced array into the surrounding
                # list (vs plain `{{ref}}` which nests it). See workflow_engine
                # resolve_input_mapping.
                "array_spread": True,
            },
        }

        # Cache the response (60 min TTL) as a COMPACT pre-serialized blob with
        # "cached": true baked in, so cache hits can be returned as raw bytes
        # byte-identically to this freshly-serialized response. Compact separators
        # (",", ":") match FastAPI's JSON encoder so hit and miss bytes line up.
        cached_blob = json.dumps(
            {**response_data, "cached": True},
            separators=(",", ":"),
            ensure_ascii=False,
            default=str,
        )
        await redis_client.set_workflow_builder_cache_raw(
            cached_blob,
            node_type=":".join(cache_key_parts) if cache_key_parts else None,
            category=None,
            ttl_seconds=3600  # 60 minutes
        )

        response_data["cached"] = False
        return response_data

    except Exception as e:
        logger.error(f"Failed to get workflow builder details: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to get workflow builder details: {str(e)}"
        )


# ==================== Deployment Endpoints ====================

@router.post("/{workflow_id}/deploy")
async def deploy_workflow(
    workflow_id: str,
    request_data: Dict[str, Any] = {},
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """
    Deploy the current workflow state as an immutable snapshot.

    Creates a new deployment from the current workflow schema and sets it as live.
    Only org_admin can deploy workflows.

    Args:
        workflow_id: UUID of the workflow to deploy
        request_data: Optional body with deployment_note

    Returns:
        Deployment object with id, created_at, etc.
    """
    try:
        await lock_mcp_publication_scope(db, user.organization_id)
        # Validate UUID
        try:
            workflow_uuid = uuid.UUID(workflow_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid workflow_id format")

        # Fetch workflow with permission check
        result = await db.execute(
            select(Workflow).where(
                Workflow.id == workflow_uuid,
                Workflow.organization_id == user.organization_id
            ).with_for_update()
        )
        workflow = result.scalar_one_or_none()

        if not workflow:
            raise HTTPException(status_code=404, detail="Workflow not found")

        # Get the latest deployment version for this workflow
        result = await db.execute(
            select(WorkflowDeployment.version)
            .where(WorkflowDeployment.workflow_id == workflow_uuid)
            .order_by(WorkflowDeployment.created_at.desc())
            .limit(1)
        )
        latest_version = result.scalar_one_or_none()

        # Calculate next version (1.0.0 -> 2.0.0 -> 3.0.0)
        if latest_version:
            try:
                major = int(latest_version.split('.')[0])
                next_version = f"{major + 1}.0.0"
            except (ValueError, IndexError):
                next_version = "1.0.0"
        else:
            next_version = "1.0.0"

        # Create deployment snapshot
        deployment = WorkflowDeployment(
            organization_id=workflow.organization_id,
            workflow_id=workflow.id,
            deployed_by=user.user_id,
            workflow_schema=workflow.workflow_schema,
            name=workflow.name,
            description=workflow.description,
            version=next_version,
            input=workflow.input,
            config=workflow.config,
            deployment_note=request_data.get("deployment_note"),
            schema_image_url=_snapshot_png(request_data.get("schema_image_url"))
        )

        db.add(deployment)
        await db.flush()  # Flush to get the deployment.id

        # Set as live deployment (auto-live)
        workflow.live_deployment_id = deployment.id
        await transition_workflow_publications(
            db,
            organization_id=uuid.UUID(user.organization_id),
            workflow=workflow,
            live_deployment=deployment,
            actor_user_id=uuid.UUID(user.user_id),
            cause="workflow_deployed",
        )

        # A trigger node is a specification; its registration is the thing that actually fires.
        # Reconciled inside this transaction on purpose: a failure takes the deployment down with
        # it, rather than leaving a workflow live with registrations describing a different
        # version of itself.
        from ..services.workflow_trigger_registration import reconcile_workflow_triggers

        trigger_changes = await reconcile_workflow_triggers(
            db,
            organization_id=uuid.UUID(user.organization_id),
            workflow_id=workflow.id,
            schema=deployment.workflow_schema,
            actor_user_id=uuid.UUID(user.user_id),
        )

        await db.commit()
        await db.refresh(deployment)

        logger.info(
            f"Workflow deployed: workflow_id={workflow_id}, "
            f"deployment_id={deployment.id}, deployed_by={user.user_id}"
        )

        return {
            "id": str(deployment.id),
            "workflow_id": str(deployment.workflow_id),
            "name": deployment.name,
            "version": deployment.version,
            "deployment_note": deployment.deployment_note,
            "schema_image_url": deployment.schema_image_url,
            "deployed_by": str(deployment.deployed_by) if deployment.deployed_by else None,
            "created_at": deployment.created_at.isoformat(),
            "is_live": True,
            # Surfaced because a registration nobody was told about is how a workflow ends up
            # running on a timer its author has forgotten they set.
            "trigger_registrations": trigger_changes,
        }

    except HTTPException:
        raise
    except Exception as e:
        _raise_if_mcp_publication_busy(e)
        logger.error(f"Failed to deploy workflow: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to deploy workflow: {str(e)}")


@router.get("/{workflow_id}/deployments")
async def list_deployments(
    workflow_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """
    List all deployments for a workflow.

    Returns deployments ordered by created_at DESC (newest first).
    Indicates which deployment is currently live.

    Args:
        workflow_id: UUID of the workflow
        limit: Max deployments to return (default 20, max 100)
        offset: Pagination offset

    Returns:
        List of deployments with total count
    """
    try:
        # Validate UUID
        try:
            workflow_uuid = uuid.UUID(workflow_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid workflow_id format")

        # Fetch workflow to get live_deployment_id
        result = await db.execute(
            select(Workflow).where(
                Workflow.id == workflow_uuid,
                Workflow.organization_id == user.organization_id
            )
        )
        workflow = result.scalar_one_or_none()

        if not workflow:
            raise HTTPException(status_code=404, detail="Workflow not found")

        live_deployment_id = workflow.live_deployment_id

        # Count total deployments
        count_result = await db.execute(
            select(func.count(WorkflowDeployment.id)).where(
                WorkflowDeployment.workflow_id == workflow_uuid
            )
        )
        total = count_result.scalar()

        # Fetch deployments
        result = await db.execute(
            select(WorkflowDeployment)
            .where(WorkflowDeployment.workflow_id == workflow_uuid)
            .order_by(WorkflowDeployment.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        deployments = result.scalars().all()

        return {
            "deployments": [
                {
                    "id": str(d.id),
                    "name": d.name,
                    "version": d.version,
                    "deployment_note": d.deployment_note,
                    "schema_image_url": d.schema_image_url,
                    "deployed_by": str(d.deployed_by) if d.deployed_by else None,
                    "created_at": d.created_at.isoformat(),
                    "is_live": d.id == live_deployment_id
                }
                for d in deployments
            ],
            "total": total,
            "limit": limit,
            "offset": offset
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to list deployments: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to list deployments: {str(e)}")


@router.get("/{workflow_id}/deployments/{deployment_id}")
async def get_deployment(
    workflow_id: str,
    deployment_id: str,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """
    Get a specific deployment with full workflow_schema.

    Args:
        workflow_id: UUID of the workflow
        deployment_id: UUID of the deployment

    Returns:
        Full deployment object including workflow_schema
    """
    try:
        # Validate UUIDs
        try:
            workflow_uuid = uuid.UUID(workflow_id)
            deployment_uuid = uuid.UUID(deployment_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid UUID format")

        # Fetch workflow to check access and get live_deployment_id
        result = await db.execute(
            select(Workflow).where(
                Workflow.id == workflow_uuid,
                Workflow.organization_id == user.organization_id
            )
        )
        workflow = result.scalar_one_or_none()

        if not workflow:
            raise HTTPException(status_code=404, detail="Workflow not found")

        # Fetch deployment
        result = await db.execute(
            select(WorkflowDeployment).where(
                WorkflowDeployment.id == deployment_uuid,
                WorkflowDeployment.workflow_id == workflow_uuid
            )
        )
        deployment = result.scalar_one_or_none()

        if not deployment:
            raise HTTPException(status_code=404, detail="Deployment not found")

        return {
            "id": str(deployment.id),
            "workflow_id": str(deployment.workflow_id),
            "name": deployment.name,
            "description": deployment.description,
            "version": deployment.version,
            "deployment_note": deployment.deployment_note,
            "schema_image_url": deployment.schema_image_url,
            "deployed_by": str(deployment.deployed_by) if deployment.deployed_by else None,
            "created_at": deployment.created_at.isoformat(),
            "is_live": deployment.id == workflow.live_deployment_id,
            "workflow_schema": deployment.workflow_schema,
            "input": deployment.input,
            "config": deployment.config
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get deployment: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get deployment: {str(e)}")


@router.put("/{workflow_id}/deployments/{deployment_id}/activate")
async def activate_deployment(
    workflow_id: str,
    deployment_id: str,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """
    Activate a deployment (rollback to a previous version).

    Sets the specified deployment as the live version.
    Only org_admin can activate deployments.

    Args:
        workflow_id: UUID of the workflow
        deployment_id: UUID of the deployment to activate

    Returns:
        Success status
    """
    try:
        await lock_mcp_publication_scope(db, user.organization_id)
        # Validate UUIDs
        try:
            workflow_uuid = uuid.UUID(workflow_id)
            deployment_uuid = uuid.UUID(deployment_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid UUID format")

        # Fetch workflow
        result = await db.execute(
            select(Workflow).where(
                Workflow.id == workflow_uuid,
                Workflow.organization_id == user.organization_id
            ).with_for_update()
        )
        workflow = result.scalar_one_or_none()

        if not workflow:
            raise HTTPException(status_code=404, detail="Workflow not found")

        # Verify deployment exists and belongs to this workflow
        result = await db.execute(
            select(WorkflowDeployment).where(
                WorkflowDeployment.id == deployment_uuid,
                WorkflowDeployment.workflow_id == workflow_uuid
            )
        )
        deployment = result.scalar_one_or_none()

        if not deployment:
            raise HTTPException(status_code=404, detail="Deployment not found")

        # Check if already live
        if workflow.live_deployment_id == deployment.id:
            return {
                "success": True,
                "message": "Deployment is already live",
                "deployment_id": str(deployment.id)
            }

        # Update live_deployment_id
        previous_live = workflow.live_deployment_id
        workflow.live_deployment_id = deployment.id
        await transition_workflow_publications(
            db,
            organization_id=uuid.UUID(user.organization_id),
            workflow=workflow,
            live_deployment=deployment,
            actor_user_id=uuid.UUID(user.user_id),
            cause="deployment_activated",
        )

        await db.commit()

        logger.info(
            f"Deployment activated: workflow_id={workflow_id}, "
            f"deployment_id={deployment_id}, previous_live={previous_live}, "
            f"activated_by={user.user_id}"
        )

        return {
            "success": True,
            "message": "Deployment activated successfully",
            "deployment_id": str(deployment.id),
            "previous_live_deployment_id": str(previous_live) if previous_live else None
        }

    except HTTPException:
        raise
    except Exception as e:
        _raise_if_mcp_publication_busy(e)
        logger.error(f"Failed to activate deployment: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to activate deployment: {str(e)}")


@router.delete("/{workflow_id}/deployments/live")
async def deactivate_live_deployment(
    workflow_id: str,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """
    Deactivate the live deployment (use workflow schema directly).

    Sets live_deployment_id to NULL, so /run will use the workflow's
    current schema instead of a deployment snapshot.

    Args:
        workflow_id: UUID of the workflow

    Returns:
        Success status
    """
    try:
        await lock_mcp_publication_scope(db, user.organization_id)
        # Validate UUID
        try:
            workflow_uuid = uuid.UUID(workflow_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid workflow_id format")

        # Fetch workflow
        result = await db.execute(
            select(Workflow).where(
                Workflow.id == workflow_uuid,
                Workflow.organization_id == user.organization_id
            ).with_for_update()
        )
        workflow = result.scalar_one_or_none()

        if not workflow:
            raise HTTPException(status_code=404, detail="Workflow not found")

        previous_live = workflow.live_deployment_id

        if not previous_live:
            return {
                "success": True,
                "message": "No live deployment was active"
            }

        # Clear live_deployment_id
        workflow.live_deployment_id = None
        await transition_workflow_publications(
            db,
            organization_id=uuid.UUID(user.organization_id),
            workflow=workflow,
            live_deployment=None,
            actor_user_id=uuid.UUID(user.user_id),
            cause="deployment_deactivated",
        )

        await db.commit()

        logger.info(
            f"Live deployment deactivated: workflow_id={workflow_id}, "
            f"previous_live={previous_live}, deactivated_by={user.user_id}"
        )

        return {
            "success": True,
            "message": "Live deployment deactivated",
            "previous_live_deployment_id": str(previous_live)
        }

    except HTTPException:
        raise
    except Exception as e:
        _raise_if_mcp_publication_busy(e)
        logger.error(f"Failed to deactivate live deployment: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to deactivate live deployment: {str(e)}"
        )


@router.delete("/{workflow_id}/deployments/{deployment_id}")
async def delete_deployment(
    workflow_id: str,
    deployment_id: str,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """
    Delete a deployment.

    If the deleted deployment is the live deployment:
    - Activates the previous deployment (by created_at)
    - If no previous deployment exists, sets live_deployment_id to NULL

    Only org_admin can delete deployments.

    Args:
        workflow_id: UUID of the workflow
        deployment_id: UUID of the deployment to delete

    Returns:
        Success status with info about new live deployment
    """
    try:
        await lock_mcp_publication_scope(db, user.organization_id)
        # Validate UUIDs
        try:
            workflow_uuid = uuid.UUID(workflow_id)
            deployment_uuid = uuid.UUID(deployment_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid UUID format")

        # Fetch workflow
        result = await db.execute(
            select(Workflow).where(
                Workflow.id == workflow_uuid,
                Workflow.organization_id == user.organization_id
            ).with_for_update()
        )
        workflow = result.scalar_one_or_none()

        if not workflow:
            raise HTTPException(status_code=404, detail="Workflow not found")

        # Fetch deployment to delete
        result = await db.execute(
            select(WorkflowDeployment).where(
                WorkflowDeployment.id == deployment_uuid,
                WorkflowDeployment.workflow_id == workflow_uuid
            )
        )
        deployment = result.scalar_one_or_none()

        if not deployment:
            raise HTTPException(status_code=404, detail="Deployment not found")

        publication_reference = (
            await db.execute(
                select(McpWorkflowTool.id).where(
                    McpWorkflowTool.source_deployment_id == deployment_uuid,
                    McpWorkflowTool.organization_id == user.organization_id,
                ).limit(1)
            )
        ).scalar_one_or_none()
        invocation_reference = (
            await db.execute(
                select(McpInvocation.id)
                .where(
                    McpInvocation.accepted_deployment_id == deployment_uuid,
                    McpInvocation.organization_id == user.organization_id,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if publication_reference is not None or invocation_reference is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "WORKFLOW_RETAINED_BY_MCP_HISTORY",
                    "message": "Deployment is retained by MCP publication history",
                },
            )

        was_live = workflow.live_deployment_id == deployment.id
        new_live_deployment_id = None

        # If this was the live deployment, find the previous one
        if was_live:
            # Find the most recent deployment before this one
            result = await db.execute(
                select(WorkflowDeployment)
                .where(
                    WorkflowDeployment.workflow_id == workflow_uuid,
                    WorkflowDeployment.id != deployment_uuid
                )
                .order_by(WorkflowDeployment.created_at.desc())
                .limit(1)
            )
            previous_deployment = result.scalar_one_or_none()

            if previous_deployment:
                workflow.live_deployment_id = previous_deployment.id
                new_live_deployment_id = previous_deployment.id
                logger.info(
                    f"Activating previous deployment: {previous_deployment.id}"
                )
            else:
                workflow.live_deployment_id = None
                logger.info("No previous deployment, setting live_deployment_id to NULL")

            await transition_workflow_publications(
                db,
                organization_id=uuid.UUID(user.organization_id),
                workflow=workflow,
                live_deployment=previous_deployment,
                actor_user_id=uuid.UUID(user.user_id),
                cause="deployment_deleted",
            )

        # Delete the deployment
        await db.delete(deployment)
        await db.commit()

        logger.info(
            f"Deployment deleted: workflow_id={workflow_id}, "
            f"deployment_id={deployment_id}, was_live={was_live}, "
            f"deleted_by={user.user_id}"
        )

        return {
            "success": True,
            "message": "Deployment deleted successfully",
            "deleted_deployment_id": str(deployment_uuid),
            "was_live": was_live,
            "new_live_deployment_id": str(new_live_deployment_id) if new_live_deployment_id else None
        }

    except HTTPException:
        raise
    except Exception as e:
        _raise_if_mcp_publication_busy(e)
        logger.error(f"Failed to delete deployment: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to delete deployment: {str(e)}"
        )
