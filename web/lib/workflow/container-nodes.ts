import type { Node } from "@xyflow/react";
import { CONTAINER_NODE_TYPES } from "@/lib/workflow/layout-geometry";

export function isContainerNode(node: Pick<Node, "data"> | string): boolean {
  const type = typeof node === "string" ? node : node.data.nodeType;
  return CONTAINER_NODE_TYPES.has(String(type ?? ""));
}

export function sortContainersFirst<T extends Pick<Node, "data">>(nodes: T[]): T[] {
  return [...nodes].sort((left, right) => Number(isContainerNode(right)) - Number(isContainerNode(left)));
}

export function absoluteNodePosition(
  node: Pick<Node, "id" | "parentId" | "position">,
  nodes: Array<Pick<Node, "id" | "parentId" | "position">>,
): { x: number; y: number } {
  let x = node.position.x;
  let y = node.position.y;
  let parentId = node.parentId;
  const seen = new Set([node.id]);

  while (parentId && !seen.has(parentId)) {
    seen.add(parentId);
    const parent = nodes.find((candidate) => candidate.id === parentId);
    if (!parent) break;
    x += parent.position.x;
    y += parent.position.y;
    parentId = parent.parentId;
  }

  return { x, y };
}

export function reparentNode(
  node: Node,
  parent: Node | null,
  nodes: Node[],
  absolutePosition = absoluteNodePosition(node, nodes),
): Node {
  const data = { ...node.data, parent_id: parent?.id };
  if (!parent) {
    const { parentId: _parentId, extent: _extent, ...rest } = node;
    return { ...rest, position: absolutePosition, data };
  }

  const parentPosition = absoluteNodePosition(parent, nodes);
  return {
    ...node,
    parentId: parent.id,
    extent: "parent",
    position: {
      x: absolutePosition.x - parentPosition.x,
      y: absolutePosition.y - parentPosition.y,
    },
    data,
  };
}

export function unparentContainerMembers(nodes: Node[], containerId: string): Node[] {
  return nodes.map((node) =>
    node.parentId === containerId
      ? reparentNode(node, null, nodes, absoluteNodePosition(node, nodes))
      : node,
  );
}
