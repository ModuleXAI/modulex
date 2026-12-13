import type { NodeSchema } from '../types/socket.js';

export interface StateSchemaField {
  type: string;
  description: string;
  required?: boolean;
  reducer?: string;
}

export interface StateSchema {
  fields: Record<string, StateSchemaField>;
}

/**
 * Generate state_schema from nodes and input parameters
 */
export function generateStateSchema(
  nodes: NodeSchema[],
  inputParameters: Record<string, { type: string; value: unknown }>
): StateSchema {
  const fields: Record<string, StateSchemaField> = {};

  // 1. Add input parameters (required: true)
  for (const [key, param] of Object.entries(inputParameters)) {
    fields[key] = {
      type: param.type,
      description: `Input parameter: ${key}`,
      required: true,
    };
  }

  // 2. Add output field for each node
  for (const node of nodes) {
    // Skip __start__ node
    if (node.id === '__start__') continue;

    if (node.type === 'agent') {
      fields[node.id] = {
        type: 'array',
        description: `Output from ${node.name}`,
        reducer: 'add',
      };
    } else {
      fields[node.id] = {
        type: 'string',
        description: `Output from ${node.name}`,
      };
    }
  }

  return { fields };
}

/**
 * Create state schema field for a new node
 */
export function createNodeStateField(node: NodeSchema): StateSchemaField {
  if (node.type === 'agent') {
    return {
      type: 'array',
      description: `Output from ${node.name}`,
      reducer: 'add',
    };
  }
  return {
    type: 'string',
    description: `Output from ${node.name}`,
  };
}

/**
 * Update state schema field when node name changes
 */
export function updateNodeStateFieldDescription(
  field: StateSchemaField,
  newName: string
): StateSchemaField {
  return {
    ...field,
    description: `Output from ${newName}`,
  };
}
