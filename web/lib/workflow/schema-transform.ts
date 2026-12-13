// Modified for the self-hosted version of ModuleX.
import type { Edge as FlowEdge, Node as FlowNode } from "@xyflow/react";
import type { Workflow } from "@/lib/api/workflows";
import type { JoinedEvent } from "@/lib/websocket/types";
import { sortContainersFirst } from "@/lib/workflow/container-nodes";
import { deriveContainerSizes, type ContainerSize } from "@/lib/workflow/container-size";
import { CONTAINER_NODE_TYPES } from "@/lib/workflow/layout-geometry";
import {
  isBranchRoutingType,
  isLoopType,
  routingConfigKey,
} from "@/lib/workflow/routing-node";
import { isConnectableNodeType, nodeHandles } from "@/lib/workflow/node-capabilities";

export { routingConfigKey, isBranchRoutingType, isLoopType };

type SchemaNode = NonNullable<Workflow["workflow_schema"]>["nodes"][number];

export type { ContainerSize } from "@/lib/workflow/container-size";

import { isBackEdge, normalizePortOrientation } from "@/lib/workflow/port-orientation";

export { normalizePortOrientation };

function extractConfigs(node: Record<string, unknown>): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  const config = (node.config && typeof node.config === "object" && !Array.isArray(node.config)
    ? node.config : {}) as Record<string, unknown>;
  for (const [key, value] of Object.entries(config)) {
    if (key.endsWith("_config") && value !== undefined && value !== null) result[key] = value;
  }
  // Live edits write config.<type>_config. Earlier imports can also carry a
  // stale root-level copy, a sole root field, or unwrapped settings.
  if (typeof node.type === "string") {
    const key = node.type === "workflow" ? "sub_workflow_config" : `${node.type}_config`;
    const flat = !(key in config) && Object.keys(config).length ? config : undefined;
    const value = config[key] ?? node[key] ?? flat;
    if (value !== undefined && value !== null) result[key] = value;
  }
  return result;
}

export function extractNodeIdsFromExpression(expression: string, nodeIds: string[]): string[] {
  return nodeIds.filter(
    (nodeId) => expression.includes(`'${nodeId}'`) || expression.includes(`"${nodeId}"`),
  );
}

export function transformJoinedEventToWorkflow(data: JoinedEvent): Workflow {
  const { workflowId, workflow } = data;
  const targets = new Set(workflow.edges.map((edge) => edge.target));
  const sources = new Set(workflow.edges.map((edge) => edge.source));
  const entryPoint =
    workflow.nodes.find((node) => !targets.has(node.id))?.id || workflow.nodes[0]?.id || "";

  return {
    id: workflowId,
    name: workflow.metadata?.name || "Untitled Workflow",
    description: workflow.metadata?.description,
    version: workflow.metadata?.version,
    tags: workflow.metadata?.tags,
    input: workflow.inputParameters as Record<string, unknown>,
    workflow_schema: {
      metadata: {
        name: workflow.metadata?.name || "Untitled Workflow",
        description: workflow.metadata?.description,
        version: workflow.metadata?.version,
        tags: workflow.metadata?.tags,
      },
      state_schema: workflow.state_schema as { fields: Record<string, unknown> },
      nodes: workflow.nodes.map((node) => ({
        id: node.id,
        type: node.type,
        name: node.name,
        description: node.description,
        enabled: node.enabled,
        x: node.x,
        y: node.y,
        parent_id: node.parent_id,
        port_orientation: node.port_orientation,
        render_height: node.render_height,
        ...extractConfigs(node as unknown as Record<string, unknown>),
      })),
      edges: workflow.edges.map((edge) => ({
        source: edge.source,
        target: edge.target || null,
        source_port: edge.source_port,
        ...(edge.condition && { condition: edge.condition }),
        ...(edge.edge_type && { edge_type: edge.edge_type }),
        ...(edge.route_map && { route_map: edge.route_map }),
      })),
      entry_point: entryPoint,
      ...(workflow.start_position ? { start_position: workflow.start_position } : {}),
    },
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
  };
}

function schemaNodeData(node: SchemaNode): Record<string, unknown> {
  return {
    label: node.name || node.id,
    description: node.description || "",
    nodeType: node.type,
    handles: nodeHandles(node.type),
    enabled: node.enabled !== false,
    parent_id: node.parent_id,
    port_orientation: normalizePortOrientation(node.port_orientation),
    render_height: node.render_height,
    ...extractConfigs(node as unknown as Record<string, unknown>),
  };
}

export function transformWorkflowSchemaToReactFlow(
  workflow: Workflow,
  containerSizes: Record<string, ContainerSize> = {},
): { nodes: FlowNode[]; edges: FlowEdge[] } {
  const schema = workflow.workflow_schema;
  if (!schema || !Array.isArray(schema.nodes)) return { nodes: [], edges: [] };

  // Sizes from a layout response win — they are measured after real placement. Without one, the box
  // still has to fit its members, which is every load and every composer update.
  const derivedSizes = deriveContainerSizes(schema.nodes);

  const nodes = sortContainersFirst(
    schema.nodes
      .filter((node) => node.id !== "__start__")
      .map<FlowNode>((node) => {
        const parentId = node.parent_id || undefined;
        const isContainer = CONTAINER_NODE_TYPES.has(node.type);
        const containerSize = containerSizes[node.id] ?? derivedSizes[node.id];
        return {
          id: node.id,
          type: node.type,
          position: { x: node.x ?? 0, y: node.y ?? 0 },
          data: schemaNodeData(node),
          connectable: isConnectableNodeType(node.type),
          ...(parentId ? { parentId, extent: "parent" as const } : {}),
          ...(isContainer
            ? { style: { width: containerSize.width, height: containerSize.height } }
            : {}),
        };
      }),
  );

  const nodeById = new Map(schema.nodes.map((node) => [node.id, node]));
  const schemaEdges = Array.isArray(schema.edges) ? schema.edges : [];
  const edges = schemaEdges.flatMap<FlowEdge>((edge, index) => {
    if (!edge.target) return [];
    const sourceNode = nodeById.get(edge.source);
    const targetNode = nodeById.get(edge.target);
    const backEdge = isBackEdge(sourceNode, targetNode);
    const sourceHandle = edge.source_port || "out";

    return [
      {
        id: `edge-${edge.source}-${sourceHandle}-${edge.target}-${index}`,
        source: edge.source,
        sourceHandle,
        target: edge.target,
        // The node's only input Handle declares id="in", so an edge that leaves
        // this null never resolves to it. ReactFlow then falls back to a position
        // that happens to sit near a horizontal node's left edge and nowhere near
        // a vertical node's top — a loaded edge would detach the moment its
        // target was flipped. onConnect has always written "in"; this is the
        // stored-edge path catching up.
        targetHandle: "in",
        type: backEdge ? "smoothstep" : "default",
        data: {
          ...(edge.condition ? { condition: edge.condition } : {}),
          ...(edge.route_map ? { route_map: edge.route_map } : {}),
          source_port: sourceHandle,
          isBackEdge: backEdge,
          ...(sourceHandle !== "out" ? { branchName: sourceHandle } : {}),
        },
      },
    ];
  });

  return { nodes, edges };
}

export function normalizeNodesAndEdges(nodes: FlowNode[], edges: FlowEdge[]) {
  return {
    nodes: nodes
      .filter((node) => node.id !== "__start__")
      .map((node) => ({
        id: node.id,
        type: node.type,
        position: {
          x: Math.round(node.position.x),
          y: Math.round(node.position.y),
        },
        parentId: node.parentId,
        data: node.data,
      })),
    edges: edges.map((edge) => ({
      id: edge.id,
      source: edge.source,
      sourceHandle: edge.sourceHandle,
      target: edge.target,
      data: edge.data,
    })),
  };
}

export function projectFlowEdgesForSave(
  edges: FlowEdge[],
  containerIds: ReadonlySet<string>,
): Array<{ source: string; target: string; source_port: string }> {
  return edges
    .filter((edge) => !containerIds.has(edge.source))
    .map((edge) => ({
      source: edge.source,
      target: edge.target,
      source_port: edge.sourceHandle || String(edge.data?.source_port || "out"),
    }));
}
