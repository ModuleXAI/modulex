// Modified for the self-hosted version of ModuleX.
"use client";

import { Canvas } from "@/components/ai-elements/canvas";
import { Controls } from "@/components/ai-elements/controls";
import { Edge } from "@/components/ai-elements/edge";
import {
  Node,
  NodeContent,
  NodeDescription,
  NodeFooter,
  NodeHeader,
  NodeTitle,
  type SourceHandle,
} from "@/components/ai-elements/node";
import { Panel } from "@/components/ai-elements/panel";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogFooter } from "@/components/ui/dialog";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { X, Eye, CheckCircle2, AlertCircle, AlertTriangle, Save, Trash, Trash2, Play, Square, Loader2, Send, PauseCircle, ChevronRight, Bot, Copy, Power, Rocket, Pencil } from "lucide-react";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { WorkflowRightPanel } from "@/components/workflow-right-panel";
import { WorkflowRightPanelCollapsed, type RightPanelTab } from "@/components/workflow-right-panel-collapsed";
import { WorkflowTopBar } from "@/components/workflow-top-bar";
import { WorkflowRightPanelDrawer } from "@/components/workflow-right-panel-drawer";
import { WorkflowRightPanelFAB } from "@/components/workflow-right-panel-fab";
import { WorkflowRunErrorDialog } from "@/components/workflow-run-error-dialog";
import { StatusBadges } from "@/components/workflow/status-badges";
import { ValidationErrorPanel } from "@/components/workflow/validation-error-panel";
import { RunWorkflowDialog } from "@/components/workflow/run-workflow-dialog";
import { RenameWorkflowDialog } from "@/components/workflow/rename-workflow-dialog";
import { useWorkflowResponsive } from "@/hooks/use-workflow-responsive";
import { useKeyboardShortcuts } from "@/hooks/use-keyboard-shortcuts";
import { useWorkflowHistory } from "@/hooks/use-workflow-history";
import { useCursorTracking } from "@/hooks/use-cursor-tracking";
import { useNodeDrag } from "@/hooks/use-node-drag";
import { useNodeInteraction } from "@/hooks/use-node-interaction";
import { useWorkflowValidation, type ValidationError, type ValidationResult } from "@/hooks/use-workflow-validation";
import { useWorkflowExecution, type ExecutionState, type InterruptData, type ErrorDialogData } from "@/hooks/use-workflow-execution";
import { cn } from "@/lib/utils";
import { ROUTES } from "@/lib/routes";
import { nodeCategoryClass, type NodeCategory } from "@/lib/node-colors";
import { createStartNode, startPositionForSave } from "@/lib/workflow/start-node";
import {
  effectiveRoutingTypeOf,
  isBranchRoutingType,
  readRoutingConfig,
  routingConfigPatch,
} from "@/lib/workflow/routing-node";
import { IconLogo } from "@/components/ui/icons";
import { AnimatedLogoLoader } from "@/components/organization-guard";
import { AddCredentialDialog } from "@/components/credentials/add-credential-dialog";
import { useBuilderDetails } from "@/hooks/use-builder-details";
import { useCredentials, refetchCredentials, credentialsForIntegration } from "@/hooks/use-credentials";
import { prefetchIntegrations } from "@/hooks/use-integrations";
import { nanoid } from "nanoid";
import { useCallback, useState, useMemo, useEffect, useLayoutEffect, useRef, memo } from "react";
import { NodeContextProvider, useNodeContext } from "@/contexts/node-contexts";
import type { Node as FlowNode, Edge as FlowEdge, Connection, EdgeChange, OnConnectEnd, FitViewOptions } from "@xyflow/react";
import { useNodesState, useEdgesState, addEdge, useReactFlow, ReactFlowProvider, applyEdgeChanges, applyNodeChanges, useUpdateNodeInternals } from "@xyflow/react";
import { CanvasDotsBackground } from "@/components/workflow/canvas-dots-background";
import { WorkflowApiError, workflowsAPI, type Workflow, type WorkflowSchema } from "@/lib/api/workflows";
import { toast } from "sonner";
import { useRouter, usePathname } from "next/navigation";
import { useSettingsDialogStore } from '@/stores/settings-dialog-store';
import type { Provider, ToolDefinition, BuilderDetailsResponse } from "@/lib/drafts/types";
import { useUser } from "@/lib/auth/local-user";
import { useOrganizationRole } from "@/hooks/use-organization-role";
import { useAppOrganization } from "@/hooks/use-app-organization";
import { WorkflowSocketProvider, useOptionalWorkflowSocketContext } from "@/contexts/workflow-socket-context";
import { ActiveUsers, RemoteCursors } from "@/components/workflow-presence";
import { useWorkflowSyncStore } from "@/stores/workflow-sync-store";
import { useWorkflowListSocket } from "@/hooks/use-workflow-list-socket";
import { useShallow } from "zustand/shallow";
import type { JoinedEvent, BroadcastEvent, EdgeCondition } from "@/lib/websocket/types";
// WorkflowChatPeek removed - Composer is now integrated in WorkflowRightPanel
import { track } from "@/lib/analytics";
import { WorkflowDeploymentDialog } from "@/components/workflow-deployment-dialog";
import type { Deployment } from "@/lib/api/workflows";
import {
  projectFlowEdgesForSave,
  transformJoinedEventToWorkflow,
  transformWorkflowSchemaToReactFlow,
} from "@/lib/workflow/schema-transform";
import { exportWorkflow } from "@/lib/workflow/export-workflow";
import { nodeTypes, edgeTypes } from "@/lib/workflow/node-registry";
import { NodeTypePicker } from "@/components/workflow/nodes/node-type-picker";
import { NodeReplacePanel } from "@/components/workflow/nodes/node-replace-panel";
import { NodeAddElementsPanel } from "@/components/workflow/nodes/node-add-elements-panel";
import { createDefaultNodeData, nodeConfigForSync } from "@/lib/workflow/create-node-data";
import {
  isConnectableNodeType,
  isNoteNodeType,
  isResponseNodeType,
  isTriggerNodeType,
  nodeHandles,
} from "@/lib/workflow/node-capabilities";
import {
  isContainerNode,
  sortContainersFirst,
  unparentContainerMembers,
} from "@/lib/workflow/container-nodes";
import { orientationForCreatedNode } from "@/lib/workflow/port-orientation";
import { SERVER_WORKFLOW_LAYOUT_ENABLED } from "@/lib/workflow/layout-feature";
import {
  CONTAINER_MIN_HEIGHT,
  CONTAINER_MIN_WIDTH,
} from "@/lib/workflow/layout-geometry";
import {
  applyWorkflowLayout,
  measuredNodeHeights,
  measuredNodeWidths,
} from "@/lib/workflow/layout-state";
import { clearPendingLayoutEcho, markPendingLayoutEcho } from "@/lib/workflow/layout-echo";
import {
  diagnosticsFromPayload,
  toValidationErrors,
  type WorkflowDiagnostic,
} from "@/lib/workflow/container-diagnostics";

// Re-export validation types from hook for backward compatibility
export type { ValidationError, ValidationResult } from "@/hooks/use-workflow-validation";

// Node context moved to contexts/node-contexts.tsx
// Split into: NodeExecutionContext, NodeSelectionContext, NodeActionsContext
// Use useNodeContext() to access all contexts combined

interface WorkflowCanvasProps {
  workflowId: string;
  isNew?: boolean;
}

// Desktop side-peek geometry: the right panel floats over the full-width
// canvas as a 348px card inset 8px from the top/right/bottom edges (the
// isDesktop wrapper near the end of this file; ValidationErrorPanel's
// right-[372px] offset clears the same card). That 8 + 348 + 8 = 364px
// strip is dead space on desktop, so fitView and setCenter compensate for it
// to keep fitted/centered content inside the visible canvas.
const SIDE_PEEK_CLEARANCE_PX = 364;

// Inner component that uses React Flow hooks
function WorkflowCanvasInner({
  workflowId,
  isNew = false,
}: WorkflowCanvasProps) {
  // Track previous workflow ID to detect changes
  const previousWorkflowIdRef = useRef<string>(workflowId);
  const router = useRouter();
  const openSettings = useSettingsDialogStore(state => state.openSettings);
  const pathname = usePathname();
  const reactFlowInstance = useReactFlow();
  const updateNodeInternals = useUpdateNodeInternals();
  const { user } = useUser();
  const { isViewOnly, canEdit } = useOrganizationRole();
  const { organizationId, organization } = useAppOrganization();

  // WebSocket hook for workflow list operations (used to refresh list after rename)
  const { requestWorkflowList } = useWorkflowListSocket(organizationId);

  // WebSocket context for real-time collaboration (optional - only available when wrapped with provider)
  const wsContext = useOptionalWorkflowSocketContext();

  // WebSocket state from store - combined subscriptions for better performance
  const { isConnecting, isConnected, notFound, loadedWorkflow } = useWorkflowSyncStore(
    useShallow(state => ({
      isConnecting: state.isConnecting,
      isConnected: state.isConnected,
      notFound: state.notFound,
      loadedWorkflow: state.loadedWorkflow,
    }))
  );

  // Note: isSaving removed - using wsContext?.isSaving from WebSocket instead
  const [currentWorkflowName, setCurrentWorkflowName] = useState("Untitled Workflow");
  const [selectedNode, setSelectedNode] = useState<FlowNode | null>(null);
  const [followingUserId, setFollowingUserId] = useState<string | null>(null);
  const [panMode, setPanMode] = useState(true);
  const [isCanvasLocked, setIsCanvasLocked] = useState(false);
  const [isAutoLayouting, setIsAutoLayouting] = useState(false);

  // Responsive right panel state
  const { isDesktop, isTablet, isMobile } = useWorkflowResponsive();

  // fitView must exclude the desktop side-peek dead zone or fitted content
  // lands under the panel; tablet/mobile use in-flow/drawer panel variants
  // that don't overlay the canvas, so they need no compensation.
  const fitViewOptions = useMemo<FitViewOptions>(
    () =>
      isDesktop
        ? { padding: { top: 0.3, left: 0.3, bottom: 0.3, right: `${SIDE_PEEK_CLEARANCE_PX}px` }, maxZoom: 0.85 }
        : { padding: 0.3, maxZoom: 0.85 },
    [isDesktop]
  );
  // The Controls fit button keeps its tight default fit — only the desktop
  // side-peek dead zone is excluded.
  const controlsFitViewOptions = useMemo<FitViewOptions | undefined>(
    () => (isDesktop ? { padding: { right: `${SIDE_PEEK_CLEARANCE_PX}px` } } : undefined),
    [isDesktop]
  );

  const [isRightPanelExpanded, setIsRightPanelExpanded] = useState(true);
  const [isRightPanelDrawerOpen, setIsRightPanelDrawerOpen] = useState(false);
  const [rightPanelActiveTab, setRightPanelActiveTab] = useState<RightPanelTab>('inspector');
  // One-shot tab requests routed into WorkflowRightPanel (top-bar publish
  // popover → Runs). seq re-fires the panel effect on repeated same-tab asks.
  const [panelTabRequest, setPanelTabRequest] = useState<{ tab: RightPanelTab; seq: number } | null>(null);
  const panelTabSeqRef = useRef(0);
  const requestPanelTab = useCallback((tab: RightPanelTab) => {
    panelTabSeqRef.current += 1;
    setPanelTabRequest({ tab, seq: panelTabSeqRef.current });
  }, []);
  // Publish popover "View runs" — switch the panel to Runs and surface the
  // panel on the compact breakpoints (drawer/collapsed rail).
  const handleViewRunsFromTopBar = useCallback(() => {
    requestPanelTab('runs');
    setRightPanelActiveTab('runs');
    if (isTablet) setIsRightPanelExpanded(true);
    if (isMobile) setIsRightPanelDrawerOpen(true);
  }, [requestPanelTab, isTablet, isMobile]);
  // Top-bar Invite → org members page, which owns the invite dialog.
  const organizationSlug = organization?.slug ?? null;
  const handleInviteClick = useCallback(() => {
    if (organizationSlug) {
      openSettings('team');
    }
  }, [organizationSlug, openSettings]);
  const [isPreviewOpen, setIsPreviewOpen] = useState(false);
  const [inputParameters, setInputParameters] = useState<Record<string, any>>({});

  // Credentials come from React Query (useCredentials) — one cache shared with the
  // settings page and the rest of the builder. The integrations store is only needed
  // here for its stable initialize action, so we select just that (subscribing to the
  // whole store would re-render this ~3.6k-line canvas on unrelated integrations
  // writes, e.g. tool-detail cache fills via setCachedToolDetail).
  const { hasCredentialForIntegration } = useCredentials();

  // Credentials auto-fetch via useCredentials above; warm the integrations browse
  // list in the background for the credential/node dialogs.
  useEffect(() => {
    prefetchIntegrations();
  }, []);

  // Auto-expand right panel when node is selected on tablet/mobile
  useEffect(() => {
    if (selectedNode) {
      if (isTablet && !isRightPanelExpanded) {
        setIsRightPanelExpanded(true);
      }
      if (isMobile && !isRightPanelDrawerOpen) {
        setIsRightPanelDrawerOpen(true);
      }
    }
  }, [selectedNode, isTablet, isMobile]);

  // Reveal the right panel whenever a message is dispatched to the composer, so
  // the chat (and any reply / pending question) is visible regardless of device
  // or whether the panel was collapsed.
  useEffect(() => {
    const handleComposerSendMessage = () => {
      if (isMobile) {
        setIsRightPanelDrawerOpen(true);
      } else if (!isRightPanelExpanded) {
        setIsRightPanelExpanded(true);
      }
    };

    window.addEventListener('composer:send-message', handleComposerSendMessage);
    return () => window.removeEventListener('composer:send-message', handleComposerSendMessage);
  }, [isMobile, isRightPanelExpanded]);

  // Add credential dialog state
  const [addCredentialDialog, setAddCredentialDialog] = useState<{
    open: boolean;
    integrationName: string;
    integrationData?: any;
  } | null>(null);

  // Ref for getDBSchema function (used by execution hook)
  const getDBSchemaRef = useRef<(() => { workflow: any } | null) | null>(null);

  // Workflow execution state (extracted to useWorkflowExecution hook)
  const {
    isRunning,
    runId,
    executionState,
    nodeOutputs,
    threadId,
    interruptData,
    isResuming,
    interruptFormValues,
    setInterruptFormValues,
    showOptionalFields,
    setShowOptionalFields,
    showRunDialog,
    setShowRunDialog,
    runInput,
    setRunInput,
    errorDialogData,
    setErrorDialogData,
    handleRunWorkflow: executeWorkflow,
    handleStopWorkflow,
    handleInterruptSubmit,
    resetExecutionState,
    eventSourceRef,
  } = useWorkflowExecution({ getDBSchemaRef, workflowId });

  const [runInputErrors, setRunInputErrors] = useState<Record<string, string>>({});

  // Output deep-link state (UI-specific, kept in component). runId ties the
  // clicked output to the live/most-recent executor run for the Runs tab.
  const [selectedOutputNode, setSelectedOutputNode] = useState<{ id: string; label: string; output: any; runId?: string | null } | null>(null);

  // Builder details owned by React Query (org-scoped, SWR). The builder layout
  // warms this before the lazy canvas chunk mounts; this observer keeps it fresh.
  const {
    builderDetails,
    loading: builderDetailsLoading,
    getProviders,
    getAvailableTools
  } = useBuilderDetails();

  // Derive providers and tools from the catalog
  const providers: Provider[] = useMemo(() => getProviders(), [getProviders, builderDetails]);

  const inactiveProviders: Provider[] = useMemo(() => {
    // Currently no inactive providers from API - this could be extended if needed
    return [];
  }, []);

  const availableTools: ToolDefinition[] = useMemo(() => getAvailableTools(), [getAvailableTools, builderDetails]);

  // Note: hasUnsavedChanges removed - all changes auto-save via WebSocket
  const [showDeleteDialog, setShowDeleteDialog] = useState(false);
  const [showRenameDialog, setShowRenameDialog] = useState(false);
  const [renameValue, setRenameValue] = useState("");
  const [isRenaming, setIsRenaming] = useState(false);
  const isInitializingRef = useRef(true); // Track if we're still initializing
  const isDraggingRef = useRef(false); // Track if user is dragging nodes - skip expensive calculations during drag
  const nodesRef = useRef<FlowNode[]>([]); // Stable ref for nodes - used in lazy calculations
  const edgesRef = useRef<FlowEdge[]>([]); // Stable ref for edges - used in lazy calculations
  // SSE events refs and getSseEventsInOrder moved to useWorkflowExecution hook
  const [isDeleting, setIsDeleting] = useState(false);
  const [nodeToDelete, setNodeToDelete] = useState<{ id: string; label: string } | null>(null);

  // Chat peek state for AI workflow builder
  const [isChatTargetSelectionMode, setIsChatTargetSelectionMode] = useState(false);
  const [chatSelectedTargets, setChatSelectedTargets] = useState<string[]>([]);
  const [isAIBuilding, setIsAIBuilding] = useState(false); // True when AI is building workflow
  const [aiGeneratedSchema, setAiGeneratedSchema] = useState<WorkflowSchema | null>(null); // Store full schema from AI
  const [isDeploymentDialogOpen, setIsDeploymentDialogOpen] = useState(false);
  const [deploymentDialogTab, setDeploymentDialogTab] = useState<'deploy' | 'schedule' | 'api'>('deploy');
  const [currentLiveDeploymentId, setCurrentLiveDeploymentId] = useState<string | null | undefined>(undefined);

  // Copy-paste state for nodes
  const [clipboard, setClipboard] = useState<{
    nodes: FlowNode[];
    edges: FlowEdge[];
  } | null>(null);

  // Undo/Redo history management (extracted to hook)
  // Note: historyRef is still needed for inline saves in event handlers
  const historyRef = useRef<Array<{ nodes: FlowNode[]; edges: FlowEdge[] }>>([]);

  // Initial data - always start empty
  // For existing workflows, data will be populated from WebSocket joined event
  // For new workflows, data stays empty until user adds nodes
  const initialData = useMemo(() => ({
    nodes: [] as FlowNode[],
    edges: [] as FlowEdge[],
  }), []);

  const [nodes, setNodes, defaultOnNodesChange] = useNodesState<FlowNode>(initialData.nodes);
  const [edges, setEdges] = useEdgesState<FlowEdge>(initialData.edges);

  // Wrapped onNodesChange to intercept deletions for undo and prevent __start__ deletion
  // Also filters out position/dimension changes when in view-only mode
  const onNodesChange = useCallback((changes: any[]) => {
    // In view-only mode, only allow selection changes (for viewing node details)
    if (isViewOnly) {
      const allowedChanges = changes.filter((c: any) => c.type === 'select');
      if (allowedChanges.length > 0) {
        defaultOnNodesChange(allowedChanges);
      }
      return;
    }

    const removeChanges = changes.filter((c: any) => c.type === 'remove');

    if (removeChanges.length > 0) {
      // Prevent deletion of __start__ node
      const hasStartNode = removeChanges.some((c: any) => c.id === '__start__');
      if (hasStartNode) {
        toast.error('Cannot delete start node');
        // Filter out start node removal and apply other changes
        const filteredChanges = changes.filter((c: any) => !(c.type === 'remove' && c.id === '__start__'));
        if (filteredChanges.length > 0) {
          // Save to history before other removals
          if (filteredChanges.some((c: any) => c.type === 'remove')) {
            historyRef.current = [...historyRef.current, {
              nodes: nodesRef.current.map(n => ({ ...n, data: { ...n.data } })),
              edges: edgesRef.current.map(e => ({ ...e })),
            }].slice(-20);
          }
          setNodes((currentNodes) => {
            let preparedNodes = currentNodes;
            for (const change of filteredChanges) {
              if (change.type === 'remove') preparedNodes = unparentContainerMembers(preparedNodes, change.id);
            }
            return applyNodeChanges(filteredChanges, preparedNodes);
          });
        }
        return;
      }

      // Save to history before deletion
      historyRef.current = [...historyRef.current, {
        nodes: nodesRef.current.map(n => ({ ...n, data: { ...n.data } })),
        edges: edgesRef.current.map(e => ({ ...e })),
      }].slice(-20);

      setNodes((currentNodes) => {
        let preparedNodes = currentNodes;
        for (const change of removeChanges) {
          preparedNodes = unparentContainerMembers(preparedNodes, change.id);
        }
        return applyNodeChanges(changes, preparedNodes);
      });
      return;
    }

    defaultOnNodesChange(changes);
  }, [defaultOnNodesChange, isViewOnly, setNodes]);

  const handleAutoLayout = useCallback(async () => {
    if (!SERVER_WORKFLOW_LAYOUT_ENABLED || isNew || isAutoLayouting) return;
    setIsAutoLayouting(true);
    markPendingLayoutEcho(workflowId);
    try {
      const layout = await workflowsAPI.layoutWorkflow(workflowId, {
        mode: 'full',
        measured_heights: measuredNodeHeights(nodesRef.current),
        measured_widths: measuredNodeWidths(nodesRef.current),
        persist: true,
      });
      if (layout.moved === 0) clearPendingLayoutEcho(workflowId);
      setNodes((currentNodes) => applyWorkflowLayout(currentNodes, layout));
      for (const nodeId of Object.keys(layout.positions)) updateNodeInternals(nodeId);
      requestAnimationFrame(() => {
        void reactFlowInstance.fitView({ ...fitViewOptions, duration: 350 });
      });
      toast.success(`Auto layout moved ${layout.moved} node${layout.moved === 1 ? '' : 's'}`);
    } catch (error) {
      clearPendingLayoutEcho(workflowId);
      toast.error(error instanceof Error ? error.message : 'Auto layout failed');
    } finally {
      setIsAutoLayouting(false);
    }
  }, [fitViewOptions, isAutoLayouting, isNew, reactFlowInstance, setNodes, updateNodeInternals, workflowId]);

  // Keep refs in sync with state - skip during drag for performance
  useLayoutEffect(() => {
    if (isDraggingRef.current) return;
    nodesRef.current = nodes;
    edgesRef.current = edges;
  }, [nodes, edges]);

  // Undo/Redo history management (uses historyRef for inline saves in event handlers)
  const { saveToHistory, handleUndo, handleRedo } = useWorkflowHistory({
    nodesRef,
    edgesRef,
    setNodes,
    setEdges,
    wsContext: wsContext ?? undefined,
    historyRef,
  });

  // Workflow validation (debounced, with credential checks)
  const { validationErrors, setValidationErrors, validateWorkflow, triggerValidation, triggerValidationRef } = useWorkflowValidation({
    nodesRef,
    edgesRef,
    hasCredentialForIntegration,
    builderDetails,
    isRunning,
    isInitializingRef,
    debounceMs: 500,
  });

  const surfaceWorkflowDiagnostics = useCallback((diagnostics: WorkflowDiagnostic[]) => {
    const noteIds = new Set(nodesRef.current.filter((node) => isNoteNodeType(node.data.nodeType || node.type)).map((node) => node.id));
    const names = new Map(
      nodesRef.current.map((node) => [node.id, String(node.data.label || node.id)]),
    );
    setValidationErrors(toValidationErrors(diagnostics).filter((error) => !noteIds.has(error.nodeId)).map((error) => ({
      ...error,
      nodeName: names.get(error.nodeId) || error.nodeName,
    })));
  }, [setValidationErrors]);

  useEffect(() => {
    const handleDiagnostics = (event: Event) => {
      const detail = (event as CustomEvent<{
        workflowId?: string | null;
        diagnostics?: WorkflowDiagnostic[];
      }>).detail;
      if (detail?.workflowId && detail.workflowId !== workflowId) return;
      if (detail?.diagnostics?.length) surfaceWorkflowDiagnostics(detail.diagnostics);
    };
    window.addEventListener('workflow:diagnostics', handleDiagnostics);
    return () => window.removeEventListener('workflow:diagnostics', handleDiagnostics);
  }, [surfaceWorkflowDiagnostics, workflowId]);

  useEffect(() => {
    if (errorDialogData.diagnostics?.length) {
      surfaceWorkflowDiagnostics(errorDialogData.diagnostics);
    }
  }, [errorDialogData.diagnostics, surfaceWorkflowDiagnostics]);

  // Subscribe to external updates from WebSocket (other users' changes)
  // Combined subscriptions for external updates and loaded workflow state
  const {
    lastExternalUpdate,
    externalUpdateCounter,
    clearExternalUpdate,
    loadedWorkflowVersion,
    loadedWorkflowCounter,
    clearLoadedWorkflow,
  } = useWorkflowSyncStore(
    useShallow(state => ({
      lastExternalUpdate: state.lastExternalUpdate,
      externalUpdateCounter: state.externalUpdateCounter,
      clearExternalUpdate: state.clearExternalUpdate,
      loadedWorkflowVersion: state.loadedWorkflowVersion,
      loadedWorkflowCounter: state.loadedWorkflowCounter,
      clearLoadedWorkflow: state.clearLoadedWorkflow,
    }))
  );

  // Track selected node in ref to avoid dependency issues
  const selectedNodeRef = useRef<FlowNode | null>(null);
  useEffect(() => {
    selectedNodeRef.current = selectedNode;
  }, [selectedNode]);

  useEffect(() => {
    if (!lastExternalUpdate) return;

    const { type, payload, userId } = lastExternalUpdate;

    // Skip if this update was triggered by the current user (already applied optimistically)
    if (userId === user?.id) {
      clearExternalUpdate();
      return;
    }

    switch (type) {
      case 'node:added': {
        const { node } = payload as { node: {
          id: string;
          type: string;
          name: string;
          x: number;
          y: number;
          parent_id?: string | null;
          port_orientation?: string;
          render_height?: number | null;
          config?: Record<string, unknown>;
        } };
        const isContainer = isContainerNode(node.type);
        const handles = nodeHandles(node.type);
        const newNode: FlowNode = {
          id: node.id,
          type: node.type,
          position: { x: node.x, y: node.y },
          data: {
            label: node.name,
            nodeType: node.type,
            handles,
            ...(node.config || {}),
            parent_id: node.parent_id,
            port_orientation: node.port_orientation === 'vertical' ? 'vertical' : 'horizontal',
            render_height: node.render_height,
          },
          connectable: isConnectableNodeType(node.type),
          ...(node.parent_id ? { parentId: node.parent_id, extent: 'parent' as const } : {}),
          ...(isContainer ? { style: { width: CONTAINER_MIN_WIDTH, height: CONTAINER_MIN_HEIGHT } } : {}),
        };
        setNodes(nds => {
          // Avoid duplicates
          if (nds.some(n => n.id === node.id)) return nds;
          return sortContainersFirst([...nds, newNode]);
        });
        break;
      }

      case 'node:deleted': {
        const { nodeId } = payload as { nodeId: string };
        setNodes(nds => unparentContainerMembers(nds, nodeId).filter(n => n.id !== nodeId));
        setEdges(eds => eds.filter(e => e.source !== nodeId && e.target !== nodeId));
        // Clear selection if deleted node was selected
        if (selectedNodeRef.current?.id === nodeId) {
          setSelectedNode(null);
        }
        break;
      }

      case 'node:updated': {
        const { nodeId, updates } = payload as { nodeId: string; updates: Record<string, unknown> };
        setNodes(nds => sortContainersFirst(nds.map(n => {
          if (n.id !== nodeId) return n;

          // Type-specific config keys that should be spread to top-level data
          // Extract type-specific configs from updates.config to spread at top level
          const configUpdates = typeof updates.config === 'object' && updates.config
            ? updates.config as Record<string, unknown>
            : {};

          const parentId = 'parent_id' in updates
            ? (typeof updates.parent_id === 'string' ? updates.parent_id : undefined)
            : n.parentId;
          const newData = { ...n.data };

          // Apply direct updates (name, description, enabled, etc.)
          Object.entries(updates).forEach(([key, value]) => {
            if (key !== 'config' && key !== 'x' && key !== 'y') {
              (newData as Record<string, unknown>)[key] = value;
            }
          });

          // Apply config updates - merge type-specific configs at top level
          Object.entries(configUpdates).forEach(([key, value]) => {
            if (key.endsWith('_config') && typeof value === 'object' && value !== null) {
              // Merge with existing config of this type
              const existingConfig = (n.data as Record<string, unknown>)[key];
              (newData as Record<string, unknown>)[key] = {
                ...(typeof existingConfig === 'object' && existingConfig ? existingConfig : {}),
                ...value,
              };
            } else {
              (newData as Record<string, unknown>)[key] = value;
            }
          });

          const position = {
            x: typeof updates.x === 'number' ? updates.x : n.position.x,
            y: typeof updates.y === 'number' ? updates.y : n.position.y,
          };
          const { parentId: _oldParentId, extent: _oldExtent, ...rest } = n;
          return {
            ...rest,
            position,
            data: newData,
            ...(parentId ? { parentId, extent: 'parent' as const } : {}),
          };
        })));

        // Also update selectedNode if it's the one being updated
        if (selectedNodeRef.current?.id === (payload as { nodeId: string }).nodeId) {
          const { nodeId, updates } = payload as { nodeId: string; updates: Record<string, unknown> };
          setSelectedNode(prev => {
            if (!prev || prev.id !== nodeId) return prev;

            const configUpdates = typeof updates.config === 'object' && updates.config
              ? updates.config as Record<string, unknown>
              : {};

            const newData = { ...prev.data };

            Object.entries(updates).forEach(([key, value]) => {
              if (key !== 'config' && key !== 'x' && key !== 'y') {
                (newData as Record<string, unknown>)[key] = value;
              }
            });

            Object.entries(configUpdates).forEach(([key, value]) => {
              if (key.endsWith('_config') && typeof value === 'object' && value !== null) {
                const existingConfig = (prev.data as Record<string, unknown>)[key];
                (newData as Record<string, unknown>)[key] = {
                  ...(typeof existingConfig === 'object' && existingConfig ? existingConfig : {}),
                  ...value,
                };
              } else {
                (newData as Record<string, unknown>)[key] = value;
              }
            });

            return { ...prev, data: newData };
          });
        }
        break;
      }

      case 'node:moved': {
        const { nodeId, position } = payload as { nodeId: string; position: { x: number; y: number } };
        setNodes(nds => nds.map(n => {
          if (n.id !== nodeId) return n;
          return { ...n, position };
        }));
        break;
      }

      case 'nodes:moved': {
        const { moves } = payload as { moves: Array<{ nodeId: string; position: { x: number; y: number } }> };
        setNodes(nds => nds.map(n => {
          const move = moves.find(m => m.nodeId === n.id);
          if (!move) return n;
          return { ...n, position: move.position };
        }));
        break;
      }

      case 'node:duplicated': {
        const { sourceNodeId, newNode } = payload as { sourceNodeId: string; newNode: { id: string; name?: string; x: number; y: number } };
        const sourceNode = nodesRef.current.find(n => n.id === sourceNodeId);
        if (sourceNode) {
          const duplicatedNode: FlowNode = {
            ...sourceNode,
            id: newNode.id,
            position: { x: newNode.x, y: newNode.y },
            selected: false,
            data: {
              ...sourceNode.data,
              label: newNode.name || `${sourceNode.data.label} (copy)`,
            },
          };
          setNodes(nds => {
            if (nds.some(n => n.id === newNode.id)) return nds;
            return [...nds, duplicatedNode];
          });
        }
        break;
      }

      case 'edge:connected': {
        const { edge } = payload as { edge: { source: string; target: string; source_port?: string; sourceHandle?: string } };
        const sourcePort = edge.source_port || edge.sourceHandle || 'out';
        const newEdge: FlowEdge = {
          id: `${edge.source}-${sourcePort}-${edge.target}`,
          source: edge.source,
          target: edge.target,
          sourceHandle: sourcePort,
          type: 'default',
          data: { source_port: sourcePort },
        };
        setEdges(eds => {
          // Avoid duplicates
          const exists = eds.some(e => e.source === edge.source && e.target === edge.target && e.sourceHandle === sourcePort);
          if (exists) return eds;
          return [...eds, newEdge];
        });
        break;
      }

      case 'edge:disconnected': {
        const { source, target, sourceHandle } = payload as { source: string; target: string; sourceHandle?: string };
        setEdges(eds => eds.filter(e =>
          !(e.source === source && e.target === target && e.sourceHandle === (sourceHandle || undefined))
        ));
        break;
      }

      case 'input-params:updated': {
        const { inputParameters: newParams } = payload as { inputParameters: Record<string, any> };
        setInputParameters(newParams);
        // Update start node data
        setNodes(nds => nds.map(n => {
          if (n.id !== '__start__') return n;
          return {
            ...n,
            data: {
              ...n.data,
              inputParameters: newParams,
            },
          };
        }));
        break;
      }

      case 'workflow:metadata-updated': {
        const { name } = payload as { name?: string };
        if (name) {
          setCurrentWorkflowName(name);
        }
        break;
      }

      default:
        console.warn('[WorkflowCanvas] Unknown external update type:', type);
    }

    // Clear the update after processing
    clearExternalUpdate();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [externalUpdateCounter]);

  // Handle workflow loaded from WebSocket joined event
  // This takes priority over REST API data as it's always the latest from the server
  useEffect(() => {
    if (!loadedWorkflow || isNew) return;

    // Transform the WebSocket workflow data to the format expected by the canvas
    const transformedWorkflow = transformJoinedEventToWorkflow({
      workflowId: workflowId,
      version: loadedWorkflowVersion,
      workflow: loadedWorkflow,
      users: [],
      nodeLocks: {},
      liveDeploymentId: loadedWorkflowLiveDeploymentId ?? null,
    });

    const { nodes: newNodes, edges: newEdges } = transformWorkflowSchemaToReactFlow(transformedWorkflow);

    // Create start node at the stored position when present, derived otherwise.
    const startNode = createStartNode(
      newNodes,
      newEdges,
      transformedWorkflow.input || {},
      transformedWorkflow.workflow_schema?.start_position
    );

    // Update nodes and edges
    setNodes([startNode, ...newNodes]);
    setEdges(newEdges);

    // Update workflow name
    if (loadedWorkflow.metadata?.name) {
      setCurrentWorkflowName(loadedWorkflow.metadata.name);
    }

    // Update input parameters
    if (loadedWorkflow.inputParameters) {
      setInputParameters(loadedWorkflow.inputParameters);
    }

    const diagnostics = diagnosticsFromPayload(loadedWorkflow);
    if (diagnostics.length > 0) surfaceWorkflowDiagnostics(diagnostics);

    // Clear the loaded workflow after processing
    clearLoadedWorkflow();

    // Mark initialization as complete after workflow is loaded
    isInitializingRef.current = false;
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadedWorkflowCounter, isNew]); // Use counter instead of version to handle version:0 workflows

  // Handle workflow ID changes - reset state when navigating between workflows
  useEffect(() => {
    const workflowChanged = previousWorkflowIdRef.current !== workflowId;

    if (workflowChanged) {
      previousWorkflowIdRef.current = workflowId;

      // Close EventSource if running (prevents memory leak on workflow navigation)
      if (eventSourceRef.current) {
        eventSourceRef.current.close();
        eventSourceRef.current = null;
      }

      // Reset execution state (from hook)
      resetExecutionState();
      setSelectedOutputNode(null);
      setErrorDialogData({ show: false, error: '', sseEvents: [] });

      // Close any open panels
      setSelectedNode(null);
      setIsPreviewOpen(false);
      setShowRunDialog(false);
      setShowDeleteDialog(false);

      // Reset AI builder state
      setIsChatTargetSelectionMode(false);
      setChatSelectedTargets([]);
      setIsAIBuilding(false);
      setAiGeneratedSchema(null);

      // Reset deployment state
      setCurrentLiveDeploymentId(undefined);
      setIsDeploymentDialogOpen(false);

      // Reset initialization flag
      isInitializingRef.current = true;

      // For new workflows, start with empty canvas + start node
      if (isNew) {
        const startNode = createStartNode([], []);
        setNodes([startNode]);
        setEdges([]);
        setCurrentWorkflowName("Untitled Workflow");
        setInputParameters({});
        // Mark initialization as complete for new workflows
        isInitializingRef.current = false;
      } else {
        // For existing workflows, clear canvas and show loading state
        // The prefetchWorkflowData useEffect will populate quickly from HTTP cache
        // This is much faster than waiting for WebSocket JOINED event
        setNodes([]);
        setEdges([]);
        setCurrentWorkflowName("Loading…");
        setInputParameters({});
        // Keep isInitializingRef.current = true so loading overlay shows
        // prefetchWorkflowData will set it to false once data is loaded
      }
    }
  }, [workflowId, isNew, setNodes, setEdges]);

  // Get live_deployment_id from WebSocket store (always sent by backend in joined event)
  const loadedWorkflowLiveDeploymentId = useWorkflowSyncStore(
    (state) => state.loadedWorkflowLiveDeploymentId
  );

  // Set deployment status from WebSocket joined event
  useEffect(() => {
    if (isNew || !workflowId) {
      setCurrentLiveDeploymentId(null);
      return;
    }

    // Use live_deployment_id from WebSocket (backend always sends it in joined event)
    if (loadedWorkflowLiveDeploymentId !== undefined) {
      setCurrentLiveDeploymentId(loadedWorkflowLiveDeploymentId);
    }
  }, [workflowId, isNew, loadedWorkflowLiveDeploymentId]);

  // Builder details initialization is now handled by the store (see above)

  // Compute sorted node IDs - only depends on node IDs and edge connections (not positions)
  // This is the expensive topological sort that only needs to run when structure changes
  const sortedNodeIds = useMemo(() => {
    const nodeIds = nodes
      .filter(n => n.id !== '__start__')
      .map(n => n.id);

    // Build adjacency map for BFS
    const adjacency = new Map<string, string[]>();
    edges.forEach(edge => {
      if (!adjacency.has(edge.source)) {
        adjacency.set(edge.source, []);
      }
      adjacency.get(edge.source)!.push(edge.target);
    });

    // BFS from __start__ to get execution order
    const visited = new Set<string>();
    const sortedIds: string[] = [];
    const queue: string[] = ['__start__'];

    while (queue.length > 0) {
      const current = queue.shift()!;
      if (visited.has(current)) continue;
      visited.add(current);

      if (current !== '__start__' && nodeIds.includes(current)) {
        sortedIds.push(current);
      }

      const targets = adjacency.get(current) || [];
      targets.forEach(target => {
        if (!visited.has(target)) {
          queue.push(target);
        }
      });
    }

    // Add any unconnected nodes at the end
    nodeIds.forEach(id => {
      if (!sortedIds.includes(id)) {
        sortedIds.push(id);
      }
    });

    return sortedIds;
  }, [
    // Only depend on structural data, not positions
    nodes.map(n => n.id).join(','),
    edges.map(e => `${e.source}-${e.target}`).join(',')
  ]);

  // Convert current React Flow state to DB schema format
  // LAZY CALCULATION: Only computed when called (save, export, run), not on every render
  // Uses refs for nodes/edges to avoid recalculation during drag
  const getDBSchema = useCallback(() => {
    // Use refs for current nodes/edges to avoid stale closures
    const currentNodes = nodesRef.current;
    const currentEdges = edgesRef.current;

    // Helper to normalize input parameters - extract values from new format and apply type conversion
    const normalizeInputParameters = (params: Record<string, any>): Record<string, any> => {
      const normalized: Record<string, any> = {};
      for (const [key, rawValue] of Object.entries(params)) {
        let value: any;
        let type: string | undefined;

        // Extract value and type from new format
        if (rawValue && typeof rawValue === 'object' && 'value' in rawValue && 'type' in rawValue) {
          value = rawValue.value;
          type = rawValue.type;
        } else {
          value = rawValue; // Old format - use as is
        }

        // Apply type conversion if type is specified
        if (type) {
          try {
            switch (type) {
              case 'string':
                normalized[key] = String(value);
                break;
              case 'integer':
                normalized[key] = parseInt(String(value), 10);
                break;
              case 'number':
                normalized[key] = parseFloat(String(value));
                break;
              case 'boolean':
                normalized[key] = value === 'true' || value === true;
                break;
              case 'array':
                normalized[key] = Array.isArray(value) ? value : JSON.parse(String(value));
                break;
              case 'object':
                normalized[key] = typeof value === 'object' ? value : JSON.parse(String(value));
                break;
              default:
                normalized[key] = value;
            }
          } catch (e) {
            // If conversion fails, use original value
            normalized[key] = value;
          }
        } else {
          normalized[key] = value;
        }
      }
      return normalized;
    };

    // Determine author - use current user email
    const author = user?.emailAddresses?.[0]?.emailAddress || 'unknown';

    // Filter out __start__ from regular nodes
    const regularNodes = currentNodes.filter(node => node.id !== '__start__');

    // Use pre-computed sortedNodeIds (computed separately with stable dependencies)
    // This avoids expensive topological sort on every position change during drag
    const nodeMap = new Map(regularNodes.map(n => [n.id, n]));
    const sortedNodes = sortContainersFirst(
      sortedNodeIds.map(id => nodeMap.get(id)).filter(Boolean) as typeof regularNodes,
    );

    // Sort edges: __start__ edges first, then by sorted node order
    const sortEdgesTopologically = (edgeList: typeof currentEdges, nodeIds: string[]) => {
      const nodeOrder = new Map(nodeIds.map((id, index) => [id, index]));

      return [...edgeList].sort((a, b) => {
        // __start__ edges first
        if (a.source === '__start__' && b.source !== '__start__') return -1;
        if (b.source === '__start__' && a.source !== '__start__') return 1;

        // Sort by source node order
        const orderA = nodeOrder.get(a.source) ?? Infinity;
        const orderB = nodeOrder.get(b.source) ?? Infinity;
        return orderA - orderB;
      });
    };

    const sortedEdges = sortEdgesTopologically(currentEdges, sortedNodes.map(n => n.id));

    const containerIds = new Set(
      sortedNodes
        .filter((node) => isContainerNode(node))
        .map((node) => node.id),
    );
    const dbEdges = projectFlowEdgesForSave(sortedEdges, containerIds);

    // Auto-generate state_schema from nodes and input parameters
    const generateStateSchema = () => {
      const fields: Record<string, any> = {};

      // Add input parameters as required fields
      Object.entries(inputParameters).forEach(([key, rawValue]) => {
        // Normalize parameter - support both old and new format
        let paramType = "string";
        if (rawValue && typeof rawValue === 'object' && 'type' in rawValue) {
          paramType = rawValue.type; // New format with type info
        } else if (typeof rawValue === 'number') {
          paramType = Number.isInteger(rawValue) ? 'integer' : 'number';
        } else if (typeof rawValue === 'boolean') {
          paramType = 'boolean';
        } else if (Array.isArray(rawValue)) {
          paramType = 'array';
        } else if (typeof rawValue === 'object' && rawValue !== null) {
          paramType = 'object';
        }

        fields[key] = {
          type: paramType,
          description: `Input parameter: ${key}`,
          required: true
        };
      });

      // Add outputs from each node using node ID as the key (new system)
      sortedNodes.forEach(node => {
        const nodeData = node.data as Record<string, any>;
        const nodeType = nodeData.nodeType || node.type;

        // Notes and triggers do not execute and therefore create no state slot.
        if (nodeType === 'start' || nodeType === 'end' || node.id === '__start__' || isNoteNodeType(nodeType) || isTriggerNodeType(nodeType)) {
          return;
        }

        // Use node ID as the output key (new reference system)
        const outputKey = node.id;

        if (!fields[outputKey]) {
          const isAgent = nodeType === 'agent';

          fields[outputKey] = {
            type: isAgent ? "array" : "string",
            description: `Output from ${nodeData.label || node.id}`,
            ...(isAgent ? { reducer: "add" } : {})
          };
        }
      });

      return { fields };
    };

    // Use AI-generated state_schema if available, otherwise auto-generate from current nodes
    const stateSchema = aiGeneratedSchema?.state_schema?.fields &&
                        Object.keys(aiGeneratedSchema.state_schema.fields).length > 0
      ? aiGeneratedSchema.state_schema
      : generateStateSchema();

    // Use AI-generated config if available, otherwise use defaults
    const workflowConfig = aiGeneratedSchema?.config || {
      enable_checkpointing: true,
      checkpointer_type: "postgres",
      stream_mode: "updates"
    };

    // Use AI-generated metadata if available
    const workflowMetadata = {
      name: currentWorkflowName,
      description: aiGeneratedSchema?.metadata?.description || "",
      version: aiGeneratedSchema?.metadata?.version || "1.0.0",
      tags: aiGeneratedSchema?.metadata?.tags || [],
      author: author
    };

    // Carry the synthetic START node's live position into REST/save + deploy
    // snapshots. Live edits still flow through WS JSON-Patch; this covers the
    // save/execute/deploy paths. Absent (no finite position) → key omitted.
    const savedStartPosition = startPositionForSave(currentNodes.find(node => node.id === '__start__'));

    const workflowSchema: WorkflowSchema = {
      metadata: workflowMetadata,
      config: workflowConfig,
      state_schema: stateSchema,
      nodes: sortedNodes.map(node => {
        const nodeConfig = nodeConfigForSync(node.data as Record<string, unknown>);

        return {
          id: node.id,
          type: String(node.data.nodeType || node.type),
          name: String(node.data.label || ""),
          description: String(node.data.description || ""),
          enabled: node.data.enabled !== false, // Default to true
          x: Math.round(node.position.x),
          y: Math.round(node.position.y),
          parent_id: node.parentId || null,
          port_orientation: node.data.port_orientation === 'vertical' ? 'vertical' : 'horizontal',
          render_height: Math.round(node.measured?.height || Number(node.data.render_height) || 0) || null,
          // Put all type-specific configs inside 'config' to match backend format
          ...(Object.keys(nodeConfig).length > 0 ? { config: nodeConfig } : {}),
        };
      }),
      edges: dbEdges,
      entry_point: "__start__",
      ...(savedStartPosition ? { start_position: savedStartPosition } : {}),
    };

    // Return full schema with workflow, input, config, and stream
    return {
      workflow: workflowSchema,
      input: normalizeInputParameters(inputParameters),
      config: {
        thread_id: null
      },
      stream: true
    };
  }, [currentWorkflowName, user, inputParameters, sortedNodeIds, aiGeneratedSchema]);

  // Keep getDBSchemaRef in sync for execution hook
  useEffect(() => {
    getDBSchemaRef.current = getDBSchema;
  }, [getDBSchema]);

  // Note: Change detection and beforeunload warning removed
  // All changes are now auto-saved via WebSocket
  // Note: Workflow data loading is now handled by the loadedWorkflow useEffect above


  const {
    handleNodeDragStart,
    handleNodeDragStop,
    handleSelectionDragStart,
    handleSelectionDragStop,
  } = useNodeDrag({
    isDraggingRef,
    historyRef,
    nodesRef,
    edgesRef,
    wsContext,
    setNodes,
    reactFlowInstance,
  });

  const {
    handleNodeDoubleClick,
    handleNodeClick,
    handlePaneClick,
    handleValidationErrorClick,
    handleUserAvatarClick,
  } = useNodeInteraction({
    nodes,
    reactFlowInstance,
    wsContext,
    isRunning,
    isChatTargetSelectionMode,
    setSelectedNode,
    setFollowingUserId,
    setChatSelectedTargets,
    sidePeekClearancePx: isDesktop ? SIDE_PEEK_CLEARANCE_PX : 0,
  });

  const { handlePaneMouseMove } = useCursorTracking({ wsContext, reactFlowInstance });

  // Follow user - update view when their cursor moves
  const followZoomLevel = 1.0; // Zoom level when following a user
  useEffect(() => {
    if (!followingUserId || !reactFlowInstance || !wsContext?.remoteCursors) return;

    const remoteCursor = wsContext.remoteCursors.get(followingUserId);
    if (remoteCursor) {
      reactFlowInstance.setCenter(
        // Shift right by half the side-peek dead zone (in flow units) so the
        // followed cursor centers in the visible canvas, not the container.
        remoteCursor.x + (isDesktop ? SIDE_PEEK_CLEARANCE_PX / 2 / followZoomLevel : 0),
        remoteCursor.y,
        { zoom: followZoomLevel, duration: 150 }
      );
    }
  }, [followingUserId, reactFlowInstance, wsContext?.remoteCursors, isDesktop]);

  // Cancel follow when user leaves
  useEffect(() => {
    if (!followingUserId || !wsContext?.users) return;

    const isUserStillConnected = wsContext.users.some(u => u.userId === followingUserId);
    if (!isUserStillConnected) {
      setFollowingUserId(null);
    }
  }, [followingUserId, wsContext?.users]);

  const handleUpdateNode = useCallback((nodeId: string, updates: Partial<FlowNode['data']>) => {
    track('workflow_node_edited', { workflow_id: workflowId, node_id: nodeId })
    setNodes((nds) =>
      nds.map((node) =>
        node.id === nodeId
          ? { ...node, data: { ...node.data, ...updates } }
          : node
      )
    );

    // Also update selectedNode if it's the one being updated
    setSelectedNode((currentSelected) => {
      if (currentSelected && currentSelected.id === nodeId) {
        return {
          ...currentSelected,
          data: { ...currentSelected.data, ...updates }
        };
      }
      return currentSelected;
    });

    // No updateNodeInternals here on purpose: this runs before React has
    // committed the new handles, so it would re-measure the old ones. The node
    // asks for itself in an effect instead, which also covers the ⋯ menu and a
    // collaborator's change arriving over the socket.

    // If updating __start__ node's input parameters, update the inputParameters state
    if (nodeId === '__start__' && updates.inputParameters) {
      setInputParameters(updates.inputParameters);
      // Emit input params update via WebSocket
      wsContext?.emitInputParamsUpdate(updates.inputParameters as Record<string, { value: unknown; type: 'string' | 'integer' | 'number' | 'boolean' | 'array' | 'object' }>);
    } else {
      // Emit node update via WebSocket - map FlowNode data to NodeUpdateEvent format
      const nodeUpdates: {
        name?: string;
        description?: string;
        enabled?: boolean;
        config?: Record<string, unknown>;
        port_orientation?: 'horizontal' | 'vertical';
      } = {};
      if ('label' in updates || 'name' in updates) {
        nodeUpdates.name = (updates as any).label || (updates as any).name;
      }
      if ('description' in updates) {
        nodeUpdates.description = (updates as any).description;
      }
      if ('enabled' in updates) {
        nodeUpdates.enabled = (updates as any).enabled;
      }
      if ('port_orientation' in updates) {
        nodeUpdates.port_orientation = updates.port_orientation === 'vertical' ? 'vertical' : 'horizontal';
      }
      for (const [key, value] of Object.entries(updates)) {
        if (key === 'config' || key.endsWith('_config')) {
          nodeUpdates.config = {
            ...(nodeUpdates.config || {}),
            ...(key === 'config' && value && typeof value === 'object'
              ? value as Record<string, unknown>
              : { [key]: value }),
          };
        }
      }
      if (Object.keys(nodeUpdates).length > 0) {
        wsContext?.emitNodeUpdate(nodeId, nodeUpdates);
      }
    }

    // Trigger validation after node config change (may affect credentials, etc.)
    triggerValidationRef.current?.();
  }, [setNodes, wsContext, updateNodeInternals]);

  // Debounced workflow name change handler
  const nameChangeTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  const handleWorkflowNameChange = useCallback((newName: string) => {
    setCurrentWorkflowName(newName);

    // Clear previous timeout
    if (nameChangeTimeoutRef.current) {
      clearTimeout(nameChangeTimeoutRef.current);
    }

    // Debounce the WebSocket emit (500ms)
    nameChangeTimeoutRef.current = setTimeout(() => {
      wsContext?.emitMetadataUpdate({ name: newName });
    }, 500);
  }, [wsContext]);

  // Cleanup nameChangeTimeoutRef on unmount
  useEffect(() => {
    return () => {
      if (nameChangeTimeoutRef.current) {
        clearTimeout(nameChangeTimeoutRef.current);
        nameChangeTimeoutRef.current = null;
      }
    };
  }, []);

  const handleOpenDeploymentDialog = useCallback(() => {
    setDeploymentDialogTab('deploy');
    setIsDeploymentDialogOpen(true);
    track('workflow_deploy_dialog_opened', { workflow_id: workflowId });
  }, [workflowId]);

  // Publish popover "API endpoint" row → same dialog, API tab.
  const handleOpenDeploymentDialogApi = useCallback(() => {
    setDeploymentDialogTab('api');
    setIsDeploymentDialogOpen(true);
    track('workflow_deploy_dialog_opened', { workflow_id: workflowId });
  }, [workflowId]);

  // Handle rename workflow via REST API
  const handleRenameWorkflow = useCallback(async (newName: string) => {
    if (!newName.trim() || isRenaming) return;

    setIsRenaming(true);
    try {
      await workflowsAPI.updateWorkflow(workflowId, { name: newName.trim() });
      setCurrentWorkflowName(newName.trim());
      setShowRenameDialog(false);
      track('workflow_renamed', { workflow_id: workflowId });
      toast.success("Workflow renamed");
      window.dispatchEvent(new Event('workflow-updated'));
      // Request updated workflow list to refresh sidebar
      requestWorkflowList();
    } catch (error) {
      console.error('Failed to rename workflow:', error);
      toast.error("Failed to rename workflow");
    } finally {
      setIsRenaming(false);
    }
  }, [workflowId, isRenaming, requestWorkflowList]);

  // Handle schema update from AI chat
  const handleChatSchemaUpdate = useCallback((newSchema: WorkflowSchema, aiInput?: Record<string, any>) => {
    try {
      // Store the full AI-generated schema (including state_schema, config, metadata, etc.)
      setAiGeneratedSchema(newSchema);

      // Transform the new schema to React Flow format
      const { nodes: flowNodes, edges: flowEdges } = transformWorkflowSchemaToReactFlow({
        workflow_schema: newSchema
      } as any);

      // Use AI-provided input values directly if available
      // This keeps the input format consistent with the SSE response
      let finalInputParameters: Record<string, any> = {};

      if (aiInput && Object.keys(aiInput).length > 0) {
        // Use AI-provided input values directly
        finalInputParameters = aiInput;
      }
      // NOTE: We intentionally do NOT derive inputParameters from
      // state_schema.fields here. The SCHEMA shape ({type, description,
      // required}) cannot be stamped into the VALUE position ({value, type})
      // the Start Node form expects without corrupting it. inputParameters
      // is owned by the WebSocket sync layer (JOINED merge,
      // WORKFLOW_EXTERNAL_UPDATED handler, 'input-params:updated' broadcast)
      // and Start Inspector edits — all of which produce {value, type}.
      // When aiInput is absent the fall-through below keeps the live
      // `inputParameters` React state, which is already correct.

      const startNode = createStartNode(
        flowNodes,
        flowEdges,
        Object.keys(finalInputParameters).length > 0 ? finalInputParameters : inputParameters,
        newSchema.start_position
      );

      // Update input parameters
      if (Object.keys(finalInputParameters).length > 0) {
        setInputParameters(finalInputParameters);
      }

      const newNodes = [startNode, ...flowNodes];

      // Update nodes and edges
      setNodes(newNodes);
      setEdges(flowEdges);

      // Update workflow name if changed
      if (newSchema.metadata?.name) {
        setCurrentWorkflowName(newSchema.metadata.name);
      }

      // Clear chat target selection
      setChatSelectedTargets([]);
      setIsChatTargetSelectionMode(false);

      // NOTE: We intentionally do NOT emit WS batch operations here.
      // The Python backend already wrote the schema to DB, and the
      // composer-store sends workflow:external-sync to WS (which handles
      // room state sync and broadcasting to other users). Emitting
      // individual node:add/edge:connect ops here would create duplicate
      // patches that corrupt the DB schema (ghost commits).

    } catch (error) {
      console.error('Failed to apply schema update:', error);
      toast.error('Failed to apply workflow changes');
    }
  }, [inputParameters, setNodes, setEdges]);



  const handleDeleteNode = useCallback((nodeId: string) => {
    // Prevent deletion of __start__ node
    if (nodeId === '__start__') {
      toast.error('Cannot delete start node');
      return;
    }

    // Check if node is locked by another user (WebSocket mode)
    if (wsContext?.isNodeLockedByOther(nodeId)) {
      const lockOwner = wsContext.getNodeLockOwner(nodeId);
      toast.error(`Node is being edited by ${lockOwner?.userName || 'another user'}`);
      return;
    }

    // Save to history before deleting
    saveToHistory();

    const currentNodes = nodesRef.current;
    const members = currentNodes.filter((node) => node.parentId === nodeId);
    const nextNodes = unparentContainerMembers(currentNodes, nodeId);
    setNodes(nextNodes.filter((node) => node.id !== nodeId));
    setEdges((eds) => eds.filter((edge) => edge.source !== nodeId && edge.target !== nodeId));
    if (selectedNode?.id === nodeId) {
      setSelectedNode(null);
    }

    if (wsContext) {
      const version = wsContext.version;
      wsContext.emitBatch([
        ...members.map((member) => {
          const unparented = nextNodes.find((node) => node.id === member.id)!;
          return {
            type: 'node:update' as const,
            version,
            payload: {
              nodeId: member.id,
              updates: {
                x: Math.round(unparented.position.x),
                y: Math.round(unparented.position.y),
                parent_id: null,
              },
            },
          };
        }),
        { type: 'node:delete' as const, version, payload: { nodeId } },
      ]);
    }

    // Trigger validation after node deletion (structural change)
    triggerValidationRef.current?.();
  }, [setNodes, setEdges, selectedNode, saveToHistory, wsContext]);

  // Delete node directly without confirmation
  const requestDeleteNode = useCallback((nodeId: string) => {
    handleDeleteNode(nodeId);
  }, [handleDeleteNode]);

  // Handle nodes deleted via keyboard (Backspace/Delete)
  const handleNodesDelete = useCallback((deletedNodes: FlowNode[]) => {
    if (isViewOnly) return;

    // Filter out nodes that cannot be deleted
    const validNodesToDelete: FlowNode[] = [];

    for (const node of deletedNodes) {
      // Skip __start__ node
      if (node.id === '__start__') {
        toast.error('Cannot delete start node');
        continue;
      }

      // Check if node is locked by another user
      if (wsContext?.isNodeLockedByOther(node.id)) {
        const lockOwner = wsContext.getNodeLockOwner(node.id);
        toast.error(`Node is being edited by ${lockOwner?.userName || 'another user'}`);
        continue;
      }

      validNodesToDelete.push(node);
    }

    const deletedIds = new Set(validNodesToDelete.map((node) => node.id));
    let nextNodes = nodesRef.current;
    for (const node of validNodesToDelete) {
      nextNodes = unparentContainerMembers(nextNodes, node.id);
    }
    const unparentedMembers = nextNodes.filter((node) =>
      !deletedIds.has(node.id) &&
      nodesRef.current.some((before) => before.id === node.id && before.parentId && !node.parentId),
    );

    if (validNodesToDelete.length > 0 && wsContext) {
      const version = wsContext.version;
      const operations = [
        ...unparentedMembers.map((node) => ({
          type: 'node:update' as const,
          version,
          payload: {
            nodeId: node.id,
            updates: {
              x: Math.round(node.position.x),
              y: Math.round(node.position.y),
              parent_id: null,
            },
          },
        })),
        ...validNodesToDelete.map((node) => ({
          type: 'node:delete' as const,
          version,
          payload: { nodeId: node.id },
        })),
      ];
      wsContext.emitBatch(operations);
    }

    // Clear selection if any deleted node was selected
    if (deletedNodes.some(n => n.id === selectedNode?.id)) {
      setSelectedNode(null);
    }

    // Save to history (once for all deletions)
    if (deletedNodes.length > 0) {
      saveToHistory();
    }

    // Trigger validation after deletion
    triggerValidationRef.current?.();
  }, [isViewOnly, wsContext, selectedNode, saveToHistory]);

  // Duplicate a node
  const handleDuplicateNode = useCallback((nodeId: string) => {
    const node = nodesRef.current.find(n => n.id === nodeId);
    if (!node || nodeId === '__start__') return;

    // Save to history before duplicating
    saveToHistory();

    const newId = `${node.type}_${Date.now()}`;
    const newPosition = {
      x: node.position.x + 50,
      y: node.position.y + 50,
    };
    const newNode: FlowNode = {
      ...node,
      id: newId,
      position: newPosition,
      selected: false,
      data: {
        ...node.data,
        label: `${node.data.label} (copy)`,
      },
    };

    // Optimistic update
    setNodes(nds => [...nds, newNode]);
    toast.success('Node duplicated');

    // Emit WebSocket event (if connected)
    wsContext?.emitNodeDuplicate(nodeId, {
      id: newId,
      name: `${node.data.label} (copy)`,
      x: newPosition.x,
      y: newPosition.y,
    });

    // Trigger validation after node duplication (structural change)
    triggerValidationRef.current?.();
  }, [setNodes, saveToHistory, wsContext]);

  // Toggle node enabled state
  const handleToggleEnabled = useCallback((nodeId: string) => {
    if (nodeId === '__start__') return;

    // Check if node is locked by another user (WebSocket mode)
    if (wsContext?.isNodeLockedByOther(nodeId)) {
      const lockOwner = wsContext.getNodeLockOwner(nodeId);
      toast.error(`Node is being edited by ${lockOwner?.userName || 'another user'}`);
      return;
    }

    let newEnabled = true;
    setNodes(nds => nds.map(node => {
      if (node.id === nodeId) {
        const currentEnabled = node.data.enabled !== false;
        newEnabled = !currentEnabled;
        return {
          ...node,
          data: {
            ...node.data,
            enabled: newEnabled,
          },
        };
      }
      return node;
    }));

    // Emit WebSocket event (if connected)
    wsContext?.emitNodeToggleEnabled(nodeId, newEnabled);
  }, [setNodes, wsContext]);

  // Copy selected nodes to clipboard
  const handleCopyNodes = useCallback(() => {
    const selectedNodes = nodes.filter(
      (node) => node.selected && node.id !== '__start__'
    );

    if (selectedNodes.length === 0) {
      return;
    }

    // Get IDs of selected nodes for filtering edges
    const selectedNodeIds = new Set(selectedNodes.map((n) => n.id));

    // Only copy edges that connect selected nodes to each other
    const selectedEdges = edges.filter(
      (edge) => selectedNodeIds.has(edge.source) && selectedNodeIds.has(edge.target)
    );

    setClipboard({
      nodes: selectedNodes,
      edges: selectedEdges,
    });

    toast.success(`${selectedNodes.length} node${selectedNodes.length > 1 ? 's' : ''} copied`);
  }, [nodes, edges]);

  // Paste nodes from clipboard
  const handlePasteNodes = useCallback(() => {
    if (!clipboard || clipboard.nodes.length === 0) {
      return;
    }

    // Save to history before pasting
    saveToHistory();

    // Calculate offset for pasted nodes (50px right and down from original)
    const PASTE_OFFSET = 50;

    // Create ID mapping for old -> new IDs
    const idMapping: Record<string, string> = {};

    // Create new nodes with new IDs and offset positions
    const newNodes: FlowNode[] = clipboard.nodes.map((node) => {
      const newId = nanoid();
      idMapping[node.id] = newId;

      return {
        ...node,
        id: newId,
        position: {
          x: node.position.x + PASTE_OFFSET,
          y: node.position.y + PASTE_OFFSET,
        },
        selected: true, // Select the pasted nodes
        data: {
          ...node.data,
          label: `${node.data.label} (copy)`,
        },
      };
    });

    // Create new edges with updated source/target IDs
    const newEdges: FlowEdge[] = clipboard.edges.map((edge) => ({
      ...edge,
      id: `edge-${nanoid()}`,
      source: idMapping[edge.source],
      target: idMapping[edge.target],
    }));

    // Deselect all current nodes and add new ones
    setNodes((nds) => [
      ...nds.map((n) => ({ ...n, selected: false })),
      ...newNodes,
    ]);

    setEdges((eds) => [...eds, ...newEdges]);

    // Emit pasted nodes and edges via WebSocket using batch operation
    if (wsContext) {
      const version = wsContext.version;
      const operations: any[] = [];

      // Add node:add operations
      newNodes.forEach((node) => {
        const nodeConfig = nodeConfigForSync(node.data as Record<string, unknown>);

        operations.push({
          type: 'node:add' as const,
          version,
          payload: {
            node: {
              id: node.id,
              type: node.type,
              name: node.data.label || node.data.name || node.type,
              description: node.data.description || '',
              enabled: node.data.enabled ?? true,
              x: node.position.x,
              y: node.position.y,
              parent_id: node.parentId || null,
              port_orientation: node.data.port_orientation === 'vertical' ? 'vertical' : 'horizontal',
              render_height: Math.round(node.measured?.height || Number(node.data.render_height) || 0) || null,
              // All type-specific configs go inside 'config' to match backend format
              config: nodeConfig,
            },
          },
        });
      });

      // Add edge:connect operations
      newEdges.forEach((edge) => {
        operations.push({
          type: 'edge:connect' as const,
          version,
          payload: {
            source: edge.source,
            target: edge.target,
            sourceHandle: edge.sourceHandle || undefined,
          },
        });
      });

      if (operations.length > 0) {
        wsContext.emitBatch(operations);
      }
    }

    toast.success(`${newNodes.length} node${newNodes.length > 1 ? 's' : ''} pasted`);
  }, [clipboard, setNodes, setEdges, saveToHistory, wsContext]);

  // Keyboard shortcuts for copy, paste, duplicate, undo, redo
  useKeyboardShortcuts({
    nodesRef,
    onCopy: handleCopyNodes,
    onPaste: handlePasteNodes,
    onUndo: handleUndo,
    onRedo: handleRedo,
    disabled: isViewOnly,
  });

  const onConnect = useCallback(
    (connection: Connection) => {
      if (isViewOnly || !connection.source || !connection.target) return;
      if (connection.target === '__start__') {
        toast.error('Start node cannot have incoming connections');
        return;
      }

      const sourceNode = nodesRef.current.find((node) => node.id === connection.source);
      const targetNode = nodesRef.current.find((node) => node.id === connection.target);
      const sourceType = String(sourceNode?.data.nodeType || sourceNode?.type || '');
      const targetType = String(targetNode?.data.nodeType || targetNode?.type || '');
      if (isNoteNodeType(sourceType) || isNoteNodeType(targetType)) {
        toast.error('Notes do not connect to workflow nodes');
        return;
      }
      if (isTriggerNodeType(targetType)) {
        toast.error('Triggers cannot have incoming connections');
        return;
      }
      if (isResponseNodeType(sourceType)) {
        toast.error('Response is terminal and cannot have outgoing connections');
        return;
      }
      const sourcePort = connection.sourceHandle || 'out';
      if (isContainerNode(sourceType) || sourcePort === 'body' || sourcePort === 'exit') {
        toast.error('Container flow is defined by membership and its exit setting');
        return;
      }

      saveToHistory();
      const nextEdge: FlowEdge = {
        id: `edge-${connection.source}-${sourcePort}-${connection.target}`,
        source: connection.source,
        sourceHandle: sourcePort,
        target: connection.target,
        targetHandle: connection.targetHandle || 'in',
        type: 'default',
        data: { source_port: sourcePort },
      };
      setEdges((currentEdges) => addEdge(nextEdge, currentEdges));

      const routingConfig = readRoutingConfig(sourceNode, sourceType);
      if (routingConfig && isBranchRoutingType(sourceType, routingConfig)) {
        const updates: Record<string, unknown> = {};
        if (sourcePort === 'default') {
          updates.default_target = connection.target;
        } else if (sourcePort.startsWith('branch-')) {
          const index = Number(sourcePort.slice('branch-'.length));
          const branches = [...(routingConfig.expression_branches || [])];
          if (Number.isInteger(index) && branches[index]) {
            branches[index] = { ...branches[index], target: connection.target };
            updates.expression_branches = branches;
          }
        } else if (sourcePort.startsWith('branch:')) {
          const key = sourcePort.slice('branch:'.length);
          updates.routes = { ...(routingConfig.routes || {}), [key]: connection.target };
        } else if (sourcePort.startsWith('route:')) {
          const key = sourcePort.slice('route:'.length);
          updates.routes = { ...(routingConfig.routes || {}), [key]: connection.target };
        }

        if (Object.keys(updates).length > 0) {
          const patch = routingConfigPatch(sourceType, routingConfig, updates);
          setNodes((currentNodes) => currentNodes.map((node) =>
            node.id === connection.source
              ? { ...node, data: { ...node.data, ...patch } }
              : node
          ));
          wsContext?.emitNodeUpdate(connection.source, { config: patch });
        }
      }

      wsContext?.emitEdgeConnect(connection.source, connection.target, sourcePort);
      triggerValidationRef.current?.();
    },
    [isViewOnly, saveToHistory, setEdges, setNodes, wsContext],
  );

  const handleEdgesChange = useCallback((changes: EdgeChange<FlowEdge>[]) => {
    if (isViewOnly) return;
    const removedEdges = changes
      .filter((change) => change.type === 'remove')
      .map((change) => edgesRef.current.find((edge) => edge.id === change.id))
      .filter((edge): edge is FlowEdge => Boolean(edge));

    if (removedEdges.length > 0) {
      historyRef.current = [...historyRef.current, {
        nodes: nodesRef.current.map((node) => ({ ...node, data: { ...node.data } })),
        edges: edgesRef.current.map((edge) => ({ ...edge })),
      }].slice(-20);

      const patches = new Map<string, Record<string, unknown>>();
      for (const removedEdge of removedEdges) {
        const node = nodesRef.current.find((candidate) => candidate.id === removedEdge.source);
        const nodeType = String(node?.data.nodeType || node?.type || '');
        const config = readRoutingConfig(node, nodeType);
        const port = removedEdge.sourceHandle || 'out';
        if (config && isBranchRoutingType(nodeType, config)) {
          const updates: Record<string, unknown> = {};
          if (port === 'default') {
            updates.default_target = null;
          } else if (port.startsWith('branch-')) {
            const index = Number(port.slice('branch-'.length));
            const branches = [...(config.expression_branches || [])];
            if (Number.isInteger(index) && branches[index]) {
              branches[index] = { ...branches[index], target: '' };
              updates.expression_branches = branches;
            }
          } else if (port.startsWith('branch:') || port.startsWith('route:')) {
            const key = port.slice(port.indexOf(':') + 1);
            updates.routes = { ...(config.routes || {}), [key]: '' };
          }
          if (Object.keys(updates).length > 0) {
            patches.set(removedEdge.source, routingConfigPatch(nodeType, config, updates));
          }
        }
        wsContext?.emitEdgeDisconnect(
          removedEdge.source,
          removedEdge.target,
          removedEdge.sourceHandle || undefined,
        );
      }

      if (patches.size > 0) {
        setNodes((currentNodes) => currentNodes.map((node) => {
          const patch = patches.get(node.id);
          return patch ? { ...node, data: { ...node.data, ...patch } } : node;
        }));
        patches.forEach((patch, nodeId) => wsContext?.emitNodeUpdate(nodeId, { config: patch }));
      }
      triggerValidationRef.current?.();
    }

    setEdges((currentEdges) => applyEdgeChanges(changes, currentEdges));
  }, [isViewOnly, setEdges, setNodes, wsContext]);

  // Callback for when output card is clicked — deep-links into the Runs tab
  // (the panel effect switches tabs; here we surface the panel on compact
  // breakpoints and keep the collapsed-rail indicator in sync).
  const handleOutputClick = useCallback((nodeId: string, nodeLabel: string, output: any) => {
    setSelectedOutputNode({ id: nodeId, label: nodeLabel, output, runId });
    setRightPanelActiveTab('runs');
    if (isTablet) setIsRightPanelExpanded(true);
    if (isMobile) setIsRightPanelDrawerOpen(true);
  }, [runId, isTablet, isMobile]);

  // handleInterruptSubmit is provided by useWorkflowExecution hook

  const onDragOver = useCallback((event: React.DragEvent) => {
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
  }, []);

  const onDrop = useCallback(
    (event: React.DragEvent) => {
      event.preventDefault();

      // Disable adding nodes while workflow is running or in view-only mode
      if (isRunning || isViewOnly) return;

      const data = event.dataTransfer.getData("application/reactflow");

      if (!data) return;

      const nodeData = JSON.parse(data);

      // Use screenToFlowPosition to correctly handle zoom and pan
      const position = reactFlowInstance.screenToFlowPosition({
        x: event.clientX,
        y: event.clientY,
      });

      // The drag payload carries the palette key as `type`; `nodeType` is the
      // literal type this node is persisted as (they differ for the routing
      // types while AUTHOR_SPLIT_NODE_TYPES is false).
      const droppedType = String(nodeData.nodeType || nodeData.type);
      const newNode: FlowNode = {
        id: nanoid(),
        type: droppedType,
        position,
        connectable: isConnectableNodeType(droppedType),
        ...(isContainerNode(droppedType)
          ? { style: { width: CONTAINER_MIN_WIDTH, height: CONTAINER_MIN_HEIGHT } }
          : {}),
        data: {
          ...nodeData, // Include all node data (llm_config, agent_config, etc.)
          label: nodeData.label,
          description: nodeData.description,
        },
      };

      // Save to history before adding node for undo support
      saveToHistory();

      // Optimistic update
      setNodes((nds) => sortContainersFirst(nds.concat(newNode)));

      // Emit WebSocket event (if connected)
      wsContext?.emitNodeAdd({
        id: newNode.id,
        type: droppedType,
        name: nodeData.label || '',
        description: nodeData.description || '',
        enabled: true,
        x: Math.round(position.x),
        y: Math.round(position.y),
        port_orientation: nodeData.port_orientation === 'vertical' ? 'vertical' : 'horizontal',
        config: nodeConfigForSync(nodeData),
      });

      // Trigger validation after node addition (structural change)
      triggerValidationRef.current?.();
    },
    [setNodes, reactFlowInstance, isRunning, isViewOnly, wsContext, saveToHistory]
  );

  // ── Quick-add: add the next node from a terminal source handle ──────────────
  // New node is placed to the right of the source; ~node width (260) + gap.
  const QUICK_ADD_OFFSET_X = 340;
  // Node-anchored panels (quick-add / replace / add-elements) freeze at the
  // screen position captured when they open — panning/zooming must not drag
  // them around. Once the anchor's current projection drifts past this
  // distance from its at-open projection, the panel closes instead of
  // floating detached from its node. Small jitters stay under the threshold.
  const NODE_PANEL_ANCHOR_DRIFT_PX = 96;
  const [quickAdd, setQuickAdd] = useState<{
    x: number;
    y: number;
    sourceNodeId: string;
    sourceHandleId?: string;
    flowPosition: { x: number; y: number };
  } | null>(null);

  // Drag from a source handle and release on empty canvas → open the picker at
  // the drop point (React Flow native). Valid drops fall through to onConnect.
  const onConnectEnd = useCallback<OnConnectEnd>(
    (event, connectionState) => {
      if (isViewOnly || isRunning) return;
      if (connectionState.isValid) return;
      const fromNode = connectionState.fromNode;
      const fromHandle = connectionState.fromHandle;
      if (!fromNode || fromHandle?.type !== "source") return;
      const point = "changedTouches" in event ? event.changedTouches[0] : event;
      const flowPosition = reactFlowInstance.screenToFlowPosition({
        x: point.clientX,
        y: point.clientY,
      });
      setQuickAdd({
        x: point.clientX,
        y: point.clientY,
        sourceNodeId: fromNode.id,
        sourceHandleId: fromHandle?.id ?? undefined,
        flowPosition,
      });
    },
    [reactFlowInstance, isViewOnly, isRunning]
  );

  // "+" affordance on a terminal node → open the picker anchored to the right.
  const handleQuickAddOpen = useCallback(
    (sourceNodeId: string, sourceHandleId?: string) => {
      if (isViewOnly || isRunning) return;
      const node = nodes.find((n) => n.id === sourceNodeId);
      if (!node) return;
      const flowPosition = { x: node.position.x + QUICK_ADD_OFFSET_X, y: node.position.y };
      const screen = reactFlowInstance.flowToScreenPosition(flowPosition);
      setQuickAdd({ x: screen.x, y: screen.y, sourceNodeId, sourceHandleId, flowPosition });
    },
    [nodes, reactFlowInstance, isViewOnly, isRunning]
  );

  // "Connect {integration}" on a node face → same add-credential dialog the
  // inspector uses. Stable identity so the node catalog context stays memoized.
  const handleAddCredentialFromNode = useCallback((integrationName: string) => {
    setAddCredentialDialog({ open: true, integrationName, integrationData: null });
  }, []);

  // ── Replace / Add-elements panels (sampled node affordances) ───────────────
  const [replacePanel, setReplacePanel] = useState<{
    x: number;
    y: number;
    nodeId: string;
    currentType: string;
    anchorFlow: { x: number; y: number };
  } | null>(null);
  const [elementsPanel, setElementsPanel] = useState<{
    x: number;
    y: number;
    nodeId: string;
    nodeType: string;
    anchorFlow: { x: number; y: number };
  } | null>(null);

  const nodeSidePanelScreenPos = useCallback(
    (nodeId: string) => {
      const node = nodes.find((n) => n.id === nodeId);
      if (!node) return null;
      const anchorFlow = { x: node.position.x + 300, y: node.position.y };
      const screen = reactFlowInstance.flowToScreenPosition(anchorFlow);
      return { node, x: screen.x, y: screen.y, anchorFlow };
    },
    [nodes, reactFlowInstance]
  );

  const handleReplaceOpen = useCallback(
    (nodeId: string) => {
      if (isViewOnly || isRunning) return;
      const anchor = nodeSidePanelScreenPos(nodeId);
      if (!anchor) return;
      setElementsPanel(null);
      setReplacePanel({
        x: anchor.x,
        y: anchor.y,
        nodeId,
        // Presented type, so a pre-split routing node checks the palette row
        // the user actually picked. handleReplacePick re-derives the node's
        // real type for config reads.
        currentType: effectiveRoutingTypeOf(anchor.node) || "llm",
        anchorFlow: anchor.anchorFlow,
      });
    },
    [isViewOnly, isRunning, nodeSidePanelScreenPos]
  );

  // Swaps the node's type in place: id/position/edges preserved, config reset
  // to the new type's defaults. The ws protocol has no type field on
  // node:update, so persistence rides delete + re-add (same id) + edge
  // re-emits — peers converge on the same graph.
  const handleReplacePick = useCallback(
    (type: string) => {
      const rp = replacePanel;
      setReplacePanel(null);
      if (!rp || isViewOnly || isRunning) return;
      if (type === rp.currentType) return;
      const node = nodes.find((n) => n.id === rp.nodeId);
      if (!node) return;

      const nodeData = createDefaultNodeData(type, builderDetails);
      const nextType = String(nodeData.nodeType);
      const becomesContainer = isContainerNode(nextType);

      saveToHistory();
      setNodes((nds) =>
        sortContainersFirst(
          nds.map((n) =>
            n.id === rp.nodeId
              ? {
                  ...n,
                  type: nextType,
                  data: nodeData,
                  connectable: isConnectableNodeType(nextType),
                  style: becomesContainer
                    ? { width: CONTAINER_MIN_WIDTH, height: CONTAINER_MIN_HEIGHT }
                    : undefined,
                }
              : n,
          ),
        )
      );

      const handles = nodeData.handles as { target?: boolean; source?: boolean };
      const preservedEdges = edges.filter((edge) =>
        (edge.target === rp.nodeId && handles.target === true) ||
        (edge.source === rp.nodeId && handles.source === true && !becomesContainer)
      );
      setEdges((currentEdges) => currentEdges.filter((edge) =>
        edge.source !== rp.nodeId && edge.target !== rp.nodeId
      ).concat(preservedEdges));

      wsContext?.emitNodeDelete(rp.nodeId);
      wsContext?.emitNodeAdd({
        id: rp.nodeId,
        type: nextType,
        name: (nodeData.label as string) || "",
        description: (nodeData.description as string) || "",
        enabled: true,
        x: Math.round(node.position.x),
        y: Math.round(node.position.y),
        parent_id: node.parentId || null,
        port_orientation: nodeData.port_orientation === "vertical" ? "vertical" : "horizontal",
        config: nodeConfigForSync(nodeData),
      });
      for (const e of preservedEdges) {
        wsContext?.emitEdgeConnect(e.source, e.target, e.sourceHandle ?? undefined);
      }

      setSelectedNode((prev) =>
        prev?.id === rp.nodeId ? { ...prev, type: nextType, data: nodeData } : prev
      );
      triggerValidationRef.current?.();
    },
    [replacePanel, nodes, edges, isViewOnly, isRunning, builderDetails, saveToHistory, setNodes, setEdges, wsContext]
  );

  const handleAddElementsOpen = useCallback(
    (nodeId: string) => {
      if (isViewOnly || isRunning) return;
      const anchor = nodeSidePanelScreenPos(nodeId);
      if (!anchor) return;
      setReplacePanel(null);
      setElementsPanel({
        x: anchor.x,
        y: anchor.y,
        nodeId,
        nodeType: effectiveRoutingTypeOf(anchor.node) || "llm",
        anchorFlow: anchor.anchorFlow,
      });
    },
    [isViewOnly, isRunning, nodeSidePanelScreenPos]
  );

  // Selecting an element focuses the node's Config tab (selection auto-opens
  // the inspector); the panel itself never mutates node data.
  const handleAddElementsSelect = useCallback(() => {
    const ep = elementsPanel;
    setElementsPanel(null);
    if (!ep) return;
    const node = nodes.find((n) => n.id === ep.nodeId);
    if (node) setSelectedNode(node);
  }, [elementsPanel, nodes]);

  // Wired to the canvas onMove (fires on every pan/zoom, including scroll-pan
  // which never produces the outside-pointerdown that would otherwise close
  // these panels). Panels render from their at-open snapshot, so once the
  // anchor drifts past NODE_PANEL_ANCHOR_DRIFT_PX they'd sit detached — close
  // them instead. Sub-threshold jitter leaves them up.
  const closePanelsOnAnchorDrift = useCallback(() => {
    if (!quickAdd && !replacePanel && !elementsPanel) return;
    const drifted = (
      anchorFlow: { x: number; y: number },
      openedAt: { x: number; y: number }
    ) => {
      const current = reactFlowInstance.flowToScreenPosition(anchorFlow);
      return (
        Math.hypot(current.x - openedAt.x, current.y - openedAt.y) >
        NODE_PANEL_ANCHOR_DRIFT_PX
      );
    };
    if (quickAdd && drifted(quickAdd.flowPosition, quickAdd)) setQuickAdd(null);
    if (replacePanel && drifted(replacePanel.anchorFlow, replacePanel)) setReplacePanel(null);
    if (elementsPanel && drifted(elementsPanel.anchorFlow, elementsPanel)) setElementsPanel(null);
  }, [quickAdd, replacePanel, elementsPanel, reactFlowInstance]);

  // Picking a type creates the node + connecting edge through the same store
  // triad as onDrop (history → local state → socket emit) so realtime
  // collaboration and undo keep working.
  // Rail pencil → open the side-peek Config tab for this node. Selection
  // auto-switches the panel to the inspector; the explicit tab request covers
  // the already-selected case (user parked on another tab).
  const handleNodeEditOpen = useCallback(
    (nodeId: string) => {
      const node = nodes.find((n) => n.id === nodeId);
      if (!node) return;
      setSelectedNode(node);
      requestPanelTab("inspector");
      if (isTablet) setIsRightPanelExpanded(true);
      if (isMobile) setIsRightPanelDrawerOpen(true);
    },
    [nodes, requestPanelTab, isTablet, isMobile]
  );

  const handleRenameNode = useCallback(
    (nodeId: string, label: string) => {
      handleUpdateNode(nodeId, { label });
    },
    [handleUpdateNode]
  );

  // Which node-anchored panel is open — drives the rail's active button state.
  const openNodePanel = useMemo(
    () =>
      replacePanel
        ? { nodeId: replacePanel.nodeId, kind: "replace" as const }
        : quickAdd
        ? { nodeId: quickAdd.sourceNodeId, kind: "quick-add" as const }
        : null,
    [replacePanel, quickAdd]
  );

  const handleQuickAddPick = useCallback(
    (type: string) => {
      const qa = quickAdd;
      setQuickAdd(null);
      if (!qa || isViewOnly || isRunning) return;
      // Creating a node is authorship, so the node this drag creates continues
      // the direction the flow is already in. Connecting to a node that already
      // exists is NOT authorship and must leave its orientation alone — which is
      // why this lives here, where a node is constructed, and not in onConnect.
      // Cancelling the picker never reaches this line, so it changes nothing.
      const nodeData: Record<string, unknown> = {
        ...createDefaultNodeData(type, builderDetails),
        port_orientation: orientationForCreatedNode(
          nodesRef.current.find((node) => node.id === qa.sourceNodeId),
        ),
      };
      // The literal type persisted — see createDefaultNodeData / authoredNodeType.
      const nextType = String(nodeData.nodeType);
      const newNode: FlowNode = {
        id: nanoid(),
        type: nextType,
        position: qa.flowPosition,
        connectable: isConnectableNodeType(nextType),
        ...(isContainerNode(nextType)
          ? { style: { width: CONTAINER_MIN_WIDTH, height: CONTAINER_MIN_HEIGHT } }
          : {}),
        data: nodeData,
      };
      saveToHistory();
      setNodes((nds) => sortContainersFirst(nds.concat(newNode)));
      wsContext?.emitNodeAdd({
        id: newNode.id,
        type: nextType,
        name: (nodeData.label as string) || "",
        description: (nodeData.description as string) || "",
        enabled: true,
        x: Math.round(qa.flowPosition.x),
        y: Math.round(qa.flowPosition.y),
        port_orientation: nodeData.port_orientation === "vertical" ? "vertical" : "horizontal",
        config: nodeConfigForSync(nodeData),
      });
      if (!isNoteNodeType(nextType) && !isTriggerNodeType(nextType)) {
        setEdges((eds) =>
          addEdge(
            {
              source: qa.sourceNodeId,
              target: newNode.id,
              sourceHandle: qa.sourceHandleId ?? null,
              targetHandle: 'in',
            },
            eds
          )
        );
        wsContext?.emitEdgeConnect(qa.sourceNodeId, newNode.id, qa.sourceHandleId || undefined);
      }
      triggerValidationRef.current?.();
    },
    [quickAdd, isViewOnly, isRunning, builderDetails, saveToHistory, setNodes, setEdges, wsContext]
  );

  const handleExport = useCallback(() => {
    exportWorkflow(nodes, edges, currentWorkflowName);
    toast.success("Workflow exported");
  }, [nodes, edges, currentWorkflowName]);

  // Validation logic extracted to useWorkflowValidation hook
  // Provides: validateWorkflow, validationErrors, setValidationErrors, triggerValidation, triggerValidationRef

  // Empty set for invalidNodeIds - validation is now on-demand when Run is clicked
  const emptyInvalidNodeIds = useMemo(() => new Set<string>(), []);

  // Node context values are now passed directly to NodeContextProvider
  // which handles memoization internally for each sub-context
  const isCompactNode = isMobile || isTablet;

  // Note: handleSave removed - all workflow operations are now handled via WebSocket
  // - Workflow creation: Sidebar "+" button → WebSocket event
  // - Workflow updates: Auto-saved via WebSocket on each operation

  // Delete workflow handler
  const handleDelete = useCallback(async () => {
    if (isDeleting) return;

    try {
      setIsDeleting(true);

      if (isNew) {
        // New workflow (not saved to DB yet) - just navigate away
        router.push(ROUTES.CANVAS);
      } else {
        // Existing workflow - delete from API
        if (workflowId && workflowId !== 'new') {
          await workflowsAPI.deleteWorkflow(workflowId);

          // Remove from store immediately so the canvas-list redirect
          // doesn't navigate back to this (now deleted) workflow
          useWorkflowSyncStore.getState().removeWorkflowFromList(workflowId);

          toast.success("Workflow deleted");

          // Emit event to update sidebar
          if (typeof window !== 'undefined') {
            window.dispatchEvent(new Event('workflow-deleted'));
          }

          router.push(ROUTES.CANVAS);
        }
      }
    } catch (error) {
      console.error("Failed to delete workflow:", error);
      if (error instanceof WorkflowApiError && error.code === 'WORKFLOW_CALLED_BY_ANOTHER_WORKFLOW' && error.callers.length > 0) {
        toast.error("Workflow is called by other workflows", {
          description: `Remove it from ${error.callers.join(', ')} before deleting.`,
        });
      } else {
        toast.error("Failed to delete workflow", {
          description: error instanceof Error ? error.message : undefined,
        });
      }
    } finally {
      setIsDeleting(false);
      setShowDeleteDialog(false);
    }
  }, [isDeleting, isNew, workflowId, router]);

  // Get input fields from state_schema
  const workflowInputFields = useMemo(() => {
    const fields = getDBSchema()?.workflow?.state_schema?.fields || {};
    return Object.entries(fields)
      .filter(([_, field]: [string, any]) => field.required)
      .map(([key, field]: [string, any]) => ({
        key,
        type: field.type,
        description: field.description || ''
      }));
  }, [getDBSchema]);

  const runTriggers = useMemo(() => nodes
    .filter((node) => isTriggerNodeType(node.data.nodeType || node.type))
    .map((node) => ({
      id: node.id,
      label: String(node.data.label || node.id),
      type: String(node.data.nodeType || node.type),
    })), [nodes]);
  const [selectedTriggerId, setSelectedTriggerId] = useState("");

  // Initialize runInput when dialog opens
  useEffect(() => {
    if (showRunDialog) {
      const initialInput: Record<string, string> = {};
      workflowInputFields.forEach(field => {
        const rawValue = inputParameters[field.key];
        // Normalize parameter - extract value from new format
        if (rawValue && typeof rawValue === 'object' && 'value' in rawValue) {
          // Handle wrapped value format
          const innerValue = rawValue.value;
          if (innerValue && typeof innerValue === 'object') {
            initialInput[field.key] = JSON.stringify(innerValue, null, 2);
          } else {
            initialInput[field.key] = String(innerValue || '');
          }
        } else if (rawValue && typeof rawValue === 'object') {
          // Handle objects and arrays - serialize as JSON
          initialInput[field.key] = JSON.stringify(rawValue, null, 2);
        } else {
          initialInput[field.key] = String(rawValue ?? '');
        }
      });
      setRunInput(initialInput);
      setRunInputErrors({});
      if (runTriggers.length > 0) {
        const manual = runTriggers.find((trigger) => trigger.type === 'manual_trigger');
        setSelectedTriggerId((current) => runTriggers.some((trigger) => trigger.id === current) ? current : (manual?.id || runTriggers[0].id));
      } else {
        setSelectedTriggerId("");
      }
    }
  }, [showRunDialog, workflowInputFields, inputParameters, setRunInput, runTriggers]);

  // Cleanup EventSource on unmount
  useEffect(() => {
    return () => {
      if (eventSourceRef.current) {
        eventSourceRef.current.close();
        eventSourceRef.current = null;
      }
    };
  }, []);

  // Handle opening run dialog - validates first
  const handleOpenRunDialog = useCallback(() => {
    if (!getDBSchema()) {
      toast.error('Workflow not saved yet');
      return;
    }

    // Validate workflow before opening dialog
    const validation = validateWorkflow();
    if (!validation.valid) {
      // Show validation errors in the error panel
      setValidationErrors(validation.errors);
      return;
    }

    // Validation passed - clear any previous errors and open dialog
    setValidationErrors([]);
    setShowRunDialog(true);
  }, [getDBSchema, validateWorkflow]);

  const handleRunInputChange = useCallback((key: string, value: string) => {
    setRunInput(prev => ({ ...prev, [key]: value }));
    setRunInputErrors(prev => {
      if (!prev[key]) return prev;
      const next = { ...prev };
      delete next[key];
      return next;
    });
  }, [setRunInput]);

  // Handle run workflow - validates required inputs, then passes current nodes and edges to hook
  const handleRunWorkflow = useCallback(async () => {
    const errors: Record<string, string> = {};
    workflowInputFields.forEach((field) => {
      if (!(runInput[field.key] ?? '').trim()) {
        errors[field.key] = `${field.key} is required. Enter a value to run the workflow.`;
      }
    });
    setRunInputErrors(errors);
    if (Object.keys(errors).length > 0) return;
    if (runTriggers.length > 1 && !selectedTriggerId) return;
    await executeWorkflow(nodes, edges, runTriggers.length > 1 ? selectedTriggerId : undefined);
  }, [workflowInputFields, runInput, executeWorkflow, nodes, edges, runTriggers.length, selectedTriggerId]);

  // handleStopWorkflow is provided by useWorkflowExecution hook

  // Hand the failed run to Composer. The message embeds the executor run_id +
  // failed node + error so Composer has immediate context; it reads the rest
  // (input_snapshot/output_summary) itself via get_workflow_run, fixes the
  // workflow, and offers to re-test. POST /composer/chat happens in the right
  // panel's composer:send-message listener; a 409 (chat mid-question) is
  // surfaced by the composer store (toast + the open question is re-rendered).
  const handleFixWithComposer = useCallback(() => {
    if (!errorDialogData.show) return;

    const { runId: failedRunId, errorNode, error } = errorDialogData;
    const runClause = failedRunId ? ` (run_id=${failedRunId})` : '';
    const nodeClause = errorNode
      ? `The node \`${errorNode}\` errored:`
      : 'It errored:';
    const message = `A run of this workflow failed${runClause}. ${nodeClause}\n\n${error}\n\nInvestigate the cause and propose a fix to the workflow, then offer to re-test.`;

    // Close the error dialog so the (modal) overlay doesn't block the composer.
    setErrorDialogData(prev => ({ ...prev, show: false }));

    // Reveal the composer for this device, then focus the chat + send.
    if (isMobile) {
      setIsRightPanelDrawerOpen(true);
    } else {
      setIsRightPanelExpanded(true);
    }
    window.dispatchEvent(
      new CustomEvent('composer:send-message', { detail: { message } })
    );
  }, [errorDialogData, isMobile]);

  // Show loading state while WebSocket is connecting or workflow data is being loaded
  // Only applies to existing workflows (not new ones)
  const isWorkflowLoading = !isNew && wsContext && (isConnecting || (!loadedWorkflow && !notFound && nodes.length === 0));

  // Show 404 if workflow not found via WebSocket
  if (notFound && !isNew) {
    return (
      <div className="flex h-full w-full items-center justify-center">
        <div className="flex flex-col items-center gap-4 text-center p-8">
          <AlertCircle strokeWidth={1.5} className="h-12 w-12 text-destructive" />
          <div>
            <h2 className="text-xl font-semibold mb-2">Workflow not found</h2>
            <p className="text-sm text-muted-foreground">This workflow doesn&apos;t exist or you don&apos;t have access to it.</p>
          </div>
          <Button
            variant="outline"
            onClick={() => router.push(ROUTES.CANVAS)}
          >
            Back to Workflows
          </Button>
        </div>
      </div>
    );
  }

  // Single per-render schema snapshot shared by the top bar, panel mounts,
  // and dialogs (repeated inline getDBSchema() calls during render each
  // tripped react-hooks/refs).
  const dbSchemaSnapshot = getDBSchema();

  return (
    <div className="relative flex h-full w-full flex-col">
      {/* Loading overlay while WebSocket is connecting */}
      {isWorkflowLoading && (
        <div className="absolute inset-0 z-50 flex items-center justify-center bg-background/80 backdrop-blur-xs">
          <AnimatedLogoLoader />
        </div>
      )}
      {/* Global builder top bar (Figma 2:328 / 2:2229) */}
      <WorkflowTopBar
        isViewOnly={isViewOnly}
        isRunning={isRunning}
        isAIBuilding={isAIBuilding}
        onRunClick={handleOpenRunDialog}
        onStopClick={handleStopWorkflow}
        onDeployClick={handleOpenDeploymentDialog}
        onOpenApiClick={handleOpenDeploymentDialogApi}
        onViewRuns={handleViewRunsFromTopBar}
        liveDeploymentId={currentLiveDeploymentId}
        workflowName={currentWorkflowName}
        onRenameWorkflow={() => setShowRenameDialog(true)}
        onDeleteWorkflow={() => setShowDeleteDialog(true)}
        onAutoLayout={SERVER_WORKFLOW_LAYOUT_ENABLED && !isNew ? handleAutoLayout : undefined}
        isAutoLayouting={isAutoLayouting}
        onInviteClick={organizationSlug ? handleInviteClick : undefined}
        currentSchema={dbSchemaSnapshot.workflow}
        presence={
          wsContext && wsContext.users.length > 0 ? (
            <ActiveUsers
              users={wsContext.users}
              currentUserId={wsContext.currentUserId}
              currentUserEmail={user?.primaryEmailAddress?.emailAddress}
              maxVisible={isMobile ? 2 : 3}
              onUserClick={handleUserAvatarClick}
              followingUserId={followingUserId}
              onFollowUser={setFollowingUserId}
            />
          ) : null
        }
      />
      {/* Canvas + side-peek row */}
      <div className="relative flex min-h-0 w-full flex-1">
      {/* Main canvas area */}
      <div className="flex-1 min-w-0 relative overflow-hidden">
      {/* Floating Interrupt Input Panel - Fixed position at bottom */}
      {interruptData && (() => {
        const schema = interruptData.resumeSchema;
        const properties = schema?.properties || {};
        const required = schema?.required || [];
        const examples = interruptData.examples || {};

        // Separate required and optional fields
        const requiredFields = Object.entries(properties).filter(([key]) => required.includes(key));
        const optionalFields = Object.entries(properties).filter(([key]) => !required.includes(key));

        // Render a form field based on property schema
        const renderField = (key: string, prop: any, isRequired: boolean) => {
          const value = interruptFormValues[key];
          const description = prop.description || '';
          const fieldId = `interrupt-field-${key}`;

          // Enum type - render as select
          if (prop.enum && Array.isArray(prop.enum)) {
            return (
              <div key={key} className="space-y-1">
                <Label htmlFor={fieldId} className="text-xs font-medium">
                  {key.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase())}
                  {isRequired && <span className="text-destructive ml-1">*</span>}
                </Label>
                {description && (
                  <p className="text-[11px] text-muted-foreground">{description}</p>
                )}
                <Select
                  value={value || ''}
                  onValueChange={(v) => setInterruptFormValues(prev => ({ ...prev, [key]: v }))}
                  disabled={isResuming}
                >
                  <SelectTrigger id={fieldId} className="h-8 text-xs">
                    <SelectValue placeholder={`Select ${key.replace(/_/g, ' ')}`} />
                  </SelectTrigger>
                  <SelectContent>
                    {prop.enum.map((option: string) => (
                      <SelectItem key={option} value={option} className="text-xs">
                        {option.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase())}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            );
          }

          // Boolean type - render as switch
          if (prop.type === 'boolean') {
            return (
              <div key={key} className="flex items-center justify-between">
                <div className="space-y-0.5">
                  <Label htmlFor={fieldId} className="text-xs font-medium">
                    {key.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase())}
                    {isRequired && <span className="text-destructive ml-1">*</span>}
                  </Label>
                  {description && (
                    <p className="text-[11px] text-muted-foreground">{description}</p>
                  )}
                </div>
                <Switch
                  id={fieldId}
                  checked={value || false}
                  onCheckedChange={(v) => setInterruptFormValues(prev => ({ ...prev, [key]: v }))}
                  disabled={isResuming}
                />
              </div>
            );
          }

          // Number/Integer type
          if (prop.type === 'integer' || prop.type === 'number') {
            return (
              <div key={key} className="space-y-1">
                <Label htmlFor={fieldId} className="text-xs font-medium">
                  {key.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase())}
                  {isRequired && <span className="text-destructive ml-1">*</span>}
                </Label>
                {description && (
                  <p className="text-[11px] text-muted-foreground">{description}</p>
                )}
                <Input
                  id={fieldId}
                  type="number"
                  inputMode={prop.type === 'integer' ? 'numeric' : 'decimal'}
                  value={value ?? ''}
                  onChange={(e) => setInterruptFormValues(prev => ({
                    ...prev,
                    [key]: e.target.value ? Number(e.target.value) : undefined
                  }))}
                  placeholder={`Enter ${key.replace(/_/g, ' ')}`}
                  className="h-8 text-xs"
                  disabled={isResuming}
                  min={prop.minimum}
                  max={prop.maximum}
                />
              </div>
            );
          }

          // String type - render as input or textarea based on minLength
          const isLongText = prop.minLength && prop.minLength > 20;
          if (isLongText) {
            return (
              <div key={key} className="space-y-1">
                <Label htmlFor={fieldId} className="text-xs font-medium">
                  {key.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase())}
                  {isRequired && <span className="text-destructive ml-1">*</span>}
                </Label>
                {description && (
                  <p className="text-[11px] text-muted-foreground">{description}</p>
                )}
                <Textarea
                  id={fieldId}
                  value={value || ''}
                  onChange={(e) => setInterruptFormValues(prev => ({ ...prev, [key]: e.target.value }))}
                  placeholder={`Enter ${key.replace(/_/g, ' ')}${prop.minLength ? ` (min ${prop.minLength} chars)` : ''}`}
                  className="text-xs min-h-[60px] resize-none"
                  disabled={isResuming}
                />
              </div>
            );
          }

          // Default: string input
          return (
            <div key={key} className="space-y-1">
              <Label htmlFor={fieldId} className="text-xs font-medium">
                {key.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase())}
                {isRequired && <span className="text-destructive ml-1">*</span>}
              </Label>
              {description && (
                <p className="text-[11px] text-muted-foreground">{description}</p>
              )}
              <Input
                id={fieldId}
                value={value || ''}
                onChange={(e) => setInterruptFormValues(prev => ({ ...prev, [key]: e.target.value }))}
                placeholder={`Enter ${key.replace(/_/g, ' ')}`}
                className="h-8 text-xs"
                disabled={isResuming}
              />
            </div>
          );
        };

        // Check if form is valid (all required fields filled)
        // Handle boolean false as valid, only reject undefined/null/empty string
        const isFormValid = required.every((field: string) => {
          const value = interruptFormValues[field];
          // Boolean false is valid, only empty string/null/undefined are invalid
          if (typeof value === 'boolean') return true;
          if (typeof value === 'number') return true; // 0 is valid
          return value !== undefined && value !== null && value !== '';
        });

        return (
          <div className="absolute bottom-4 left-1/2 -translate-x-1/2 z-50 pointer-events-auto">
            <div className="p-4 bg-(--panel-bg) border border-(--panel-border) rounded-xl shadow-(--panel-shadow) backdrop-blur-2xl w-[min(450px,calc(100vw-2rem))] max-h-[70dvh] overflow-hidden flex flex-col">
              {/* Header */}
              <div className="flex items-center gap-2 mb-3">
                <div className="h-6 w-6 rounded-full bg-(--status-pending-0) flex items-center justify-center flex-shrink-0 motion-safe:animate-pulse">
                  <PauseCircle strokeWidth={1.5} className="h-4 w-4 text-(--status-pending-1)" />
                </div>
                <div className="flex-1">
                  <h3 className="text-sm font-semibold">
                    Waiting for Input
                  </h3>
                  <p className="text-xs text-muted-foreground">
                    Node: {String(nodes.find(n => n.id === interruptData.nodeId)?.data?.label || 'Interrupt')}
                  </p>
                </div>
              </div>

              {/* Message */}
              <p className="text-xs mb-3 whitespace-pre-wrap leading-relaxed max-h-[80px] overflow-y-auto">
                {interruptData.message || 'Please provide input to continue'}
              </p>

              {/* Quick Fill Examples */}
              {Object.keys(examples).length > 0 && (
                <div className="mb-3">
                  <p className="text-[11px] text-muted-foreground mb-1.5">Quick fill:</p>
                  <div className="flex flex-wrap gap-1.5">
                    {Object.entries(examples).map(([exampleName, exampleValues]: [string, any]) => (
                      <Button
                        key={exampleName}
                        size="sm"
                        variant="outline"
                        className="h-6 px-2 text-[11px]"
                        onClick={() => setInterruptFormValues(exampleValues)}
                        disabled={isResuming}
                      >
                        {exampleName.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase())}
                      </Button>
                    ))}
                  </div>
                </div>
              )}

              {/* Scrollable Form Content */}
              <div className="flex-1 overflow-y-auto space-y-3 pr-1">
                {/* Required Fields */}
                {requiredFields.length > 0 && (
                  <div className="space-y-3">
                    {requiredFields.map(([key, prop]) => renderField(key, prop, true))}
                  </div>
                )}

                {/* Optional Fields (Collapsible) */}
                {optionalFields.length > 0 && (
                  <div className="border-t border-border pt-2">
                    <button
                      type="button"
                      className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground focus-visible:text-foreground transition-colors"
                      onClick={() => setShowOptionalFields(!showOptionalFields)}
                    >
                      <ChevronRight size={14} strokeWidth={1.5} className={cn("transition-transform", showOptionalFields && "rotate-90")} />
                      Optional fields ({optionalFields.length})
                    </button>
                    {showOptionalFields && (
                      <div className="mt-2 space-y-3 pl-2 border-l-2 border-border">
                        {optionalFields.map(([key, prop]) => renderField(key, prop, false))}
                      </div>
                    )}
                  </div>
                )}

                {/* Fallback for no schema - simple input */}
                {!schema && (
                  <div className="space-y-1">
                    <Label htmlFor="interrupt-field-response" className="text-xs font-medium">
                      Response
                    </Label>
                    <Input
                      id="interrupt-field-response"
                      value={interruptFormValues.response || ''}
                      onChange={(e) => setInterruptFormValues({ response: e.target.value })}
                      placeholder="Enter your response…"
                      className="h-8 text-xs"
                      disabled={isResuming}
                      autoFocus
                    />
                  </div>
                )}
              </div>

              {/* Submit Button */}
              <div className="mt-3 pt-3 border-t border-border">
                <Button
                  className="w-full h-9"
                  onClick={() => handleInterruptSubmit(interruptFormValues)}
                  disabled={isResuming || (schema && !isFormValid)}
                >
                  {isResuming ? (
                    <>
                      <Loader2 size={16} strokeWidth={1.5} className="motion-safe:animate-spin mr-2" />
                      Resuming…
                    </>
                  ) : (
                    <>
                      <Send size={16} strokeWidth={1.5} className="mr-2" />
                      Submit & Resume Workflow
                    </>
                  )}
                </Button>
              </div>
            </div>
          </div>
        );
      })()}

      {/* Top Left Area - Status Badges & Preview Schema Button */}
      <div className={cn("absolute z-50 pointer-events-auto flex items-center gap-1.5", isMobile ? "top-2 left-2" : "top-4 left-4")}>
        {/* Status Badges - Only show when there are badges */}
        {(isRunning || isAIBuilding || isViewOnly) && (
          <StatusBadges
            isRunning={isRunning}
            isAIBuilding={isAIBuilding}
            isViewOnly={isViewOnly}
            isMobile={isMobile}
          />
        )}
      </div>

      {/* Workflow name moved into the global top bar (WorkflowTopBar title) */}

      {/* Validation Error List - Top Right - appears after Run button click when there are errors */}
      {validationErrors.length > 0 && !isRunning && (
        <ValidationErrorPanel
          validationErrors={validationErrors}
          isMobile={isMobile}
          isTablet={isTablet}
          setValidationErrors={setValidationErrors}
          handleValidationErrorClick={handleValidationErrorClick}
        />
      )}

      <div
        className="absolute inset-0 z-0"
        onDragOver={onDragOver}
        onDrop={onDrop}
      >
        {/* Target Selection Mode Banner */}
        {isChatTargetSelectionMode && (
          <div className="absolute top-20 left-1/2 -translate-x-1/2 z-50 bg-primary text-primary-foreground px-4 py-2 rounded-lg shadow-lg flex items-center gap-3 animate-in fade-in slide-in-from-top-2">
            <div className="w-2 h-2 rounded-full bg-primary-foreground motion-safe:animate-pulse" />
            <span className="text-sm font-medium">Click on nodes to select targets for AI modification</span>
            <Badge variant="secondary" className="ml-2">
              {chatSelectedTargets.length} selected
            </Badge>
          </div>
        )}
        <NodeContextProvider
          // Execution context values (change during workflow runs)
          executionState={executionState}
          isRunning={isRunning}
          nodeOutputs={nodeOutputs}
          interruptData={interruptData}
          // Selection context values (change during user interactions)
          isChatTargetSelectionMode={isChatTargetSelectionMode}
          chatSelectedTargets={chatSelectedTargets}
          invalidNodeIds={emptyInvalidNodeIds}
          selectedNodeId={selectedNode?.id || null}
          openNodePanel={openNodePanel}
          // Actions context values (stable callbacks)
          isViewOnly={isViewOnly}
          isCompactNode={isCompactNode}
          onDelete={isViewOnly ? () => {} : requestDeleteNode}
          onOutputClick={handleOutputClick}
          onDuplicate={isViewOnly ? () => {} : handleDuplicateNode}
          onToggleEnabled={isViewOnly ? () => {} : handleToggleEnabled}
          onReplace={isViewOnly ? undefined : handleReplaceOpen}
          onAddElements={isViewOnly ? undefined : handleAddElementsOpen}
          onEdit={isViewOnly ? undefined : handleNodeEditOpen}
          onRename={isViewOnly ? undefined : handleRenameNode}
          // Catalog context values (tool logos + inline config)
          availableTools={availableTools}
          providers={providers}
          onConfigChange={isViewOnly ? () => {} : handleUpdateNode}
          onQuickAdd={isViewOnly ? undefined : handleQuickAddOpen}
          hasCredentialForIntegration={hasCredentialForIntegration}
          onAddCredential={isViewOnly ? undefined : handleAddCredentialFromNode}
        >
          <Canvas
            edges={edges}
            edgeTypes={edgeTypes}
            fitView
            fitViewOptions={fitViewOptions}
            nodes={nodes}
            nodeTypes={nodeTypes}
            panOnDrag={panMode}
            nodesDraggable={!isCanvasLocked}
            nodesConnectable={!isCanvasLocked}
            elementsSelectable={!isCanvasLocked}
            onNodesChange={onNodesChange}
            onNodesDelete={isViewOnly ? undefined : handleNodesDelete}
            onEdgesChange={handleEdgesChange}
            onConnect={onConnect}
            onConnectEnd={isViewOnly ? undefined : onConnectEnd}
            onNodeClick={handleNodeClick}
            onNodeDoubleClick={handleNodeDoubleClick}
            onNodeDragStart={handleNodeDragStart}
            onNodeDragStop={handleNodeDragStop}
            onSelectionDragStart={handleSelectionDragStart}
            onSelectionDragStop={handleSelectionDragStop}
            onPaneClick={handlePaneClick}
            onMouseMove={handlePaneMouseMove}
            onMove={closePanelsOnAnchorDrift}
            proOptions={{ hideAttribution: true }}
            translateExtent={[[-3000, -2000], [6000, 4000]]}
            nodeExtent={[[-2700, -1500], [5700, 3500]]}
          >
            {/* Aligned dot grid PLUS a dot at every cell center: base layer +
                an overlay offset by half the gap (its dots land mid-cell). The
                overlay MUST keep bgColor=transparent or its surface fill would
                paint over the base layer's dots at z -1; unique ids required
                for stacked Backgrounds. Colors via the --canvas-bg /
                --canvas-dot token knobs; pans/zooms natively. */}
            {/* Corner + center dot lattice in ONE pattern tile — replaces the
                two stacked <Background> layers whose per-frame pattern
                re-rasterization stuttered pan/drag (see the component's WHY). */}
            <CanvasDotsBackground gap={13} size={2.2} />
            {/* Dropped into the slot the retired ConnectionStatus chip held:
                RF panels carry margin:15px, so bottom -5px/-11px lands the bar
                at the canvas's 10px desktop / 4px mobile bottom-left inset. */}
            <Controls
              className={cn(
                isMobile ? "bottom-[-11px]! left-[-8px]!" : "bottom-[-5px]! left-[-5px]!"
              )}
              panMode={panMode}
              onPanModeChange={setPanMode}
              interactive={!isCanvasLocked}
              onInteractiveChange={(enabled) => setIsCanvasLocked(!enabled)}
              fitViewOptions={controlsFitViewOptions}
            />
            {/* Remote user cursors */}
            {wsContext?.remoteCursors && wsContext.remoteCursors.size > 0 && (
              <RemoteCursors cursors={wsContext.remoteCursors} users={wsContext.users} />
            )}
          </Canvas>
        </NodeContextProvider>

        {/* Quick-add node-type picker (rendered outside the transformed React
            Flow subtree so its fixed positioning anchors to the viewport). */}
        {quickAdd && (
          <NodeTypePicker
            x={quickAdd.x}
            y={quickAdd.y}
            onPick={handleQuickAddPick}
            onClose={() => setQuickAdd(null)}
          />
        )}
        {replacePanel && (
          <NodeReplacePanel
            x={replacePanel.x}
            y={replacePanel.y}
            currentType={replacePanel.currentType}
            onPick={handleReplacePick}
            onClose={() => setReplacePanel(null)}
          />
        )}
        {elementsPanel && (
          <NodeAddElementsPanel
            x={elementsPanel.x}
            y={elementsPanel.y}
            nodeType={elementsPanel.nodeType}
            onSelect={handleAddElementsSelect}
            onClose={() => setElementsPanel(null)}
          />
        )}

        {/* Active Users moved to the global top bar (WorkflowTopBar presence) */}

        <AddCredentialDialog
          open={addCredentialDialog?.open ?? false}
          onOpenChange={(open) => setAddCredentialDialog(open ? addCredentialDialog : null)}
          preSelectedTool={addCredentialDialog?.integrationName}
          preSelectedToolData={addCredentialDialog?.integrationData}
          onSuccess={async () => {
            const integrationName = addCredentialDialog?.integrationName;
            const fresh = await refetchCredentials();

            // Auto-select the newly added credential on the current tool node
            if (integrationName && selectedNode) {
              const creds = credentialsForIntegration(fresh, integrationName);
              if (creds.length > 0) {
                // Pick the most recently created credential
                const newest = [...creds].sort((a, b) =>
                  new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
                )[0];
                const nodeData = selectedNode.data as Record<string, any>;
                const toolConfig = nodeData?.tool_config || {};
                const tool = toolConfig.tool || {};
                if (tool.integration_name === integrationName) {
                  handleUpdateNode(selectedNode.id, {
                    tool_config: {
                      ...toolConfig,
                      tool: { ...tool, credential_id: newest.credential_id },
                    },
                  });
                }
              }
            }

            setAddCredentialDialog(null);
          }}
        />

        {/* Node Delete Confirmation Dialog */}
        <AlertDialog open={!!nodeToDelete} onOpenChange={(open) => !open && setNodeToDelete(null)}>
          <AlertDialogContent className={cn(isMobile && "max-w-[95vw]")}>
            <AlertDialogHeader>
              <AlertDialogTitle className={cn(isMobile && "text-sm")}>Delete node?</AlertDialogTitle>
              <AlertDialogDescription className={cn(isMobile && "text-xs")}>
                Are you sure you want to delete &quot;{nodeToDelete?.label}&quot;?
                This action cannot be undone and all connections to this node will be removed.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter className={cn(isMobile && "gap-2")}>
              <AlertDialogCancel className={cn(isMobile && "h-8 px-3")}>
                Cancel
              </AlertDialogCancel>
              <AlertDialogAction
                className={cn(
                  "bg-destructive text-destructive-foreground hover:bg-destructive/90",
                  isMobile && "h-8 px-3"
                )}
                onClick={() => {
                  if (nodeToDelete) {
                    handleDeleteNode(nodeToDelete.id);
                    setNodeToDelete(null);
                  }
                }}
              >
                Delete
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>

      </div>

      <Dialog open={isPreviewOpen} onOpenChange={setIsPreviewOpen}>
        <DialogContent className={cn(
          "overflow-y-auto",
          isMobile ? "max-w-[95vw] max-h-[70vh]" : isTablet ? "max-w-2xl max-h-[75vh]" : "max-w-4xl max-h-[80vh]"
        )}>
          <DialogHeader>
            <DialogTitle>Database schema preview</DialogTitle>
            <DialogDescription>
              This is how your current workflow will be saved to the database
            </DialogDescription>
          </DialogHeader>

          <div className="relative">
            <pre className={cn(
              "bg-muted rounded-lg overflow-x-auto",
              isMobile ? "p-2 text-[11px]" : "p-4 text-xs"
            )}>
              <code>{JSON.stringify(dbSchemaSnapshot, null, 2)}</code>
            </pre>
            <Button
              size="sm"
              variant="outline"
              className={cn(
                "absolute",
                isMobile ? "top-1 right-1 h-6 text-[11px] px-2" : "top-2 right-2"
              )}
              onClick={() => {
                navigator.clipboard.writeText(JSON.stringify(getDBSchema(), null, 2));
                toast.success("Schema copied to clipboard");
              }}
            >
              Copy
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* Run Workflow Input Dialog */}
      <RunWorkflowDialog
        showRunDialog={showRunDialog}
        setShowRunDialog={setShowRunDialog}
        isMobile={isMobile}
        workflowInputFields={workflowInputFields}
        runInput={runInput}
        handleRunInputChange={handleRunInputChange}
        runInputErrors={runInputErrors}
        handleRunWorkflow={handleRunWorkflow}
        triggers={runTriggers}
        selectedTriggerId={selectedTriggerId}
        onTriggerChange={setSelectedTriggerId}
      />

      {/* Run-failed dialog → "Fix with Composer" */}
      <WorkflowRunErrorDialog
        data={errorDialogData}
        onOpenChange={(open) => setErrorDialogData(prev => ({ ...prev, show: open }))}
        onFixWithComposer={handleFixWithComposer}
        nodes={nodes}
        isMobile={isMobile}
      />

      {/* Delete Confirmation Dialog */}
      <AlertDialog open={showDeleteDialog} onOpenChange={setShowDeleteDialog}>
        <AlertDialogContent className={cn(isMobile && "max-w-[95vw]")}>
          <AlertDialogHeader>
            <AlertDialogTitle className={cn(isMobile && "text-sm")}>Delete workflow?</AlertDialogTitle>
            <AlertDialogDescription className={cn(isMobile && "text-xs")}>
              Are you sure you want to delete &quot;{currentWorkflowName}&quot;? This action cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter className={cn(isMobile && "gap-2")}>
            <AlertDialogCancel disabled={isDeleting} className={cn(isMobile && "h-8 px-3")}>
              Cancel
            </AlertDialogCancel>
            <AlertDialogAction
              className={cn(
                "bg-destructive text-destructive-foreground hover:bg-destructive/90",
                isMobile && "h-8 px-3"
              )}
              onClick={(e) => {
                e.preventDefault();
                handleDelete();
              }}
              disabled={isDeleting}
            >
              {isDeleting ? "Deleting…" : "Delete"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {/* Rename Workflow Dialog */}
      <RenameWorkflowDialog
        showRenameDialog={showRenameDialog}
        setShowRenameDialog={setShowRenameDialog}
        isRenaming={isRenaming}
        setRenameValue={setRenameValue}
        currentWorkflowName={currentWorkflowName}
        renameValue={renameValue}
        handleRenameWorkflow={handleRenameWorkflow}
        isMobile={isMobile}
      />
      </div>
      {/* Right Panel - Responsive: Desktop (floating side-peek over the canvas), Tablet (collapsible), Mobile (drawer) */}
      {isDesktop && (
        /* --peek-base: the opaque header-matched surface — the side-peek is a
           persistent work surface, canvas nodes must never ghost through. */
        <div className="absolute top-2 right-2 bottom-2 z-100 w-[348px] overflow-hidden rounded-xl border border-(--peek-border) bg-(--peek-base) shadow-xs">
          <WorkflowRightPanel
            selectedNode={selectedNode}
            onNodeClose={() => setSelectedNode(null)}
            onNodeUpdate={handleUpdateNode}
            onNodeDelete={handleDeleteNode}
            providers={providers}
            inactiveProviders={inactiveProviders}
            tools={availableTools}
            onAddCredential={(integrationName) => {
              setAddCredentialDialog({ open: true, integrationName, integrationData: null });
            }}
            disabled={isRunning || isAIBuilding || isViewOnly}
            isViewOnly={isViewOnly}
            availableNodes={nodes
              .filter(n => n.id !== '__start__')
              .map(n => ({
                id: n.id,
                label: String(n.data?.label || n.id),
                type: String(n.data?.nodeType || n.type || 'unknown')
              }))
            }
            nodes={nodes}
            edges={edges}
            currentSchema={dbSchemaSnapshot.workflow}
            onSchemaUpdate={handleChatSchemaUpdate}
            onWorkflowRefresh={() => {
              // Trigger workflow refresh after Composer changes
              const schema = getDBSchema();
              if (schema?.workflow) {
                handleChatSchemaUpdate(schema.workflow);
              }
            }}
            workflowId={workflowId}
            nodeOutputs={nodeOutputs}
            selectedOutputNode={selectedOutputNode}
            onOutputViewed={() => setSelectedOutputNode(null)}
            tabRequest={panelTabRequest}
          />
        </div>
      )}
      {isTablet && (
        <div
          className={cn(
            "shrink-0 h-full border-l border-border transition-[width] duration-200 ease-out relative z-10 bg-background",
            isRightPanelExpanded ? "w-[280px]" : "w-11"
          )}
        >
          {isRightPanelExpanded ? (
            <WorkflowRightPanel
              selectedNode={selectedNode}
              onNodeClose={() => setSelectedNode(null)}
              onNodeUpdate={handleUpdateNode}
              onNodeDelete={handleDeleteNode}
              providers={providers}
              inactiveProviders={inactiveProviders}
              tools={availableTools}
              onAddCredential={(integrationName) => {
                setAddCredentialDialog({ open: true, integrationName, integrationData: null });
              }}
              disabled={isRunning || isAIBuilding || isViewOnly}
              isViewOnly={isViewOnly}
              availableNodes={nodes
                .filter(n => n.id !== '__start__')
                .map(n => ({
                  id: n.id,
                  label: String(n.data?.label || n.id),
                  type: String(n.data?.nodeType || n.type || 'unknown')
                }))
              }
              nodes={nodes}
              edges={edges}
              currentSchema={dbSchemaSnapshot.workflow}
              onSchemaUpdate={handleChatSchemaUpdate}
              onWorkflowRefresh={() => {
                const schema = getDBSchema();
                if (schema?.workflow) {
                  handleChatSchemaUpdate(schema.workflow);
                }
              }}
              workflowId={workflowId}
              nodeOutputs={nodeOutputs}
              selectedOutputNode={selectedOutputNode}
              onOutputViewed={() => setSelectedOutputNode(null)}
              onCollapse={() => setIsRightPanelExpanded(false)}
              isCollapsible
              tabRequest={panelTabRequest}
            />
          ) : (
            <WorkflowRightPanelCollapsed
              onExpand={(tab) => {
                if (tab) setRightPanelActiveTab(tab);
                setIsRightPanelExpanded(true);
              }}
              hasSelectedNode={!!selectedNode}
              hasOutputs={Object.keys(nodeOutputs).length > 0}
              activeTab={rightPanelActiveTab}
            />
          )}
        </div>
      )}
      {isMobile && (
        <>
          <WorkflowRightPanelFAB
            onClick={() => setIsRightPanelDrawerOpen(true)}
            hasSelectedNode={!!selectedNode}
            hasOutputs={Object.keys(nodeOutputs).length > 0}
          />
          <WorkflowRightPanelDrawer
            isOpen={isRightPanelDrawerOpen}
            onOpenChange={setIsRightPanelDrawerOpen}
            selectedNode={selectedNode}
            onNodeClose={() => setSelectedNode(null)}
            onNodeUpdate={handleUpdateNode}
            onNodeDelete={handleDeleteNode}
            providers={providers}
            inactiveProviders={inactiveProviders}
            tools={availableTools}
            onAddCredential={(integrationName) => {
              setAddCredentialDialog({ open: true, integrationName, integrationData: null });
            }}
            disabled={isRunning || isAIBuilding || isViewOnly}
            isViewOnly={isViewOnly}
            availableNodes={nodes
              .filter(n => n.id !== '__start__')
              .map(n => ({
                id: n.id,
                label: String(n.data?.label || n.id),
                type: String(n.data?.nodeType || n.type || 'unknown')
              }))
            }
            nodes={nodes}
            edges={edges}
            currentSchema={dbSchemaSnapshot.workflow}
            onSchemaUpdate={handleChatSchemaUpdate}
            onWorkflowRefresh={() => {
              const schema = getDBSchema();
              if (schema?.workflow) {
                handleChatSchemaUpdate(schema.workflow);
              }
            }}
            workflowId={workflowId}
            nodeOutputs={nodeOutputs}
            selectedOutputNode={selectedOutputNode}
            onOutputViewed={() => setSelectedOutputNode(null)}
            tabRequest={panelTabRequest}
          />
        </>
      )}
      </div>
      {/* Deployment Dialog */}
      <WorkflowDeploymentDialog
        open={isDeploymentDialogOpen}
        onOpenChange={setIsDeploymentDialogOpen}
        initialTab={deploymentDialogTab}
        workflowId={workflowId}
        workflowName={currentWorkflowName}
        workflowSchema={isDeploymentDialogOpen ? dbSchemaSnapshot?.workflow : undefined}
        liveDeploymentId={currentLiveDeploymentId}
        onDeploySuccess={(deployment) => {
          setCurrentLiveDeploymentId(deployment.id);
          toast.success('Workflow published');
        }}
      />
    </div>
  );
}

// Outer wrapper component with ReactFlowProvider and WebSocket
export function WorkflowCanvas(props: WorkflowCanvasProps) {
  const { organizationId, isLoading: isOrgLoading } = useAppOrganization();
  const { user } = useUser();

  // No keys - let component handle workflow changes via useEffect
  // WebSocket is enabled for existing workflows with an organization
  const enableWebSocket = !props.isNew && Boolean(props.workflowId) && Boolean(organizationId);

  // Show loading indicator while organization is being loaded from localStorage
  if (isOrgLoading) {
    return (
      <div className="flex h-full w-full items-center justify-center bg-background">
        <AnimatedLogoLoader />
      </div>
    );
  }

  // Show error if no organization is selected (required for WebSocket)
  if (!props.isNew && !organizationId) {
    return (
      <div className="flex h-full w-full items-center justify-center">
        <div className="flex flex-col items-center gap-2 text-center p-4">
          <AlertCircle strokeWidth={1.5} className="h-8 w-8 text-destructive" />
          <p className="text-sm text-muted-foreground">No organization selected. Please select an organization to continue.</p>
        </div>
      </div>
    );
  }

  return (
    <ReactFlowProvider>
      {enableWebSocket && organizationId ? (
        <WorkflowSocketProvider workflowId={props.workflowId} organizationId={organizationId} currentUserId={user?.id || null}>
          <WorkflowCanvasInner {...props} />
        </WorkflowSocketProvider>
      ) : (
        <WorkflowCanvasInner {...props} />
      )}
    </ReactFlowProvider>
  );
}
