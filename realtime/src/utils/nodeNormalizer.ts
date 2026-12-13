import type { NodeSchema, NodeType } from '../types/socket.js';

/**
 * Mapping of node types to their config key names
 */
const CONFIG_KEYS: Record<NodeType, string> = {
  tool: 'tool_config',
  llm: 'llm_config',
  agent: 'agent_config',
  if_else: 'if_else_config',
  llm_router: 'llm_router_config',
  // NOTE: for a `loop` node, config.loop_config IS the LoopConfig object. The
  // legacy `conditional` loop variant nested it one level deeper, inside
  // conditional_config.loop_config. See getLoopConfig() in workflowRoom.
  loop: 'loop_config',
  // DEPRECATED — see NodeType. Pre-split combined routing type.
  conditional: 'conditional_config',
  transformer: 'transformer_config',
  function: 'function_config',
  interrupt: 'interrupt_config',
  guardrails: 'guardrails_config',
  knowledge: 'knowledge_config',
  files: 'files_config',
  note: 'note_config',
  response: 'response_config',
  evaluator: 'evaluator_config',
  wait: 'wait_config',
  memory: 'memory_config',
  // NOT `workflow_config`: that would read as the config of the whole document rather than of a
  // node that runs another workflow.
  workflow: 'sub_workflow_config',
  manual_trigger: 'manual_trigger_config',
  schedule_trigger: 'schedule_trigger_config',
  webhook_trigger: 'webhook_trigger_config',
  api_trigger: 'api_trigger_config',
};

/**
 * Node types whose config holds routing information (branch targets, routes,
 * loop wiring) that edge connect/disconnect and node delete must patch.
 *
 * Mirrors ROUTING_NODE_TYPES in the backend's workflow_schemas.py, plus the
 * deprecated `conditional` alias.
 */
const ROUTING_NODE_TYPES = new Set<NodeType>(['if_else', 'llm_router', 'loop', 'conditional']);

/**
 * Get the config key for a node type
 */
export function getConfigKeyForType(type: NodeType): string | undefined {
  return CONFIG_KEYS[type];
}

/**
 * The config key holding a node's routing configuration, or null for node types
 * that do not route.
 *
 * Every JSON-Patch path that touches routing must be built from this, never from
 * a hardcoded 'conditional_config': a hardcoded path against a migrated node
 * resolves to nothing in the database (fast-json-patch runs with validate=true)
 * and takes the whole save batch down with it.
 */
export function getRoutingConfigKeyForType(type: NodeType | undefined): string | null {
  if (!type || !ROUTING_NODE_TYPES.has(type)) return null;
  return CONFIG_KEYS[type];
}

const ROUTING_CONFIG_KEYS: ReadonlySet<string> = new Set(
  Array.from(ROUTING_NODE_TYPES, (type) => CONFIG_KEYS[type])
);

/**
 * Is this config key one of the four routing config keys?
 *
 * Used to scope the mismatched-config-key guard (see
 * WorkflowRoom.applyWorkflowPatches) to the keys involved in the conditional
 * split, so it can never drop a legitimate patch for a non-routing node type.
 */
export function isRoutingConfigKey(configKey: string): boolean {
  return ROUTING_CONFIG_KEYS.has(configKey);
}

/**
 * Normalize node config structure.
 * Ensures config is always in node.config.{type}_config format.
 * Removes duplicate root-level configs.
 *
 * @example
 * // Before: { id: '1', type: 'tool', tool_config: {...}, config: {} }
 * // After:  { id: '1', type: 'tool', config: { tool_config: {...} } }
 */
export function normalizeNodeConfig(node: NodeSchema): NodeSchema {
  const configKey = CONFIG_KEYS[node.type];
  if (!configKey) return node;

  // Create a copy to avoid mutation
  const normalized = { ...node };

  // Ensure config object exists
  if (!normalized.config) {
    normalized.config = {};
  } else {
    // Deep clone config to avoid mutation
    normalized.config = JSON.parse(JSON.stringify(normalized.config));
  }

  // Check if config exists at root level (legacy/incorrect format)
  const nodeAsRecord = normalized as unknown as Record<string, unknown>;
  const rootConfig = nodeAsRecord[configKey];

  if (rootConfig && typeof rootConfig === 'object') {
    // If config.{type}_config doesn't exist, move root config there
    if (!normalized.config[configKey]) {
      normalized.config[configKey] = rootConfig;
    }
    // Remove root-level config
    delete nodeAsRecord[configKey];
  }

  return normalized;
}

/**
 * The map, exposed for the parity test that checks it against the backend's registry. Exported
 * rather than re-declared in the test, or the test would verify a copy of the copy.
 */
export const CONFIG_KEYS_FOR_TEST: Record<string, string> = CONFIG_KEYS;

/**
 * Normalize updates object for node update operations.
 * If root-level {type}_config exists, moves it to config.{type}_config.
 *
 * @param updates - The updates object from NodeUpdateEvent
 * @param nodeType - The type of the node being updated
 * @returns Normalized updates object
 */
export function normalizeNodeUpdates(
  updates: Record<string, unknown>,
  nodeType: NodeType
): Record<string, unknown> {
  const configKey = CONFIG_KEYS[nodeType];
  if (!configKey) return updates;

  // Check if root-level config key exists in updates
  const rootTypeConfig = updates[configKey];
  if (!rootTypeConfig || typeof rootTypeConfig !== 'object') {
    return updates;
  }

  // Create normalized updates
  const normalized = { ...updates };

  // Move root-level config to config.{type}_config
  const existingConfig = (normalized.config as Record<string, unknown>) || {};
  normalized.config = {
    ...existingConfig,
    [configKey]: rootTypeConfig,
  };

  // Remove root-level config key
  delete normalized[configKey];

  return normalized;
}

/**
 * Normalize all nodes in a workflow.
 * Useful when loading workflow from DB or external sync.
 */
export function normalizeWorkflowNodes(nodes: NodeSchema[]): NodeSchema[] {
  return nodes.map(normalizeNodeConfig);
}

/**
 * Validate node has proper config structure.
 * Returns validation errors if any.
 */
export function validateNodeConfig(node: NodeSchema): string[] {
  const errors: string[] = [];
  const configKey = CONFIG_KEYS[node.type];

  if (!configKey) {
    errors.push(`Unknown node type: ${node.type}`);
    return errors;
  }

  // Check for root-level config (should not exist)
  const nodeAsRecord = node as unknown as Record<string, unknown>;
  if (nodeAsRecord[configKey]) {
    errors.push(`Node ${node.id} has ${configKey} at root level instead of inside config`);
  }

  // Check config exists
  if (!node.config) {
    errors.push(`Node ${node.id} missing config object`);
  } else if (!node.config[configKey]) {
    // This is a warning, not an error - new nodes may not have config yet
    // errors.push(`Node ${node.id} missing config.${configKey}`);
  }

  return errors;
}

/**
 * Check if a node needs normalization (has root-level type config)
 */
export function needsNormalization(node: NodeSchema): boolean {
  const configKey = CONFIG_KEYS[node.type];
  if (!configKey) return false;

  const nodeAsRecord = node as unknown as Record<string, unknown>;
  return configKey in nodeAsRecord;
}
