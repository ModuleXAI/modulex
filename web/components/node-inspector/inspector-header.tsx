"use client";

import { memo, useState, useCallback, useRef, useEffect } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import {
  X,
  Trash2,
  Bot,
  Wrench,
  Cpu,
  Code,
  ArrowRightLeft,
  GitBranch,
  Split,
  Repeat,
  Pause,
  Shield,
  Database,
  Play,
  Square,
  Pencil,
  Check,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { useWorkflowResponsive } from "@/hooks/use-workflow-responsive";
import type { Node as FlowNode } from "@xyflow/react";

// Node type configuration - monochrome style
const NODE_TYPE_CONFIG: Record<
  string,
  {
    icon: React.ReactNode;
    label: string;
  }
> = {
  llm: {
    icon: <Bot size={16} strokeWidth={1.5} />,
    label: "LLM",
  },
  agent: {
    icon: <Cpu size={16} strokeWidth={1.5} />,
    label: "Agent",
  },
  tool: {
    icon: <Wrench size={16} strokeWidth={1.5} />,
    label: "Tool",
  },
  function: {
    icon: <Code size={16} strokeWidth={1.5} />,
    label: "Function",
  },
  transformer: {
    icon: <ArrowRightLeft size={16} strokeWidth={1.5} />,
    label: "Transformer",
  },
  if_else: {
    icon: <GitBranch size={16} strokeWidth={1.5} />,
    label: "If / Else",
  },
  llm_router: {
    icon: <Split size={16} strokeWidth={1.5} />,
    label: "LLM Router",
  },
  loop: {
    icon: <Repeat size={16} strokeWidth={1.5} />,
    label: "Loop",
  },
  conditional: {
    icon: <GitBranch size={16} strokeWidth={1.5} />,
    label: "Conditional (legacy)",
  },
  interrupt: {
    icon: <Pause size={16} strokeWidth={1.5} />,
    label: "Interrupt",
  },
  guardrails: {
    icon: <Shield size={16} strokeWidth={1.5} />,
    label: "Guardrails",
  },
  knowledge: {
    icon: <Database size={16} strokeWidth={1.5} />,
    label: "Knowledge",
  },
  start: {
    icon: <Play size={16} strokeWidth={1.5} />,
    label: "Start",
  },
  end: {
    icon: <Square size={16} strokeWidth={1.5} />,
    label: "End",
  },
};

export interface InspectorHeaderProps {
  node: FlowNode;
  onClose: () => void;
  onUpdate: (nodeId: string, updates: Partial<FlowNode["data"]>) => void;
  onDelete?: (nodeId: string) => void;
  disabled?: boolean;
}

function InspectorHeaderComponent({
  node,
  onClose,
  onUpdate,
  onDelete,
  disabled = false,
}: InspectorHeaderProps) {
  const { isTablet, isMobile } = useWorkflowResponsive();
  const isCompact = isTablet || isMobile;

  const [isEditingLabel, setIsEditingLabel] = useState(false);
  const [editedLabel, setEditedLabel] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  const nodeType = node.type || "llm";
  const config = NODE_TYPE_CONFIG[nodeType] || NODE_TYPE_CONFIG.llm;
  const label = String(node.data?.label || node.id);

  const handleStartEdit = useCallback(() => {
    if (disabled) return;
    setEditedLabel(label);
    setIsEditingLabel(true);
  }, [label, disabled]);

  const handleSaveLabel = useCallback(() => {
    if (editedLabel.trim() && editedLabel !== label) {
      onUpdate(node.id, { label: editedLabel.trim() });
    }
    setIsEditingLabel(false);
  }, [editedLabel, label, node.id, onUpdate]);

  const handleCancelEdit = useCallback(() => {
    setIsEditingLabel(false);
    setEditedLabel(label);
  }, [label]);

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (e.key === "Enter") {
        handleSaveLabel();
      } else if (e.key === "Escape") {
        handleCancelEdit();
      }
    },
    [handleSaveLabel, handleCancelEdit]
  );

  // Focus input when editing starts
  useEffect(() => {
    if (isEditingLabel && inputRef.current) {
      inputRef.current.focus();
      inputRef.current.select();
    }
  }, [isEditingLabel]);

  return (
    <div className={cn("flex items-center border-b border-fill-2", isCompact ? "gap-2 px-3 py-2.5" : "gap-2.5 px-4 py-3")}>
      {/* Title row (sampled "LLM Settings" header): editable node name in
          Inter — the label is user prose, not a technical token. */}
      <div className="flex-1 min-w-0">
        {isEditingLabel ? (
          <div className="flex items-center gap-1.5">
            <Input
              ref={inputRef}
              aria-label="Node label"
              autoComplete="off"
              spellCheck={false}
              value={editedLabel}
              onChange={(e) => setEditedLabel(e.target.value)}
              onKeyDown={handleKeyDown}
              onBlur={handleSaveLabel}
              className={cn("font-semibold py-0 px-2", isCompact ? "h-6 text-xs" : "h-7 text-sm")}
              disabled={disabled}
            />
            <Button
              variant="ghost"
              size="icon"
              aria-label="Save label"
              className={cn("text-foreground hover:bg-fill-2", isCompact ? "h-5 w-5" : "h-6 w-6")}
              onClick={handleSaveLabel}
            >
              <Check size={14} strokeWidth={1.5} aria-hidden="true" />
            </Button>
          </div>
        ) : (
          <div className="flex items-center gap-1.5 group/label min-w-0">
            <span className={cn("truncate font-semibold text-foreground", isCompact ? "text-sm" : "text-sm")}>
              {label}
            </span>
            <span className="sr-only">{config.label} node</span>
            {!disabled && (
              <button
                type="button"
                onClick={handleStartEdit}
                aria-label="Rename node"
                className="opacity-0 group-hover/label:opacity-100 focus-visible:opacity-100 p-0.5 hover:bg-fill-2 focus-visible:bg-fill-2 rounded transition-opacity"
              >
                <Pencil size={14} strokeWidth={1.5} className="text-muted-foreground" aria-hidden="true" />
              </button>
            )}
          </div>
        )}
      </div>

      {/* Actions */}
      <div className="flex items-center gap-0.5 flex-shrink-0">
        {onDelete && !disabled && nodeType !== "start" && nodeType !== "end" && (
          <TooltipProvider>
            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label="Delete node"
                  className="h-6 w-6 text-muted-foreground hover:text-foreground hover:bg-fill-2"
                  onClick={() => onDelete(node.id)}
                >
                  <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                </Button>
              </TooltipTrigger>
              <TooltipContent side="bottom">
                <p className="text-xs">Delete</p>
              </TooltipContent>
            </Tooltip>
          </TooltipProvider>
        )}

        <TooltipProvider>
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                aria-label="Close inspector"
                className="h-6 w-6 text-muted-foreground hover:text-foreground hover:bg-fill-2"
                onClick={onClose}
              >
                <X size={14} strokeWidth={1.5} aria-hidden="true" />
              </Button>
            </TooltipTrigger>
            <TooltipContent side="bottom">
              <p className="text-xs">Close</p>
            </TooltipContent>
          </Tooltip>
        </TooltipProvider>
      </div>
    </div>
  );
}

export const InspectorHeader = memo(InspectorHeaderComponent);

// Export node type config for use in other components
export { NODE_TYPE_CONFIG };
