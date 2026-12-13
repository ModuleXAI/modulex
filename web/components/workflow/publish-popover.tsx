"use client";

import { History, Play, TerminalSquare, Clock } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

interface PublishPopoverContentProps {
  workflowName?: string;
  isLive: boolean;
  onPublish: () => void;
  onViewVersions: () => void;
  onRunWorkflow?: () => void;
  onViewRuns: () => void;
  onOpenApi: () => void;
}

const rowClass =
  "flex h-8 w-full items-center gap-2 rounded-md px-2 text-left text-xs font-medium text-foreground transition-colors hover:bg-fill-2 focus-visible:bg-fill-2";

const rowIconClass = "shrink-0 text-(--text-secondary)";

// Publish popover, minimal form (owner ruling 2026-07-25 — supersedes the
// tinted-tile anatomy): name + status dot, compact primary CTA, versions
// meta row, then plain-ink action rows on the Sharp fill grammar. Every
// action still routes into existing surfaces (deployment dialog, run
// dialog, Runs tab) — no new deployment logic.
export function PublishPopoverContent({
  workflowName,
  isLive,
  onPublish,
  onViewVersions,
  onRunWorkflow,
  onViewRuns,
  onOpenApi,
}: PublishPopoverContentProps) {
  return (
    <div>
      <div className="flex items-center justify-between gap-2 px-3 pt-2.5">
        <span className="truncate text-xs font-medium text-foreground">
          {workflowName || "Workflow"}
        </span>
        <span className="inline-flex shrink-0 items-center gap-1.5 text-2xs font-medium text-(--text-secondary)">
          <span
            aria-hidden="true"
            className={cn(
              "size-1.5 rounded-full",
              isLive ? "bg-(--status-success-1)" : "bg-(--text-tier-3)"
            )}
          />
          {isLive ? "Live" : "Draft"}
        </span>
      </div>

      <div className="px-2.5 pt-2.5">
        <Button onClick={onPublish} className="h-8 w-full rounded-md text-xs font-medium">
          {isLive ? "Update workflow" : "Publish workflow"}
        </Button>
      </div>

      <button
        type="button"
        onClick={onViewVersions}
        className="flex w-full items-center gap-1.5 px-3 py-2 text-xs text-(--text-secondary) transition-colors hover:text-foreground focus-visible:text-foreground"
      >
        <Clock size={12} strokeWidth={1.5} aria-hidden="true" className="shrink-0" />
        <span className="truncate">
          {isLive ? "View published versions" : "No published versions yet"}
        </span>
      </button>

      <div className="mx-2.5 border-t border-fill-2" aria-hidden="true" />

      <div className="p-1">
        {onRunWorkflow && (
          <button type="button" onClick={onRunWorkflow} className={rowClass}>
            <Play size={14} strokeWidth={1.5} aria-hidden="true" className={rowIconClass} />
            Run workflow
          </button>
        )}
        <button type="button" onClick={onViewRuns} className={rowClass}>
          <History size={14} strokeWidth={1.5} aria-hidden="true" className={rowIconClass} />
          View runs
        </button>
        <button type="button" onClick={onOpenApi} className={rowClass}>
          <TerminalSquare size={14} strokeWidth={1.5} aria-hidden="true" className={rowIconClass} />
          API endpoint
        </button>
      </div>
    </div>
  );
}
