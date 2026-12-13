"use client";

import {
  Node,
  NodeContent,
  NodeHeader,
  NodeTitle,
} from "@/components/ai-elements/node";
import { NodeTypeBadge } from "@/components/workflow/nodes/node-type-badge";
import {
  useNodeExecutionContext,
  useNodeSelectionContext,
} from "@/contexts/node-contexts";
import { cn } from "@/lib/utils";
import { memo } from "react";

// Output node: green Output tab, title-only header, description field row.
export const EndNode = memo(({ id, data }: { id: string; data: any }) => {
  const { isCompactNode, selectedNodeId } = useNodeSelectionContext();
  const { isRunning } = useNodeExecutionContext();
  // Same [data-node-state] selection contract as UniversalNode (globals.css).
  const isSelected = selectedNodeId === id && !isRunning;
  return (
    <div className="relative group">
      <NodeTypeBadge type="end" selected={isSelected} compact={isCompactNode} />
      <Node
        handles={data.handles}
        data-node-state={isSelected ? "selected" : undefined}
        data-compact={isCompactNode ? "true" : undefined}
        className="relative"
      >
        <NodeHeader>
          <NodeTitle className={cn("flex-1", isCompactNode && "text-[11px]")}>
            {data.label || "End"}
          </NodeTitle>
        </NodeHeader>
        <NodeContent>
          <div className="mt-[10px] rounded-[7px] border border-(--node-row-border) bg-(--node-row-bg) px-2.5 py-2">
            <p className="text-[12.4px] font-medium leading-[17.4px] tracking-[-0.014em] text-(--node-text-3)">
              {data.description || "Workflow completes and returns the final output."}
            </p>
          </div>
        </NodeContent>
      </Node>
    </div>
  );
});

EndNode.displayName = "EndNode";
