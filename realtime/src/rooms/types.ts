import type { NodeSchema, EdgeSchema } from '../types/socket.js';
import type { StateSchema } from '../services/stateSchemaService.js';

export interface RoomUser {
  id: string;
  name: string;
  email: string;
  color: string;
  cursorNodeId: string | null;
  lockedNodeId: string | null;
  isIdle: boolean;
  connectedAt: Date;
  lastActivity: Date;
}

export interface PendingPatch {
  version: number;
  userId: string;
  patches: unknown[];
  timestamp: Date;
}

export interface WorkflowSchema {
  nodes: NodeSchema[];
  edges: EdgeSchema[];
  state_schema: StateSchema;
  input_parameters?: Record<string, { value: unknown; type: string }>;
  // Canvas position of the virtual START node (`__start__`). It is never in
  // nodes[], so its x/y live here as a flat, top-level field. Optional: absent
  // on workflows created before this feature; persisted as
  // `workflow_schema.start_position`.
  start_position?: { x: number; y: number };
  metadata: {
    name: string;
    description: string;
    version: string;
    tags: string[];
  };
}

// Full schema as stored in DB (workflow_schema column)
export interface FullWorkflowSchema {
  input: Record<string, unknown>;    // Input parameters
  config: Record<string, unknown>;   // Workflow config
  stream: Record<string, unknown>;   // Stream settings
  workflow: WorkflowSchema;          // Inner workflow (nodes, edges, etc.)
}

export interface WorkflowRoomState {
  workflowId: string;
  organizationId: string;
  currentVersion: number;
  fullSchema: FullWorkflowSchema | null;  // Full schema (input, config, stream, workflow)
  users: Map<string, RoomUser>;
  nodeLocks: Map<string, string>; // nodeId -> userId
  pendingPatches: PendingPatch[];
  lastSavedAt: Date | null;
  createdAt: Date;
}
