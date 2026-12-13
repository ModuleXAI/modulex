"use client";

import { memo, useState, useEffect, useRef } from "react";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { InspectorShell as NodeInspectorPanel, type InspectorShellProps as NodeInspectorPanelProps } from "@/components/node-inspector";
import { ComposerChat, type ComposerChatProps } from "@/components/composer";
import { WorkflowRunList, workflowRunsListQuery, type RunsOutputDeepLink } from "@/components/workflow-runs";
import { useQueryClient } from "@tanstack/react-query";
import { PanelRightClose } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { useComposerStore } from "@/stores/composer-store";
import type { Node as FlowNode, Edge as FlowEdge } from "@xyflow/react";

export type RightPanelTab = "inspector" | "chat" | "runs";

export interface WorkflowRightPanelProps {
  // Node Inspector props
  selectedNode: FlowNode | null;
  onNodeClose: () => void;
  onNodeUpdate: NodeInspectorPanelProps["onUpdate"];
  onNodeDelete?: NodeInspectorPanelProps["onDelete"];
  providers: NodeInspectorPanelProps["providers"];
  inactiveProviders: NodeInspectorPanelProps["inactiveProviders"];
  tools: NodeInspectorPanelProps["tools"];
  onAddCredential: NodeInspectorPanelProps["onAddCredential"];
  disabled?: boolean;
  availableNodes?: NodeInspectorPanelProps["availableNodes"];
  nodes?: FlowNode[];
  edges?: FlowEdge[];

  // Composer Chat props
  currentSchema: ComposerChatProps["currentSchema"];
  onSchemaUpdate?: ComposerChatProps["onSchemaUpdate"];
  onWorkflowRefresh?: ComposerChatProps["onWorkflowRefresh"];
  workflowId: string;

  // Node-output wiring — the Output tab is gone; a clicked output chip routes
  // into the Runs tab, which drills into the matching run (runId = live
  // executor run id) and focuses its Output step.
  nodeOutputs: Record<string, any>;
  selectedOutputNode?: { id: string; label: string; output: any; runId?: string | null } | null;
  onOutputViewed?: () => void;

  // Transition state
  isTransitioning?: boolean;

  // View-only mode for members
  isViewOnly?: boolean;

  // Collapse functionality for responsive tablet view
  onCollapse?: () => void;
  isCollapsible?: boolean;

  // External tab switch requests (top-bar publish popover → Runs, etc.)
  tabRequest?: { tab: RightPanelTab; seq: number } | null;
}

// One-shot tab requests already consumed by a panel instance. Module scope on
// purpose: the panel remounts on mobile drawer reopen / tablet re-expand, and
// per-instance state would re-apply the stale request over the default tab.
// Identity-keyed (not seq-keyed) so a fresh canvas mount's seq reset can't
// collide with a previously consumed request.
let consumedTabRequest: { tab: RightPanelTab; seq: number } | null = null;

// Underline tab per side-peek mock: text-only Inter Medium 13, muted when
// inactive, foreground + 2px underline flush against the header border when
// active. Styled at the call site — ui/tabs.tsx defaults stay untouched.
const peekTabClass = cn(
  // border-0 kills the TabsTrigger base chip border (fill-2 hairline on the
  // active state) — the selected tab's ONLY marker is the bottom underline.
  "relative h-full rounded-none border-0 bg-transparent px-0.5 py-0 text-sm font-medium shadow-none",
  "text-(--peek-muted) transition-colors duration-150 cursor-pointer",
  "hover:text-foreground focus-visible:bg-transparent focus-visible:text-foreground",
  "data-[state=active]:bg-transparent data-[state=active]:text-foreground data-[state=active]:shadow-none",
  "after:absolute after:inset-x-0 after:bottom-0 after:h-0.5 after:bg-transparent",
  "data-[state=active]:after:bg-foreground"
);

function WorkflowRightPanelComponent({
  // Node Inspector props
  selectedNode,
  onNodeClose,
  onNodeUpdate,
  onNodeDelete,
  providers,
  inactiveProviders,
  tools,
  onAddCredential,
  disabled = false,
  availableNodes,
  nodes,
  edges,

  // Composer Chat props
  currentSchema,
  onSchemaUpdate,
  onWorkflowRefresh,
  workflowId,

  // Node-output wiring
  selectedOutputNode,
  onOutputViewed,

  // Transition state
  isTransitioning = false,

  // View-only mode for members
  isViewOnly = false,

  // Collapse functionality for responsive tablet view
  onCollapse,
  isCollapsible = false,

  // External tab switch requests
  tabRequest,
}: WorkflowRightPanelProps) {
  const queryClient = useQueryClient();

  // Default to runs tab for view-only users (they can't use AI builder)
  const [activeTab, setActiveTab] = useState<RightPanelTab>(isViewOnly ? "runs" : "chat");

  // If user is on chat tab and becomes view-only, switch to runs
  useEffect(() => {
    if (isViewOnly && activeTab === "chat") {
      setActiveTab("runs");
    }
  }, [isViewOnly, activeTab]);

  // Auto-switch to inspector when a node is selected (only when not transitioning)
  useEffect(() => {
    if (selectedNode && !isTransitioning) {
      setActiveTab("inspector");
    }
  }, [selectedNode, isTransitioning]);

  // Auto-switch to Runs when an output is clicked on canvas, stashing a
  // durable deep-link for the runs list (selectedOutputNode itself is cleared
  // right away via onOutputViewed so panel remounts don't re-trigger).
  const [outputDeepLink, setOutputDeepLink] = useState<RunsOutputDeepLink | null>(null);
  const outputDeepLinkSeq = useRef(0);

  // Deep-links are workflow-scoped: the panel instance survives workflow
  // switches (the canvas resets in place), so drop a stashed link when
  // workflowId changes or it could drill into an unrelated workflow's run.
  // Render-phase adjustment (same pattern as tabRequest below) so the stale
  // link never reaches WorkflowRunList alongside the new workflowId.
  const [deepLinkWorkflowId, setDeepLinkWorkflowId] = useState(workflowId);
  if (deepLinkWorkflowId !== workflowId) {
    setDeepLinkWorkflowId(workflowId);
    if (outputDeepLink) setOutputDeepLink(null);
  }

  useEffect(() => {
    if (selectedOutputNode && !isTransitioning) {
      setActiveTab("runs");
      outputDeepLinkSeq.current += 1;
      setOutputDeepLink({
        nodeId: selectedOutputNode.id,
        runId: selectedOutputNode.runId ?? null,
        seq: outputDeepLinkSeq.current,
      });
      onOutputViewed?.();
    }
  }, [selectedOutputNode, onOutputViewed, isTransitioning]);

  // Apply externally requested tab switches (e.g. top-bar publish popover),
  // adjusting state during render per React's props-change pattern. Skips
  // requests already consumed by a previous panel instance (see
  // consumedTabRequest above); consumption is recorded post-render.
  const [appliedTabRequestSeq, setAppliedTabRequestSeq] = useState(0);
  if (tabRequest && tabRequest.seq !== appliedTabRequestSeq && tabRequest !== consumedTabRequest) {
    setAppliedTabRequestSeq(tabRequest.seq);
    if (!(tabRequest.tab === "chat" && isViewOnly)) {
      setActiveTab(tabRequest.tab);
    }
  }
  useEffect(() => {
    if (tabRequest) consumedTabRequest = tabRequest;
  }, [tabRequest]);

  // Listen for composer:send-message event to switch to chat tab and send message
  useEffect(() => {
    const handleComposerSendMessage = (event: Event) => {
      const { message } = (event as CustomEvent<{ message: string }>).detail;
      if (!message) return;

      // Switch to chat tab
      setActiveTab("chat");

      // Ensure workflowId is set in store (chat tab may never have been mounted)
      const store = useComposerStore.getState();
      store.setWorkflowId(workflowId);

      // No model resolvable → don't fire a modelless run. Stash the message so
      // ComposerChat pre-fills it and prompts for a model (same cue as a manual
      // send). Routed via the store, not a window event, so it survives the
      // chat tab mounting after this switch.
      if ((store.selectedLLM ?? store.composerDefaultLLM) == null) {
        store.requestFixWithComposer(message);
        return;
      }

      // Build the same onWorkflowChange callback that ComposerChat uses
      const onWorkflowChange = (schema: any) => {
        onSchemaUpdate?.(schema);
        onWorkflowRefresh?.();
      };

      // Send message directly to composer
      store.sendMessage(message, onWorkflowChange);
    };

    window.addEventListener('composer:send-message', handleComposerSendMessage);
    return () => window.removeEventListener('composer:send-message', handleComposerSendMessage);
  }, [workflowId, onSchemaUpdate, onWorkflowRefresh]);

  return (
    <div
      className="w-full h-full flex flex-col bg-(--peek-base) relative z-100 pointer-events-auto isolate"
      onPointerDown={(e) => e.stopPropagation()}
      onMouseDown={(e) => e.stopPropagation()}
    >
      <Tabs
        value={activeTab}
        onValueChange={(value) => setActiveTab(value as RightPanelTab)}
        className="flex-1 flex flex-col min-h-0"
      >
        {/* Header: 56px underline tab bar (55px row + 1px divider) */}
        <div className="shrink-0 flex h-14 items-stretch justify-between border-b border-(--peek-divider) px-5">
          <TabsList className="flex h-full items-stretch justify-start gap-5 rounded-none bg-transparent p-0">
            <TabsTrigger
              value="inspector"
              onPointerDown={(e) => e.stopPropagation()}
              className={peekTabClass}
            >
              Config
            </TabsTrigger>

            {/* Composer Tab - Hidden for view-only users */}
            {!isViewOnly && (
              <TabsTrigger
                value="chat"
                onPointerDown={(e) => e.stopPropagation()}
                className={peekTabClass}
              >
                Composer
              </TabsTrigger>
            )}

            {/* Runs Tab - run history (read-only, available to all users) */}
            <TabsTrigger
              value="runs"
              onPointerDown={(e) => e.stopPropagation()}
              onMouseEnter={() => {
                // Warm the first page so the tab opens instantly (the BE list
                // is sub-ms; this just hides the round-trip behind the hover).
                if (workflowId && workflowId !== "new") {
                  queryClient.prefetchQuery(workflowRunsListQuery(workflowId, "all", 0));
                }
              }}
              className={peekTabClass}
            >
              Runs
            </TabsTrigger>
          </TabsList>

          {/* Collapse (tablet only) — mock has no collapse affordance; kept
              as a subtle self-centered ghost so the tablet flow still works */}
          {isCollapsible && onCollapse && (
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              onClick={onCollapse}
              aria-label="Collapse panel"
              className="self-center h-7 w-7 text-(--peek-muted) hover:text-foreground focus-visible:text-foreground"
            >
              <PanelRightClose size={16} strokeWidth={1.5} aria-hidden="true" />
            </Button>
          )}
        </div>

        {/* Inspector Content */}
        <TabsContent value="inspector" className="flex-1 mt-0 min-h-0 overflow-hidden">
          <NodeInspectorPanel
            node={selectedNode}
            onClose={onNodeClose}
            onUpdate={onNodeUpdate}
            onDelete={onNodeDelete}
            providers={providers}
            inactiveProviders={inactiveProviders}
            tools={tools}
            onAddCredential={onAddCredential}
            disabled={disabled}
            availableNodes={availableNodes}
            nodes={nodes}
            edges={edges}
            workflowId={workflowId}
          />
        </TabsContent>

        {/* Composer Content - Only rendered for non-view-only users */}
        {!isViewOnly && (
          <TabsContent value="chat" className="flex-1 mt-0 min-h-0 overflow-hidden">
            <ComposerChat
              workflowId={workflowId}
              currentSchema={currentSchema}
              onSchemaUpdate={onSchemaUpdate}
              onWorkflowRefresh={onWorkflowRefresh}
              disabled={disabled || isViewOnly}
            />
          </TabsContent>
        )}

        {/* Runs Content - per-workflow durable run history */}
        <TabsContent value="runs" className="flex-1 mt-0 min-h-0 overflow-hidden">
          <WorkflowRunList workflowId={workflowId} outputDeepLink={outputDeepLink} />
        </TabsContent>
      </Tabs>
    </div>
  );
}

export const WorkflowRightPanel = memo(WorkflowRightPanelComponent);
