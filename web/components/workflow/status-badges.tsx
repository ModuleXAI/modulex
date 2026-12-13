"use client";

import { Badge } from "@/components/ui/badge";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { Eye, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";

interface StatusBadgesProps {
  isRunning: boolean;
  isAIBuilding: boolean;
  isViewOnly: boolean;
  isMobile: boolean;
}

// Canvas-level state chips on the sampled status ramp: running = info,
// AI-building = pending (working gold), view-only = neutral.
export function StatusBadges({ isRunning, isAIBuilding, isViewOnly, isMobile }: StatusBadgesProps) {
  return (
    <div className={cn("flex items-center gap-1 rounded-[10px] border border-(--node-row-border) bg-(--node-bg)/95 backdrop-blur-xs shadow-xs", isMobile ? "p-0.5" : "p-1")}>
      {isRunning && (
        <TooltipProvider>
          <Tooltip>
            <TooltipTrigger asChild>
              <Badge variant="outline" className={cn(
                "gap-1 cursor-help rounded-[8px] bg-(--status-info-0) border-(--status-info-br) text-(--status-info-1) motion-safe:animate-pulse",
                isMobile ? "px-1.5 py-0" : "px-2 py-0.5"
              )}>
                <Loader2 size={12} strokeWidth={1.5} className="motion-safe:animate-spin" />
                <span className="font-medium text-xs">Run</span>
              </Badge>
            </TooltipTrigger>
            <TooltipContent>
              <p className="text-xs">Workflow is executing</p>
            </TooltipContent>
          </Tooltip>
        </TooltipProvider>
      )}
      {isAIBuilding && (
        <TooltipProvider>
          <Tooltip>
            <TooltipTrigger asChild>
              <Badge variant="outline" className={cn(
                "gap-1 cursor-help rounded-[8px] bg-(--status-pending-0) border-(--status-pending-br) text-(--status-pending-1) motion-safe:animate-pulse",
                isMobile ? "px-1.5 py-0" : "px-2 py-0.5"
              )}>
                <Loader2 size={12} strokeWidth={1.5} className="motion-safe:animate-spin" />
                <span className="font-medium text-xs">AI</span>
              </Badge>
            </TooltipTrigger>
            <TooltipContent>
              <p className="text-xs">AI is building the workflow. Save/Run disabled until complete.</p>
            </TooltipContent>
          </Tooltip>
        </TooltipProvider>
      )}
      {isViewOnly && (
        <TooltipProvider>
          <Tooltip>
            <TooltipTrigger asChild>
              <Badge variant="outline" className={cn(
                "gap-1 cursor-help rounded-[8px] bg-(--status-neutral-0) border-(--status-neutral-br) text-(--status-neutral-1)",
                isMobile ? "px-1.5 py-0" : "px-2 py-0.5"
              )}>
                <Eye size={12} strokeWidth={1.5} />
                <span className="font-medium text-xs">View</span>
              </Badge>
            </TooltipTrigger>
            <TooltipContent>
              <p className="text-xs">You can view and run this workflow, but cannot make changes</p>
            </TooltipContent>
          </Tooltip>
        </TooltipProvider>
      )}
    </div>
  );
}
