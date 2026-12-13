// Mirror of the measuring half of `_layout_body` in py/app/services/workflow_layout.py, plus the
// member branches of `_width_of` / `_height_of`. A container is sized from the members it holds, so
// the canvas can draw the right box before any layout round trip — and while the composer is still
// streaming members in, when there is no server answer to wait for.

import type { Workflow } from "@/lib/api/workflows";
import {
  CONTAINER_MIN_HEIGHT,
  CONTAINER_MIN_WIDTH,
  CONTAINER_NODE_TYPES,
  CONTAINER_PADDING_X,
  CONTAINER_PADDING_Y,
  MEMBER_NODE_WIDTH,
  NODE_MIN_HEIGHT,
  NON_GRAPH_NODE_TYPES,
  estimateHeight,
} from "@/lib/workflow/layout-geometry";

type SchemaNode = NonNullable<Workflow["workflow_schema"]>["nodes"][number];

export interface ContainerSize {
  width: number;
  height: number;
}

export function memberHeight(node: Pick<SchemaNode, "render_height">): number {
  // A member is drawn as a compact card — badge, name, handles, and none of its config rows — so
  // zero visible rows is the truth about it rather than a guess. Counting config rows here would
  // ask for a box hundreds of pixels taller than the cards the canvas actually draws.
  return node.render_height
    ? Math.max(NODE_MIN_HEIGHT, Math.trunc(node.render_height))
    : estimateHeight(0);
}

export function containerSizeFromMembers(
  members: readonly Pick<SchemaNode, "type" | "x" | "y" | "render_height">[],
): ContainerSize {
  const sized = members.filter((member) => !NON_GRAPH_NODE_TYPES.has(member.type));
  if (!sized.length) return { width: CONTAINER_MIN_WIDTH, height: CONTAINER_MIN_HEIGHT };

  const right = Math.max(...sized.map((member) => (member.x ?? 0) + MEMBER_NODE_WIDTH));
  const bottom = Math.max(...sized.map((member) => (member.y ?? 0) + memberHeight(member)));

  return {
    width: Math.max(CONTAINER_MIN_WIDTH, Math.trunc(right + CONTAINER_PADDING_X / 2)),
    height: Math.max(CONTAINER_MIN_HEIGHT, Math.trunc(bottom + CONTAINER_PADDING_Y / 2)),
  };
}

export function deriveContainerSizes(
  nodes: readonly SchemaNode[],
): Record<string, ContainerSize> {
  const membersByParent = new Map<string, SchemaNode[]>();
  for (const node of nodes) {
    if (!node.parent_id) continue;
    const siblings = membersByParent.get(node.parent_id);
    if (siblings) siblings.push(node);
    else membersByParent.set(node.parent_id, [node]);
  }

  return Object.fromEntries(
    nodes
      .filter((node) => CONTAINER_NODE_TYPES.has(node.type))
      .map((node) => [node.id, containerSizeFromMembers(membersByParent.get(node.id) ?? [])]),
  );
}
