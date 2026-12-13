"use client";

import { cn } from "@/lib/utils/index";
import { Controls as ControlsPrimitive, ControlButton, useReactFlow } from "@xyflow/react";
import type { FitViewOptions } from "@xyflow/react";
import { useWorkflowResponsive } from "@/hooks/use-workflow-responsive";
import { Hand, Plus, Minus, Maximize, Lock, Unlock } from "lucide-react";
import { useCallback } from "react";
import type { ComponentProps } from "react";
import { track } from "@/lib/analytics";

export type ControlsProps = Omit<ComponentProps<typeof ControlsPrimitive>, 'showZoom' | 'showFitView' | 'showInteractive'> & {
  panMode?: boolean;
  onPanModeChange?: (enabled: boolean) => void;
  interactive?: boolean;
  onInteractiveChange?: (enabled: boolean) => void;
  // Options for the fit button (e.g. per-side padding excluding a canvas
  // overlay); omitted → plain fitView().
  fitViewOptions?: FitViewOptions;
};

export const Controls = ({
  className,
  panMode = false,
  onPanModeChange,
  interactive = true,
  onInteractiveChange,
  fitViewOptions,
  ...props
}: ControlsProps) => {
  const { isMobile } = useWorkflowResponsive();
  const { zoomIn, zoomOut, fitView } = useReactFlow();

  const handleZoomIn = useCallback(() => {
    zoomIn();
    track('workflow_canvas_tool_used', { tool: 'zoom_in' });
  }, [zoomIn]);

  const handleZoomOut = useCallback(() => {
    zoomOut();
    track('workflow_canvas_tool_used', { tool: 'zoom_out' });
  }, [zoomOut]);

  const handleFitView = useCallback(() => {
    fitView(fitViewOptions);
    track('workflow_canvas_tool_used', { tool: 'fit' });
  }, [fitView, fitViewOptions]);

  return (
    <ControlsPrimitive
      showZoom={false}
      showFitView={false}
      showInteractive={false}
      className={cn(
        "overflow-hidden rounded-md border border-border bg-background shadow-xs",
        // Responsive padding and gap
        isMobile ? "p-0.5 gap-0" : "p-1 gap-1",
        "[&>button]:rounded [&>button]:border-none [&>button]:bg-transparent [&>button]:text-foreground [&>button]:transition-colors",
        "[&>button:hover]:bg-accent",
        "[&>button>svg]:fill-current [&>button>svg]:text-foreground",
        // Smaller buttons on mobile
        isMobile && "[&>button]:h-5 [&>button]:w-5",
        className
      )}
      {...props}
    >
      {/* Pan/Move button - first/top */}
      <ControlButton
        onClick={() => { onPanModeChange?.(!panMode); track('workflow_canvas_tool_used', { tool: 'pan' }); }}
        title={panMode ? "Pan mode active (click to disable)" : "Enable pan mode (drag to move canvas)"}
        aria-label={panMode ? 'Disable pan mode' : 'Enable pan mode'}
        aria-pressed={panMode}
        className={cn(
          panMode && "bg-primary! text-primary-foreground! [&>svg]:text-primary-foreground!"
        )}
      >
        <Hand size={14} strokeWidth={1.5} className="fill-none! stroke-current" aria-hidden="true" />
      </ControlButton>

      {/* Zoom In */}
      <ControlButton onClick={handleZoomIn} title="Zoom in" aria-label="Zoom in">
        <Plus size={14} strokeWidth={1.5} aria-hidden="true" />
      </ControlButton>

      {/* Zoom Out */}
      <ControlButton onClick={handleZoomOut} title="Zoom out" aria-label="Zoom out">
        <Minus size={14} strokeWidth={1.5} aria-hidden="true" />
      </ControlButton>

      {/* Fit View */}
      <ControlButton onClick={handleFitView} title="Fit view" aria-label="Fit view">
        <Maximize size={14} strokeWidth={1.5} aria-hidden="true" />
      </ControlButton>

      {/* Interactive Toggle */}
      <ControlButton
        onClick={() => { onInteractiveChange?.(!interactive); track('workflow_canvas_tool_used', { tool: 'lock' }); }}
        title={interactive ? "Lock canvas" : "Unlock canvas"}
        aria-label={interactive ? 'Lock canvas' : 'Unlock canvas'}
        aria-pressed={!interactive}
      >
        {interactive ? (
          <Unlock size={14} strokeWidth={1.5} aria-hidden="true" />
        ) : (
          <Lock size={14} strokeWidth={1.5} aria-hidden="true" />
        )}
      </ControlButton>
    </ControlsPrimitive>
  );
};
