"use client";

import { memo, useState, useCallback, useRef, useEffect } from "react";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import { ReferencesPanel } from "@/components/workflow/references-panel";
import { Link2, ChevronUp } from "lucide-react";
import { cn } from "@/lib/utils";
import type { OutputReference } from "@/lib/workflow/reference-utils";

export interface InspectorConnectionsProps {
  availableOutputs: OutputReference[];
  defaultOpen?: boolean;
  className?: string;
}

function InspectorConnectionsComponent({
  availableOutputs,
  defaultOpen = false,
  className,
}: InspectorConnectionsProps) {
  const [isOpen, setIsOpen] = useState(defaultOpen);
  const [panelHeight, setPanelHeight] = useState(180);
  const [isResizing, setIsResizing] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const startY = useRef(0);
  const startHeight = useRef(0);

  const hasOutputs = availableOutputs.length > 0;

  // Count total references
  const totalReferenceCount = availableOutputs.reduce(
    (acc, output) => acc + (output.paths?.length || 0),
    0
  );

  // Handle resize
  const handleMouseDown = useCallback(
    (e: React.MouseEvent) => {
      e.preventDefault();
      setIsResizing(true);
      startY.current = e.clientY;
      startHeight.current = panelHeight;
    },
    [panelHeight]
  );

  useEffect(() => {
    const handleMouseMove = (e: MouseEvent) => {
      if (!isResizing) return;
      const delta = startY.current - e.clientY;
      const newHeight = Math.min(Math.max(100, startHeight.current + delta), 400);
      setPanelHeight(newHeight);
    };

    const handleMouseUp = () => {
      setIsResizing(false);
    };

    if (isResizing) {
      document.addEventListener("mousemove", handleMouseMove);
      document.addEventListener("mouseup", handleMouseUp);
      document.body.style.cursor = "ns-resize";
      document.body.style.userSelect = "none";
    }

    return () => {
      document.removeEventListener("mousemove", handleMouseMove);
      document.removeEventListener("mouseup", handleMouseUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    };
  }, [isResizing]);

  const expanded = isOpen && hasOutputs;

  return (
    <div
      ref={containerRef}
      className={cn(
        "relative shrink-0 border-t border-(--peek-footer-border) bg-(--peek-footer-bg)",
        className
      )}
    >
      {/* Resize handle — grab pill straddling the drawer's top edge */}
      {expanded && (
        <div
          onMouseDown={handleMouseDown}
          className={cn(
            "absolute top-0 left-0 right-0 h-3 -mt-1.5 z-10",
            "flex items-center justify-center cursor-ns-resize group"
          )}
        >
          <div
            className={cn(
              "w-10 h-0.5 rounded-full bg-muted-foreground/40",
              "group-hover:bg-muted-foreground/60 transition-colors duration-150",
              isResizing && "bg-muted-foreground/60"
            )}
          />
        </div>
      )}

      <Collapsible open={expanded} onOpenChange={setIsOpen}>
        {/* Header — pinned 40px bar (41px with the container's top border) */}
        <CollapsibleTrigger
          disabled={!hasOutputs}
          className={cn(
            "flex h-10 w-full items-center justify-between px-5",
            "transition-colors cursor-pointer",
            hasOutputs
              ? "hover:bg-(--peek-bg)/60 focus-visible:bg-(--peek-bg)/60"
              : "cursor-default opacity-60"
          )}
        >
          <div className="flex items-center gap-2">
            <Link2
              size={14}
              strokeWidth={1.5}
              className="text-(--peek-muted)"
              aria-hidden="true"
            />
            <span className="text-sm font-medium text-foreground">
              Connections
            </span>
            <span className="text-xs font-normal tabular-nums text-(--peek-muted)">
              {totalReferenceCount}
            </span>
          </div>
          <ChevronUp
            size={15}
            strokeWidth={1.5}
            className={cn(
              "text-(--peek-muted) transition-transform duration-200",
              expanded && "rotate-180"
            )}
            aria-hidden="true"
          />
        </CollapsibleTrigger>

        {/* Content */}
        <CollapsibleContent>
          <div className="border-t border-(--field-toolbar-border) bg-(--peek-bg) px-3 pt-2 pb-2">
            {/* Hint text */}
            <div className="mb-1.5 px-0.5 text-xs text-(--peek-muted)">
              {"Drag into a field or type @ or {{"}
            </div>

            {/* References panel */}
            <ReferencesPanel
              outputs={availableOutputs}
              maxHeight={panelHeight}
            />
          </div>
        </CollapsibleContent>
      </Collapsible>
    </div>
  );
}

export const InspectorConnections = memo(InspectorConnectionsComponent);
