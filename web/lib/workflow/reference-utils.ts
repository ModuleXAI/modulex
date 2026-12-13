import type { Node as FlowNode, Edge as FlowEdge } from '@xyflow/react';
import type { BuilderDetailsResponse, ToolDefinition, ToolAction, OutputSchema } from '@/lib/drafts/types';
import { filesOutputSchema } from '@/lib/workflow/files-node';

/**
 * Interface for a node output reference
 */
export interface OutputReference {
  nodeId: string;
  nodeName: string;
  nodeType: string;
  outputSchema?: OutputSchema | Record<string, any>;
  paths: OutputPath[];
  // Tool-specific info for displaying logo
  toolInfo?: {
    integrationName: string;
    serviceName: string;
    logo?: string;
  };
}

/**
 * Interface for a specific output path within a node
 */
export interface OutputPath {
  path: string;           // e.g., "results[0].title"
  fullReference: string;  // e.g., "{{nodeId.results[0].title}}"
  type: string;           // e.g., "string", "array", "object"
  description?: string;
}

/**
 * Find all ancestor nodes that connect TO the target node
 * Uses BFS to traverse edges backwards
 */
export function findAncestorNodes(
  targetNodeId: string,
  nodes: FlowNode[],
  edges: FlowEdge[]
): FlowNode[] {
  const ancestors: FlowNode[] = [];
  const visited = new Set<string>();
  const queue: string[] = [];

  // Find all edges that point TO the target node
  const incomingNodeIds = edges
    .filter(edge => edge.target === targetNodeId)
    .map(edge => edge.source);

  queue.push(...incomingNodeIds);

  while (queue.length > 0) {
    const currentId = queue.shift()!;

    if (visited.has(currentId)) continue;
    visited.add(currentId);

    const node = nodes.find(n => n.id === currentId);
    if (node) {
      // Notes are canvas annotations, not graph nodes, even if a stale legacy
      // edge still mentions one.
      const nodeType = node.data?.nodeType || node.type;
      if (nodeType !== 'start' && nodeType !== 'end' && nodeType !== '__start__' && nodeType !== 'note') {
        ancestors.push(node);
      }

      // Find ancestors of this node
      const parentIds = edges
        .filter(edge => edge.target === currentId)
        .map(edge => edge.source);

      queue.push(...parentIds);
    }
  }

  return ancestors;
}

/**
 * Cache for extractPathsFromSchema to avoid recomputing for same schemas
 */
const schemaPathsCache = new Map<string, OutputPath[]>();

/**
 * Extract all possible paths from an output schema
 */
export function extractPathsFromSchema(
  schema: OutputSchema | Record<string, any> | undefined,
  prefix: string = ''
): OutputPath[] {
  if (!schema) return [];

  // Create cache key from schema and prefix
  const cacheKey = `${JSON.stringify(schema)}_${prefix}`;

  // Check cache first
  if (schemaPathsCache.has(cacheKey)) {
    return schemaPathsCache.get(cacheKey)!;
  }

  const paths: OutputPath[] = [];

  // Add the root path
  if (prefix === '') {
    paths.push({
      path: '',
      fullReference: '',  // Will be filled later with nodeId
      type: schema.type || 'any',
      description: schema.description
    });
  }

  // Handle object properties
  if (schema.properties && typeof schema.properties === 'object') {
    for (const [key, prop] of Object.entries(schema.properties)) {
      const propSchema = prop as Record<string, any>;
      const currentPath = prefix ? `${prefix}.${key}` : key;

      paths.push({
        path: currentPath,
        fullReference: '',  // Will be filled later
        type: propSchema.type || 'any',
        description: propSchema.description
      });

      // Recursively extract nested paths (limit depth to prevent infinite recursion)
      if (propSchema.properties && currentPath.split('.').length < 3) {
        const nestedPaths = extractPathsFromSchema(propSchema, currentPath);
        // Only skip root path (empty string), not the first property
        paths.push(...nestedPaths.filter(p => p.path !== ''));
      }

      // Handle array items
      if (propSchema.type === 'array' && propSchema.items) {
        const arrayPath = `${currentPath}[0]`;
        paths.push({
          path: arrayPath,
          fullReference: '',
          type: propSchema.items.type || 'any',
          description: `First item of ${key}`
        });

        if (propSchema.items.properties && arrayPath.split('.').length < 4) {
          const itemPaths = extractPathsFromSchema(propSchema.items, arrayPath);
          // Only skip root path (empty string), not the first property
          paths.push(...itemPaths.filter(p => p.path !== ''));
        }
      }
    }
  }

  // Handle array items at root level
  if (schema.type === 'array' && schema.items) {
    const arrayPath = prefix ? `${prefix}[0]` : '[0]';
    paths.push({
      path: arrayPath,
      fullReference: '',
      type: schema.items.type || 'any',
      description: 'First item'
    });

    if (schema.items.properties) {
      const itemPaths = extractPathsFromSchema(schema.items, arrayPath);
      // Only skip root path (empty string), not the first property
      paths.push(...itemPaths.filter(p => p.path !== ''));
    }
  }

  // Cache the result before returning
  schemaPathsCache.set(cacheKey, paths);

  return paths;
}

/**
 * Get output schema for a specific node based on its type and config
 */
export function getNodeOutputSchema(
  node: FlowNode,
  builderDetails: BuilderDetailsResponse | null
): OutputSchema | Record<string, any> | undefined {
  const nodeType = node.data?.nodeType || node.type;

  if (!builderDetails?.node_types) return undefined;

  switch (nodeType) {
    case 'llm': {
      // Check if node has a structured_output_schema configured
      const llmConfig = (node.data as Record<string, any>)?.llm_config;
      if (llmConfig?.structured_output_schema) {
        // Use the user-defined structured output schema
        return llmConfig.structured_output_schema;
      }
      // Fall back to default LLM output schema
      return builderDetails.node_types.llm?.output_schema ?? undefined;
    }

    case 'agent': {
      return builderDetails.node_types.agent?.output_schema ?? undefined;
    }

    case 'tool': {
      // For tool nodes, get the specific action's output_schema
      // The tool info is stored in node.data.tool_config.tool
      const toolConfig = (node.data as Record<string, any>)?.tool_config;
      if (!toolConfig?.tool) return undefined;

      const { integration_name, service_name } = toolConfig.tool;
      const availableTools = builderDetails.node_types.tool?.available_tools ||
                            builderDetails.node_types.agent?.available_tools || [];

      const integration = availableTools.find((t: ToolDefinition) => t.name === integration_name);
      if (!integration) return undefined;

      const action = integration.actions?.find((a: ToolAction) => a.name === service_name);
      return action?.output_schema;
    }

    case 'files': {
      // The served schema is a `{ type: 'dynamic', by_operation }` envelope —
      // path extraction only understands properties/items, so the selected
      // operation's arm has to be unwrapped before it is handed over.
      const filesConfig = (node.data as Record<string, any>)?.files_config;
      return filesOutputSchema(builderDetails, filesConfig?.operation);
    }

    case 'function': {
      return builderDetails.node_types.function?.output_schema ?? undefined;
    }

    case 'transformer': {
      return builderDetails.node_types.transformer?.output_schema ?? undefined;
    }

    case 'interrupt': {
      return builderDetails.node_types.interrupt?.output_schema ?? undefined;
    }

    // Both branch-routing types publish `{node_id: {matched_target: ...}}`.
    // Referencing it is optional — the run has already followed the branch —
    // but a downstream node is entitled to read which way it went. The served
    // schema wins; the local fallback covers a backend that predates the split.
    case 'if_else':
    case 'llm_router': {
      const served =
        nodeType === 'if_else'
          ? builderDetails.node_types.if_else
          : builderDetails.node_types.llm_router;
      return (
        served?.output_schema ?? {
          type: 'object',
          description: 'Which branch this node selected',
          properties: {
            matched_target: { type: 'string', description: 'Id of the node the run routed to' },
          },
        }
      );
    }

    case 'loop': {
      // A loop node is replaced by a controller during graph build and stores
      // nothing under its own id — it writes `{loop_id}_iteration` / `_item` /
      // `_results` / `_completed` as top-level state fields instead.
      return undefined;
    }

    case 'conditional': {
      // Pre-split routing node — never produced output under its own id.
      return undefined;
    }

    case 'guardrails': {
      // Guardrails output schema - validation results
      return {
        type: 'object',
        description: 'Guardrails validation result',
        properties: {
          valid: { type: 'boolean', description: 'Whether all validations passed' },
          source: { type: 'string', description: 'Source reference that was validated' },
          validations: {
            type: 'object',
            description: 'Individual validation results',
            properties: {
              json_validation: { type: 'object', nullable: true },
              regex_validation: { type: 'object', nullable: true },
              pii_detection: { type: 'object', nullable: true },
              hallucination_check: { type: 'object', nullable: true },
            },
          },
          original_data: { type: 'any', description: 'Original input data' },
          transformed_data: { type: 'any', description: 'Transformed data (e.g., masked PII)', nullable: true },
          pii_findings: { type: 'array', description: 'List of PII findings', nullable: true },
          blocked: { type: 'boolean', description: 'Whether workflow was blocked', nullable: true },
          error: { type: 'string', description: 'Error message if blocked', nullable: true },
          warning: { type: 'string', description: 'Warning message if on_failure=warn', nullable: true },
          route_to: { type: 'string', description: 'Target node if on_failure=route', nullable: true },
        },
      };
    }

    default: {
      const definition = (builderDetails.node_types as unknown as Record<string, { output_schema?: OutputSchema | null }>)[String(nodeType)];
      return definition?.output_schema ?? undefined;
    }
  }
}

/**
 * Get start node input schema and create reference paths
 */
function getStartNodeReferences(
  nodes: FlowNode[],
  targetNodeId: string,
  edges: FlowEdge[]
): OutputReference | null {
  // Find the start node
  const startNode = nodes.find(n => {
    const nodeType = n.data?.nodeType || n.type;
    return nodeType === 'start' || nodeType === '__start__';
  });

  if (!startNode) return null;

  // Check if start node is an ancestor of target node
  const visited = new Set<string>();
  const queue: string[] = [];

  const incomingNodeIds = edges
    .filter(edge => edge.target === targetNodeId)
    .map(edge => edge.source);
  queue.push(...incomingNodeIds);

  let isConnected = false;
  while (queue.length > 0) {
    const currentId = queue.shift()!;
    if (visited.has(currentId)) continue;
    visited.add(currentId);

    if (currentId === startNode.id) {
      isConnected = true;
      break;
    }

    const parentIds = edges
      .filter(edge => edge.target === currentId)
      .map(edge => edge.source);
    queue.push(...parentIds);
  }

  if (!isConnected) return null;

  // Get input schema from start node config
  const startConfig = (startNode.data as Record<string, any>)?.start_config;
  const inputSchema = startConfig?.input_schema;
  const inputParameters = (startNode.data as Record<string, any>)?.inputParameters as Record<string, any> | undefined;

  const inferJsonType = (value: unknown): string => {
    if (value === null || value === undefined) return 'any';
    if (Array.isArray(value)) return 'array';
    switch (typeof value) {
      case 'string':
        return 'string';
      case 'number':
        return Number.isInteger(value) ? 'integer' : 'number';
      case 'boolean':
        return 'boolean';
      case 'object':
        return 'object';
      default:
        return 'any';
    }
  };

  // Helper to extract value and type from parameter (supports both old and new format)
  const extractParamInfo = (param: any): { value: any; type: string } => {
    if (param && typeof param === 'object' && 'value' in param && 'type' in param) {
      return { value: param.value, type: param.type }; // New format
    }
    return { value: param, type: inferJsonType(param) }; // Old format
  };

  // Extract paths from input schema
  let paths: OutputPath[] = [];

  // Always include the root reference for "full input"
  paths.push({
    path: '',
    fullReference: '{{input}}',
    type: inputSchema?.type || 'object',
    description: inputSchema?.description || 'Workflow input'
  });

  if (inputSchema?.properties) {
    for (const [key, prop] of Object.entries(inputSchema.properties)) {
      const propSchema = prop as Record<string, any>;
      const paramInfo = inputParameters?.[key] ? extractParamInfo(inputParameters[key]) : null;
      paths.push({
        path: key,
        fullReference: `{{${key}}}`,
        type: propSchema.type || paramInfo?.type || 'string',
        description: propSchema.description
      });
    }
  } else if (inputParameters && typeof inputParameters === 'object') {
    for (const key of Object.keys(inputParameters)) {
      const paramInfo = extractParamInfo(inputParameters[key]);
      paths.push({
        path: key,
        fullReference: `{{${key}}}`,
        type: paramInfo.type,
        description: undefined
      });
    }
  }

  // If still nothing (shouldn't happen because we add root), keep a safe fallback
  if (paths.length === 0) {
    paths = [
      {
        path: '',
        fullReference: '{{input}}',
        type: 'any',
        description: 'Workflow input'
      }
    ];
  }

  return {
    nodeId: 'input',
    nodeName: 'Workflow Input',
    nodeType: 'start',
    paths
  };
}

/**
 * Extract loop state field references from edges
 * Returns OutputReference objects for loop iteration variables
 */
function getLoopStateReferences(
  targetNodeId: string,
  nodes: FlowNode[],
  edges: FlowEdge[]
): OutputReference[] {
  const loopRefs: OutputReference[] = [];
  const seenLoopIds = new Set<string>();

  // Find all loop edges that could affect this node
  edges.forEach(edge => {
    if (!edge.data?.isLoop || !edge.data?.loopConfig) return;

    const loopConfig = edge.data.loopConfig as {
      loop_id: string;
      mode: string;
      body_target?: string;
    };

    const loopId = loopConfig.loop_id;
    if (seenLoopIds.has(loopId)) return;

    // Check if target node is the body node or a descendant of the body node
    const bodyTarget = loopConfig.body_target;
    if (!bodyTarget) return;

    // Check if this node is the body target or connected from it
    const isInLoopBody = targetNodeId === bodyTarget ||
      isNodeDescendantOf(targetNodeId, bodyTarget, edges);

    // Also check if this is the source node (for exit node references)
    const sourceNode = edge.source;
    const isExitContext = isNodeDescendantOf(targetNodeId, sourceNode, edges);

    if (isInLoopBody || isExitContext) {
      seenLoopIds.add(loopId);

      // Base loop state fields (available in all modes)
      const paths: OutputPath[] = [
        {
          path: 'iteration',
          fullReference: `{{${loopId}_iteration}}`,
          type: 'integer',
          description: 'Current iteration index (0-based)'
        },
        {
          path: 'completed',
          fullReference: `{{${loopId}_completed}}`,
          type: 'boolean',
          description: 'Whether loop has finished'
        },
        {
          path: 'results',
          fullReference: `{{${loopId}_results}}`,
          type: 'array',
          description: 'Accumulated results (if accumulate=true)'
        }
      ];

      // FOREACH-specific fields
      if (loopConfig.mode === 'foreach') {
        paths.push(
          {
            path: 'item',
            fullReference: `{{${loopId}_item}}`,
            type: 'any',
            description: 'Current item from collection'
          },
          {
            path: 'index',
            fullReference: `{{${loopId}_index}}`,
            type: 'integer',
            description: 'Current index in collection'
          },
          {
            path: 'collection_size',
            fullReference: `{{${loopId}_collection_size}}`,
            type: 'integer',
            description: 'Total items in collection'
          }
        );
      }

      loopRefs.push({
        nodeId: loopId,
        nodeName: `Loop: ${loopId}`,
        nodeType: 'loop',
        paths
      });
    }
  });

  return loopRefs;
}

/**
 * Check if a node is a descendant of another node
 */
function isNodeDescendantOf(
  nodeId: string,
  ancestorId: string,
  edges: FlowEdge[]
): boolean {
  const visited = new Set<string>();
  const queue: string[] = [ancestorId];

  while (queue.length > 0) {
    const current = queue.shift()!;
    if (visited.has(current)) continue;
    visited.add(current);

    // Find all nodes that this node connects to
    const outgoingEdges = edges.filter(e => e.source === current && !e.data?.isCycleEdge);
    for (const edge of outgoingEdges) {
      if (edge.target === nodeId) return true;
      if (edge.target) queue.push(edge.target);
    }
  }

  return false;
}

/**
 * Get all available output references for a target node
 * This returns all ancestor nodes with their output schemas and extractable paths
 * Also includes start node inputs as references and loop state fields
 */
export function getAvailableOutputsForNode(
  targetNodeId: string,
  nodes: FlowNode[],
  edges: FlowEdge[],
  builderDetails: BuilderDetailsResponse | null
): OutputReference[] {
  const outputs: OutputReference[] = [];

  // Add start node inputs first
  const startNodeRefs = getStartNodeReferences(nodes, targetNodeId, edges);
  if (startNodeRefs) {
    outputs.push(startNodeRefs);
  }

  // Add loop state field references
  const loopRefs = getLoopStateReferences(targetNodeId, nodes, edges);
  outputs.push(...loopRefs);

  // Add ancestor nodes
  const ancestors = findAncestorNodes(targetNodeId, nodes, edges);

  for (const ancestor of ancestors) {
    const nodeType = ancestor.data?.nodeType || ancestor.type || 'unknown';
    const nodeName = ancestor.data?.label || ancestor.id;
    const outputSchema = getNodeOutputSchema(ancestor, builderDetails);

    // Extract paths from schema
    let paths = extractPathsFromSchema(outputSchema);

    if (nodeType === 'evaluator') {
      const criteria = ((ancestor.data as Record<string, any>).evaluator_config?.criteria || []) as Array<{ name?: unknown }>;
      for (const criterion of criteria) {
        const name = typeof criterion.name === 'string' ? criterion.name.trim() : '';
        if (!name) continue;
        const path = `scores.${name}`;
        if (!paths.some((candidate) => candidate.path === path)) {
          paths.push({
            path,
            fullReference: '',
            type: 'number',
            description: `Score for ${name}`,
          });
        }
      }
    }

    // Fill in the full references with node ID
    paths = paths.map(p => ({
      ...p,
      fullReference: p.path ? `{{${ancestor.id}.${p.path}}}` : `{{${ancestor.id}}}`
    }));

    // If no schema or no paths, add a generic reference
    if (paths.length === 0) {
      paths = [{
        path: '',
        fullReference: `{{${ancestor.id}}}`,
        type: 'any',
        description: `Full output from ${nodeName}`
      }];
    }

    // Get tool info for tool nodes
    let toolInfo: OutputReference['toolInfo'] = undefined;
    if (nodeType === 'tool' && builderDetails) {
      const toolConfig = (ancestor.data as Record<string, any>)?.tool_config;
      if (toolConfig?.tool) {
        const { integration_name, service_name } = toolConfig.tool;
        const availableTools = builderDetails.node_types?.tool?.available_tools ||
                              builderDetails.node_types?.agent?.available_tools || [];
        const integration = availableTools.find((t: ToolDefinition) => t.name === integration_name);
        toolInfo = {
          integrationName: integration_name,
          serviceName: service_name,
          logo: integration?.logo
        };
      }
    }

    outputs.push({
      nodeId: ancestor.id,
      nodeName: String(nodeName),
      nodeType: String(nodeType),
      outputSchema,
      paths,
      toolInfo
    });
  }

  return outputs;
}
