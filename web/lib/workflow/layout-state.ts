import type { Node } from "@xyflow/react";
import { sortContainersFirst } from "@/lib/workflow/container-nodes";

interface LayoutState {
  positions: Record<string, { x: number; y: number }>;
  container_sizes: Record<string, { width: number; height: number }>;
}

export function measuredNodeHeights(nodes: Node[]): Record<string, number> {
  return Object.fromEntries(
    nodes.flatMap((node) => {
      const height = node.measured?.height;
      return node.id !== "__start__" && height && Number.isFinite(height)
        ? [[node.id, Math.round(height)]]
        : [];
    }),
  );
}

export function measuredNodeWidths(nodes: Node[]): Record<string, number> {
  return Object.fromEntries(
    nodes.flatMap((node) => {
      const width = node.measured?.width;
      return node.id !== "__start__" && width && Number.isFinite(width)
        ? [[node.id, Math.round(width)]]
        : [];
    }),
  );
}

export function applyWorkflowLayout(nodes: Node[], layout: LayoutState): Node[] {
  return sortContainersFirst(nodes.map((node) => {
    const position = layout.positions[node.id];
    const size = layout.container_sizes[node.id];
    return {
      ...node,
      ...(position ? { position } : {}),
      ...(size ? { style: { ...node.style, width: size.width, height: size.height } } : {}),
    };
  }));
}
