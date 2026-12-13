"use client";

import { memo, useState, type ReactNode } from "react";
import { ChevronDown, Code, Loader2, MoreHorizontal, Pencil, Play, Sparkles, Square, Trash2 } from "lucide-react";
import { SidebarLeftIcon } from "@/components/shell/icons/sidebar-left";
import { useShellStore } from "@/stores/shell-store";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { PublishPopoverContent } from "@/components/workflow/publish-popover";
import { cn } from "@/lib/utils";

export interface WorkflowTopBarProps {
  isViewOnly?: boolean;

  // Run & Deploy (relocated from the right panel's action row)
  isRunning?: boolean;
  isAIBuilding?: boolean;
  onRunClick?: () => void;
  onStopClick?: () => void;
  onDeployClick?: () => void;
  // Opens the publish dialog on its API tab (from the popover's API row).
  onOpenApiClick?: () => void;
  // Switches the side-peek panel to the Runs tab (from the popover's runs row).
  onViewRuns?: () => void;
  liveDeploymentId?: string | null;

  // Workflow actions (⋯ menu)
  workflowName?: string;
  onRenameWorkflow?: () => void;
  onDeleteWorkflow?: () => void;
  onAutoLayout?: () => void;
  isAutoLayouting?: boolean;

  // Invite (routes to the org members page, which owns the invite flow)
  onInviteClick?: () => void;

  // Dev-only schema preview (⋯ menu entry)
  currentSchema?: unknown;

  // Presence avatars (composed by the canvas from its WebSocket context)
  presence?: ReactNode;
}

// Figma top-bar chrome (2:339/2:342): 36px controls, 9px radius, sampled
// Sharp soft-button rungs (re-based from the sampled Figma chrome
// surfaces carry their own token chrome per the workflow visual language.
const topBarButtonClass =
  "inline-flex h-6 items-center justify-center rounded-sm bg-fill-2 text-foreground transition-colors cursor-pointer hover:bg-fill-1 focus:bg-fill-1 focus:outline-none focus-visible:shadow-focus disabled:pointer-events-none disabled:text-(--text-tier-3)";

function WorkflowTopBarComponent({
  isViewOnly = false,
  isRunning = false,
  isAIBuilding = false,
  onRunClick,
  onStopClick,
  onDeployClick,
  onOpenApiClick,
  onViewRuns,
  liveDeploymentId,
  workflowName,
  onRenameWorkflow,
  onDeleteWorkflow,
  onAutoLayout,
  isAutoLayouting = false,
  onInviteClick,
  currentSchema,
  presence,
}: WorkflowTopBarProps) {
  // Publish popover (publish-button-dialog-* anatomy)
  const [publishOpen, setPublishOpen] = useState(false);

  // Schema preview dialog state (dev only)
  const [showSchemaPreview, setShowSchemaPreview] = useState(false);
  const isDev = process.env.NODE_ENV === "development";

  // HeadBar contract (shell): min-h-48/p-12 equivalents, NO border and NO
  // background — the bar sits transparent on the tier-3 content screen and
  // separation comes from the layered surfaces. Leftmost: the shell toggles.
  return (
    <header className="flex min-h-12 w-full shrink-0 items-center justify-between gap-2.5 border-b border-fill-3 p-3">
      {/* Workflow name — document-title pattern, relocated from the canvas
          top-center floating badge (read-only; rename lives in the ⋯ menu) */}
      <div className="flex min-w-0 flex-1 items-center gap-x-1">
        <button
          type="button"
          aria-label="Toggle navigation"
          onClick={() => useShellStore.getState().toggleRail()}
          className="menu-item inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-sm sm:hidden"
        >
          <SidebarLeftIcon size={16} />
        </button>
        <button
          type="button"
          aria-label="Toggle sidebar"
          title="Toggle sidebar (⌘B)"
          onClick={() => useShellStore.getState().togglePanel()}
          className="menu-item hidden h-6 w-6 shrink-0 items-center justify-center rounded-sm sm:inline-flex"
        >
          <SidebarLeftIcon size={16} />
        </button>
        <span
          className="max-w-full truncate px-1 text-sm font-medium text-foreground"
          title={workflowName || "Untitled Workflow"}
        >
          {workflowName || "Untitled Workflow"}
        </span>
      </div>

      <div className="flex shrink-0 items-center gap-2.5">
        {/* Workflow ⋯ menu — no Figma counterpart; kept as a subtle overflow
            at the cluster's left edge so Publish stays flush right per mock */}
        {!isViewOnly && (onRenameWorkflow || onDeleteWorkflow || onAutoLayout || isDev) && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button
                type="button"
                aria-label="Workflow actions"
                className="menu-item inline-flex h-6 w-6 items-center justify-center rounded-sm"
              >
                <MoreHorizontal size={15} strokeWidth={1.5} aria-hidden="true" />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" sideOffset={6} className="user-footer-popover z-200">
              {onRenameWorkflow && (
                <DropdownMenuItem className="user-footer-menu-item" onSelect={() => onRenameWorkflow()}>
                  <Pencil size={14} strokeWidth={1.5} />
                  <span className="user-footer-menu-label">Rename</span>
                </DropdownMenuItem>
              )}
              {onAutoLayout && (
                <DropdownMenuItem
                  className="user-footer-menu-item"
                  disabled={isAutoLayouting}
                  onSelect={() => onAutoLayout()}
                >
                  {isAutoLayouting ? (
                    <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" />
                  ) : (
                    <Sparkles size={14} strokeWidth={1.5} />
                  )}
                  <span className="user-footer-menu-label">Auto layout</span>
                </DropdownMenuItem>
              )}
              {isDev && (
                <DropdownMenuItem className="user-footer-menu-item" onSelect={() => setShowSchemaPreview(true)}>
                  <Code size={14} strokeWidth={1.5} />
                  <span className="user-footer-menu-label">Schema</span>
                </DropdownMenuItem>
              )}
              {(onRenameWorkflow || isDev) && onDeleteWorkflow && (
                <DropdownMenuSeparator className="user-footer-menu-divider" />
              )}
              {onDeleteWorkflow && (
                <DropdownMenuItem className="user-footer-menu-item is-danger" onSelect={() => onDeleteWorkflow()}>
                  <Trash2 size={14} strokeWidth={1.5} />
                  <span className="user-footer-menu-label">Delete</span>
                </DropdownMenuItem>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        )}

        {/* Presence avatars */}
        {presence}

        {!isViewOnly && (
          <>
            {/* Run/Stop — icon-only 36px play button per mock; Stop keeps the
                existing destructive treatment while a run is in flight */}
            {isRunning ? (
              <Button
                variant="destructive"
                onClick={onStopClick}
                disabled={isAIBuilding}
                className="h-6 gap-1.5 rounded-sm px-2 text-xs shadow-xs"
              >
                <Square size={12} strokeWidth={1.5} />
                <span>Stop</span>
              </Button>
            ) : (
              <button
                type="button"
                onClick={onRunClick}
                disabled={isAIBuilding}
                aria-label="Run workflow"
                title="Run workflow"
                className={cn(topBarButtonClass, "w-6")}
              >
                {/* Filled glyph per Figma 2:340, scaled with the slimmed h-8 bar */}
                <Play size={14} strokeWidth={2} className="fill-current" aria-hidden="true" />
              </button>
            )}

            {/* Invite — routes to the org members page (owns the invite dialog) */}
            {onInviteClick && (
              <button type="button" onClick={onInviteClick} className={cn(topBarButtonClass, "px-2 text-xs font-medium")}>
                Invite
              </button>
            )}

            {/* Publish — primary button + anchored popover (relocated intact) */}
            <Popover open={publishOpen} onOpenChange={setPublishOpen}>
              <PopoverTrigger asChild>
                <Button
                  disabled={isAIBuilding || isRunning}
                  className="h-6 gap-1 rounded-sm px-2 text-xs font-medium"
                >
                  <span>{liveDeploymentId ? "Update" : "Publish"}</span>
                  <ChevronDown
                    size={12}
                    strokeWidth={2}
                    aria-hidden="true"
                    className={cn("transition-transform duration-fast", publishOpen && "rotate-180")}
                  />
                </Button>
              </PopoverTrigger>
              <PopoverContent
                align="end"
                sideOffset={8}
                className="w-56 p-0"
              >
                <PublishPopoverContent
                  workflowName={workflowName}
                  isLive={!!liveDeploymentId}
                  onPublish={() => {
                    setPublishOpen(false);
                    onDeployClick?.();
                  }}
                  onViewVersions={() => {
                    setPublishOpen(false);
                    onDeployClick?.();
                  }}
                  onRunWorkflow={
                    onRunClick
                      ? () => {
                          setPublishOpen(false);
                          onRunClick();
                        }
                      : undefined
                  }
                  onViewRuns={() => {
                    setPublishOpen(false);
                    onViewRuns?.();
                  }}
                  onOpenApi={() => {
                    setPublishOpen(false);
                    (onOpenApiClick ?? onDeployClick)?.();
                  }}
                />
              </PopoverContent>
            </Popover>
          </>
        )}
      </div>

      {/* Schema Preview Dialog - Dev only */}
      {isDev && (
        <Dialog open={showSchemaPreview} onOpenChange={setShowSchemaPreview}>
          <DialogContent className="max-w-4xl max-h-[80dvh] overflow-hidden flex flex-col">
            <DialogHeader>
              <DialogTitle>Workflow DB schema preview</DialogTitle>
              <DialogDescription>
                Current workflow schema as stored in the database
              </DialogDescription>
            </DialogHeader>
            <div className="flex-1 overflow-auto mt-4">
              <pre className="p-4 bg-muted rounded-lg text-xs font-mono overflow-auto whitespace-pre-wrap break-all">
                {JSON.stringify(currentSchema, null, 2)}
              </pre>
            </div>
          </DialogContent>
        </Dialog>
      )}
    </header>
  );
}

export const WorkflowTopBar = memo(WorkflowTopBarComponent);
