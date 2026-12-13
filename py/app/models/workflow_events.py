"""
Workflow Event Models

Pydantic models for Redis streaming events published during workflow execution.
All events are published to Redis channels for real-time monitoring.
"""
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List, Literal, Union
from datetime import datetime


# ==================== Base Event Model ====================

class BaseWorkflowEvent(BaseModel):
    """Base model for all workflow events"""
    type: str = Field(..., description="Event type identifier")
    run_id: str = Field(..., description="Unique workflow execution run ID")
    thread_id: Optional[str] = Field(None, description="Thread ID for stateful workflows")
    timestamp: Optional[str] = Field(None, description="Event timestamp (ISO format)")


# ==================== Metadata Event ====================

class WorkflowMetadataEventData(BaseModel):
    """Metadata event data structure"""
    workflow_name: str = Field(..., description="Name of the workflow")
    workflow_version: str = Field(..., description="Version of the workflow")
    workflow_type: Literal["llm", "workflow"] = Field(..., description="Workflow type: 'llm' for simple LLM chat, 'workflow' for complex workflows")
    workflow_description: Optional[str] = Field(None, description="Workflow description")
    run_id: str = Field(..., description="Unique execution run ID")
    thread_id: Optional[str] = Field(None, description="Thread ID if stateful")
    total_nodes: Optional[int] = Field(None, description="Total number of nodes in workflow")
    entry_point: Optional[str] = Field(None, description="Entry point node ID")


class WorkflowMetadataEvent(BaseWorkflowEvent):
    """
    Published at workflow start with metadata information.
    Event type: 'metadata'
    """
    type: Literal["metadata"] = "metadata"
    data: WorkflowMetadataEventData = Field(..., description="Metadata information")


# ==================== Node Update Event ====================

class WorkflowNodeUpdateEvent(BaseWorkflowEvent):
    """
    Published when a node completes execution.
    Event type: 'node_update'

    Note: Fields are at root level, no 'data' wrapper.
    """
    type: Literal["node_update"] = "node_update"
    node_id: str = Field(..., description="ID of the node that executed")
    node_type: str = Field(..., description="Type of node (llm, agent, tool, etc.)")
    status: Literal["started", "completed", "error"] = Field(..., description="Node execution status")
    output: Optional[Dict[str, Any]] = Field(None, description="Node output (state updates)")
    error: Optional[str] = Field(None, description="Error message if status='error'")
    execution_time_ms: Optional[float] = Field(None, description="Node execution time in milliseconds")


# ==================== Interrupt Event ====================

class InterruptEventData(BaseModel):
    """Interrupt event data structure"""
    node_id: str = Field(..., description="ID of the interrupt node")
    message: str = Field(..., description="Human-readable interrupt message")
    state: Dict[str, Any] = Field(..., description="Current workflow state")
    resume_instructions: Optional[str] = Field(None, description="Instructions for resuming")


class WorkflowInterruptEvent(BaseWorkflowEvent):
    """
    Published when workflow hits an interrupt node (human-in-the-loop).
    Event type: 'interrupt'
    """
    type: Literal["interrupt"] = "interrupt"
    data: InterruptEventData = Field(..., description="Interrupt information")


# ==================== Error Event ====================

class ErrorEventData(BaseModel):
    """Error event data structure"""
    error_message: str = Field(..., description="Error message")
    error_type: Optional[str] = Field(None, description="Error type/class")
    node_id: Optional[str] = Field(None, description="Node ID where error occurred")
    stack_trace: Optional[str] = Field(None, description="Full stack trace")


class WorkflowErrorEvent(BaseWorkflowEvent):
    """
    Published when workflow encounters an error.
    Event type: 'error'
    """
    type: Literal["error"] = "error"
    data: ErrorEventData = Field(..., description="Error information")


# ==================== Done Event ====================

class WorkflowDoneEvent(BaseWorkflowEvent):
    """
    Published when workflow completes successfully.
    Event type: 'done'

    Note: Fields are at root level, no 'data' wrapper.
    """
    type: Literal["done"] = "done"
    final_state: Dict[str, Any] = Field(..., description="Final workflow state")
    steps_executed: int = Field(..., description="Total number of steps executed")
    total_execution_time_ms: Optional[float] = Field(None, description="Total execution time")


# ==================== Cancelled Event ====================

class WorkflowCancelledEvent(BaseWorkflowEvent):
    """
    Published when workflow is cancelled by user.
    Event type: 'cancelled'

    Note: Fields are at root level, no 'data' wrapper.
    """
    type: Literal["cancelled"] = "cancelled"
    reason: str = Field(default="User requested cancellation", description="Cancellation reason")
    cancelled_at_node: Optional[str] = Field(None, description="Node ID where cancellation occurred")
    partial_state: Optional[Dict[str, Any]] = Field(None, description="State at cancellation time")


# ==================== Union Type for All Events ====================

WorkflowEvent = Union[
    WorkflowMetadataEvent,
    WorkflowNodeUpdateEvent,
    WorkflowInterruptEvent,
    WorkflowErrorEvent,
    WorkflowDoneEvent,
    WorkflowCancelledEvent
]


# ==================== Event Type Registry ====================

EVENT_TYPE_MAP = {
    "metadata": WorkflowMetadataEvent,
    "node_update": WorkflowNodeUpdateEvent,
    "interrupt": WorkflowInterruptEvent,
    "error": WorkflowErrorEvent,
    "done": WorkflowDoneEvent,
    "cancelled": WorkflowCancelledEvent,
}


def parse_workflow_event(event_dict: Dict[str, Any]) -> WorkflowEvent:
    """
    Parse a raw event dictionary into the appropriate Pydantic model.

    Args:
        event_dict: Raw event dictionary from Redis

    Returns:
        Parsed event model instance

    Raises:
        ValueError: If event type is unknown
        ValidationError: If event structure is invalid
    """
    event_type = event_dict.get("type")

    if event_type not in EVENT_TYPE_MAP:
        raise ValueError(f"Unknown event type: {event_type}")

    event_class = EVENT_TYPE_MAP[event_type]
    return event_class(**event_dict)


# ==================== TypeScript Type Generation Helpers ====================

def get_typescript_types() -> str:
    """
    Generate TypeScript type definitions for frontend integration.

    Returns:
        TypeScript type definitions as string
    """
    return """
// Auto-generated TypeScript types for workflow events

export type EventType = "metadata" | "node_update" | "interrupt" | "error" | "done" | "cancelled";

export interface BaseWorkflowEvent {
  type: EventType;
  run_id: string;
  thread_id?: string;
  timestamp?: string;
}

export interface WorkflowMetadataEventData {
  workflow_name: string;
  workflow_version: string;
  workflow_type: "llm" | "workflow";
  workflow_description?: string;
  run_id: string;
  thread_id?: string;
  total_nodes?: number;
  entry_point?: string;
}

export interface WorkflowMetadataEvent extends BaseWorkflowEvent {
  type: "metadata";
  data: WorkflowMetadataEventData;
}

export interface WorkflowNodeUpdateEvent extends BaseWorkflowEvent {
  type: "node_update";
  node_id: string;
  node_type: string;
  status: "started" | "completed" | "error";
  output?: Record<string, any>;
  error?: string;
  execution_time_ms?: number;
}

export interface InterruptEventData {
  node_id: string;
  message: string;
  state: Record<string, any>;
  resume_instructions?: string;
}

export interface WorkflowInterruptEvent extends BaseWorkflowEvent {
  type: "interrupt";
  data: InterruptEventData;
}

export interface ErrorEventData {
  error_message: string;
  error_type?: string;
  node_id?: string;
  stack_trace?: string;
}

export interface WorkflowErrorEvent extends BaseWorkflowEvent {
  type: "error";
  data: ErrorEventData;
}

export interface WorkflowDoneEvent extends BaseWorkflowEvent {
  type: "done";
  final_state: Record<string, any>;
  steps_executed: number;
  total_execution_time_ms?: number;
}

export interface WorkflowCancelledEvent extends BaseWorkflowEvent {
  type: "cancelled";
  reason: string;
  cancelled_at_node?: string;
  partial_state?: Record<string, any>;
}

export type WorkflowEvent =
  | WorkflowMetadataEvent
  | WorkflowNodeUpdateEvent
  | WorkflowInterruptEvent
  | WorkflowErrorEvent
  | WorkflowDoneEvent
  | WorkflowCancelledEvent;
"""
