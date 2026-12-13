import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils/index";
import { Handle, Position } from "@xyflow/react";
import type { ComponentProps } from "react";
import {
  NODE_MIN_HEIGHT,
  NODE_WIDTH,
  sourcePortOffset,
  targetPortOffset,
} from "@/lib/workflow/layout-geometry";

// Kept exported: workflow-canvas.tsx still imports this type. The multi-handle
// rendering path it described was removed as dead — the redesigned conditional
// node renders path rows (node-path-handle) instead of sourceHandles.
export type SourceHandle = {
  id: string;
  label?: string;
  position?: number; // 0-100 percentage from top
  connected?: boolean; // Whether this handle has an edge connected
};

export type HandleDirection = 'horizontal' | 'vertical';

export type NodeSourcePort = {
  id: string;
  branchIndex?: number;
  isConnectable?: boolean;
};

export type NodeProps = ComponentProps<typeof Card> & {
  handles: {
    target: boolean;
    source: boolean;
  };
  handleDirection?: HandleDirection;
  sourcePorts?: NodeSourcePort[];
  nodeHeight?: number;
  nodeWidth?: number;
};

export const Node = ({
  handles,
  handleDirection = 'horizontal',
  sourcePorts,
  nodeHeight = NODE_MIN_HEIGHT,
  nodeWidth = NODE_WIDTH,
  className,
  style,
  ...props
}: NodeProps) => {
  const targetPosition = handleDirection === 'vertical' ? Position.Top : Position.Left;
  const sourcePosition = handleDirection === 'vertical' ? Position.Bottom : Position.Right;
  const ports = sourcePorts?.length ? sourcePorts : handles.source ? [{ id: "out" }] : [];
  // Vertical ports spread along the node's width, so every port has to know how
  // many share the edge — without the count they all collapse onto the centre.
  const portGeometry = { orientation: handleDirection, nodeWidth, portCount: ports.length || 1 };

  return (
    <Card
      className={cn(
        "node-container relative size-full h-auto gap-0 rounded p-0 overflow-visible",
        className
      )}
      style={{ minHeight: NODE_MIN_HEIGHT, width: NODE_WIDTH, ...style }}
      {...props}
    >
      {handles.target && (
        <Handle
          id="in"
          position={targetPosition}
          type="target"
          style={
            handleDirection === "vertical"
              ? { left: targetPortOffset("in", { orientation: handleDirection, nodeWidth }) }
              : { top: targetPortOffset("in") }
          }
        />
      )}
      {ports.map((port) => {
        const offset = sourcePortOffset(port.id, nodeHeight, port.branchIndex, portGeometry);
        return (
          <Handle
            key={port.id}
            type="source"
            position={sourcePosition}
            id={port.id}
            isConnectable={port.isConnectable}
            data-source-port={port.id}
            style={handleDirection === "vertical" ? { left: offset } : { top: offset }}
          />
        );
      })}
      {props.children}
    </Card>
  );
};

// The header / body / footer are plain slotted divs rather than Card sub-parts:
// Direction-04 spacing, borders, and the body hairline are owned by the
// `.node-container > [data-slot="node-*"]` rules in app/globals.css, so the
// primitives here carry only layout (flex) and stay free of the padding/border
// fights that Card's p-6 defaults caused.
export type NodeHeaderProps = ComponentProps<"div">;

export const NodeHeader = ({ className, ...props }: NodeHeaderProps) => (
  <div data-slot="node-header" className={cn("flex items-center gap-[5px]", className)} {...props} />
);

export type NodeTitleProps = ComponentProps<"div">;

export const NodeTitle = ({ className, ...props }: NodeTitleProps) => (
  <div
    data-slot="node-title"
    className={cn("text-[12px] font-medium leading-[18px] truncate", className)}
    {...props}
  />
);

export type NodeDescriptionProps = ComponentProps<"div">;

export const NodeDescription = ({ className, ...props }: NodeDescriptionProps) => (
  <div
    data-slot="node-description"
    className={cn("text-[11px] leading-tight text-muted-foreground truncate", className)}
    {...props}
  />
);

export type NodeContentProps = ComponentProps<"div">;

export const NodeContent = ({ className, ...props }: NodeContentProps) => (
  <div data-slot="node-body" className={cn(className)} {...props} />
);

export type NodeFooterProps = ComponentProps<"div">;

export const NodeFooter = ({ className, ...props }: NodeFooterProps) => (
  <div data-slot="node-footer" className={cn("flex items-center gap-1.5", className)} {...props} />
);
