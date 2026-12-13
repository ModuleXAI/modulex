import { ReactFlow, type ReactFlowProps } from "@xyflow/react";
import { cn } from "@/lib/utils";
import type { ReactNode } from "react";
import "@xyflow/react/dist/style.css";

type CanvasProps = ReactFlowProps & {
  children?: ReactNode;
  panOnDrag?: boolean;
};

export const Canvas = ({ children, fitView, panOnDrag = false, className, ...props }: CanvasProps) => (
  <ReactFlow
    deleteKeyCode={["Backspace", "Delete"]}
    fitView={fitView}
    panOnDrag={panOnDrag}
    panOnScroll
    selectionOnDrag={!panOnDrag}
    zoomOnDoubleClick={true}
    minZoom={0.2}
    className={cn(
      // Owner ruling 2026-07-18: the builder canvas is square along its top
      // (the header seam) but keeps the shell's 8px arc at its BOTTOM
      // corners — .react-flow's native overflow:hidden makes this clip.
      "rounded-b-md",
      panOnDrag && "pan-mode-active",
      className
    )}
    {...props}
  >
    <style>{`
      .pan-mode-active,
      .pan-mode-active .react-flow__pane,
      .pan-mode-active .react-flow__viewport,
      .pan-mode-active .react-flow__renderer {
        cursor: grab !important;
      }
      .pan-mode-active:active,
      .pan-mode-active:active .react-flow__pane,
      .pan-mode-active .react-flow__pane:active,
      .pan-mode-active.dragging,
      .pan-mode-active.dragging .react-flow__pane {
        cursor: grabbing !important;
      }
    `}</style>
    {children}
  </ReactFlow>
);
