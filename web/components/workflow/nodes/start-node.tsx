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

// Trigger node (G7vC7DcawAEI4Up reference): blue Trigger tab, title-only
// header, description in a white field row, input parameters as chips.
export const StartNode = memo(({ id, data }: { id: string; data: any }) => {
  const { isCompactNode, selectedNodeId } = useNodeSelectionContext();
  const { isRunning } = useNodeExecutionContext();
  // Same [data-node-state] selection contract as UniversalNode (globals.css).
  const isSelected = selectedNodeId === id && !isRunning;
  const paramNames = Object.keys(data.inputParameters || {});
  return (
    <div className="relative group">
      <NodeTypeBadge type="start" selected={isSelected} compact={isCompactNode} />
      <Node
        handles={data.handles}
        data-node-state={isSelected ? "selected" : undefined}
        data-compact={isCompactNode ? "true" : undefined}
        className="relative"
      >
        <NodeHeader>
          <NodeTitle className={cn("flex-1", isCompactNode && "text-[11px]")}>
            {data.label || "Start"}
          </NodeTitle>
        </NodeHeader>
        <NodeContent>
          <div className="mt-[10px] rounded-[7px] border border-(--node-row-border) bg-(--node-row-bg) px-2.5 py-2">
            <p className={cn("text-[12.4px] font-medium leading-[17.4px] tracking-[-0.014em] text-(--node-text-3)", isCompactNode ? "line-clamp-2" : "line-clamp-4")}>
              {data.description || "Starts this workflow. Input parameters are passed to the next steps."}
            </p>
          </div>
          {paramNames.length > 0 && (
            <div className="mt-[10px] flex flex-wrap items-center gap-1.5">
              {paramNames.slice(0, 3).map((name) => (
                <span
                  key={name}
                  className="inline-flex h-[21px] max-w-full items-center rounded-[7px] border border-(--node-chip-border) bg-(--node-chip-bg) px-[6px] font-mono text-[10px] text-foreground"
                >
                  <span className="truncate">{name}</span>
                </span>
              ))}
              {paramNames.length > 3 && (
                <span className="text-[10.4px] text-(--node-meta-fg)">+{paramNames.length - 3}</span>
              )}
            </div>
          )}
        </NodeContent>
      </Node>
    </div>
  );
});

StartNode.displayName = "StartNode";
