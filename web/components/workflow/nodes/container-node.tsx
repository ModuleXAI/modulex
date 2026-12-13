"use client";

import { memo, useEffect } from "react";
import { MoreVertical, Pencil, Trash2 } from "lucide-react";
import { useInternalNode, useUpdateNodeInternals } from "@xyflow/react";
import { Node } from "@/components/ai-elements/node";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useNodeContext } from "@/contexts/node-contexts";
import { cn } from "@/lib/utils";
import {
  CONTAINER_HEADER_HEIGHT,
  CONTAINER_MIN_HEIGHT,
  CONTAINER_MIN_WIDTH,
} from "@/lib/workflow/layout-geometry";
import { getNodeTypeMeta } from "@/lib/workflow/node-type-meta";

export const ContainerNode = memo(function ContainerNode({
  id,
  data,
  selected,
}: {
  id: string;
  data: Record<string, unknown>;
  selected?: boolean;
}) {
  const internalNode = useInternalNode(id);
  const { isViewOnly, onDelete, onEdit } = useNodeContext();

  // See universal-node: handle bounds are cached, and both the edge anchor and
  // the snap zone read that cache.
  const updateNodeInternals = useUpdateNodeInternals();
  useEffect(() => {
    const frame = requestAnimationFrame(() => updateNodeInternals(id));
    return () => cancelAnimationFrame(frame);
  }, [id, data.port_orientation, updateNodeInternals]);
  const meta = getNodeTypeMeta("loop");
  const height = internalNode?.measured.height ?? CONTAINER_MIN_HEIGHT;
  const width = internalNode?.measured.width ?? CONTAINER_MIN_WIDTH;
  const description = "Repeats the same body in sequence.";

  return (
    <Node
      handles={{ target: true, source: false }}
      handleDirection={data.port_orientation === "vertical" ? "vertical" : "horizontal"}
      sourcePorts={[
        { id: "exit", isConnectable: false },
        { id: "body", isConnectable: false },
        { id: "error", isConnectable: false },
      ]}
      nodeHeight={height}
      nodeWidth={width}
      data-node-state={selected ? "selected" : undefined}
      className={cn(
        "border-dashed bg-card/55 transition-[box-shadow,border-color] duration-200",
        selected && "border-primary",
      )}
      style={{ width: "100%", height: "100%", minHeight: CONTAINER_MIN_HEIGHT }}
    >
      <div
        className="flex items-center gap-2 border-b border-border px-3"
        style={{ height: CONTAINER_HEADER_HEIGHT }}
      >
        <span className="flex size-7 items-center justify-center rounded-md bg-(--nt-logic-bg) text-(--nt-logic-fg)">
          <meta.icon size={15} strokeWidth={1.5} aria-hidden="true" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-[12px] font-medium text-foreground">
            {String(data.label || meta.label)}
          </p>
          <p className="truncate text-[11px] text-muted-foreground">{description}</p>
        </div>
        {!isViewOnly && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button
                type="button"
                aria-label="Container actions"
                className="nodrag nopan flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:bg-muted focus-visible:text-foreground"
              >
                <MoreVertical size={15} strokeWidth={1.5} />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-40">
              {onEdit && (
                <DropdownMenuItem onSelect={() => onEdit(id)}>
                  <Pencil size={14} strokeWidth={1.5} />
                  Configure
                </DropdownMenuItem>
              )}
              <DropdownMenuSeparator />
              <DropdownMenuItem variant="destructive" onSelect={() => onDelete(id)}>
                <Trash2 size={14} strokeWidth={1.5} />
                Delete container
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
    </Node>
  );
});
