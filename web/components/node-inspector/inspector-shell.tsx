"use client";

import { memo, useMemo } from "react";
import { ScrollArea } from "@/components/ui/scroll-area";
import { InspectorConnections } from "./inspector-connections";
import { InspectorEmpty } from "./inspector-empty";
import { cn } from "@/lib/utils";
import { getAvailableOutputsForNode } from "@/lib/workflow/reference-utils";
import type { Node as FlowNode, Edge as FlowEdge } from "@xyflow/react";
import type { Provider, ToolDefinition, BuilderDetailsResponse } from "@/lib/drafts/types";
import type { Credential } from "@/types/credentials";
import { useBuilderDetails } from "@/hooks/use-builder-details";
import { useCredentials } from "@/hooks/use-credentials";
import { useWorkflowResponsive } from "@/hooks/use-workflow-responsive";
import { effectiveRoutingTypeOf } from "@/lib/workflow/routing-node";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

// Node type inspector components - will be added as we create them
import { LLMInspector } from "./node-types/llm-inspector";
import { AgentInspector } from "./node-types/agent-inspector";
import { ToolInspector } from "./node-types/tool-inspector";
import { FunctionInspector } from "./node-types/function-inspector";
import { TransformerInspector } from "./node-types/transformer-inspector";
import { ConditionalInspector } from "./node-types/conditional-inspector";
import { IfElseInspector } from "./node-types/if-else-inspector";
import { LLMRouterInspector } from "./node-types/llm-router-inspector";
import { LoopInspector } from "./node-types/loop-inspector";
import { InterruptInspector } from "./node-types/interrupt-inspector";
import { KnowledgeInspector } from "./node-types/knowledge-inspector";
import { FilesInspector } from "./node-types/files-inspector";
import { GuardrailsInspector } from "./node-types/guardrails-inspector";
import { StartInspector } from "./node-types/start-inspector";
import { EndInspector } from "./node-types/end-inspector";
import { MetadataDrivenInspector } from "./node-types/metadata-driven-inspector";

export interface InspectorShellProps {
  node: FlowNode | null;
  onClose: () => void;
  onUpdate: (nodeId: string, updates: Partial<FlowNode["data"]>) => void;
  onDelete?: (nodeId: string) => void;
  providers: Provider[];
  inactiveProviders: Provider[];
  tools: ToolDefinition[];
  onAddCredential: (integrationName: string) => void;
  disabled?: boolean;
  availableNodes?: Array<{ id: string; label: string; type: string }>;
  nodes?: FlowNode[];
  edges?: FlowEdge[];
  workflowId?: string;
}

// Common props passed to all node type inspectors
export interface NodeInspectorCommonProps {
  node: FlowNode;
  onUpdate: (updates: Partial<FlowNode["data"]>) => void;
  disabled: boolean;
  availableOutputs: ReturnType<typeof getAvailableOutputsForNode>;
}

// Credentials type from store
export interface CredentialsAccess {
  getCredentialsForIntegration: (integrationName: string) => Credential[];
  hasCredentialForIntegration: (integrationName: string) => boolean;
}

// Extended props for nodes that need providers/credentials
export interface NodeInspectorWithProvidersProps extends NodeInspectorCommonProps {
  providers: Provider[];
  inactiveProviders: Provider[];
  credentials: CredentialsAccess;
  onAddCredential: (integrationName: string) => void;
}

// Extended props for nodes that need tools
export interface NodeInspectorWithToolsProps extends NodeInspectorWithProvidersProps {
  tools: ToolDefinition[];
}

// Extended props for conditional nodes
export interface NodeInspectorWithRoutesProps extends NodeInspectorWithProvidersProps {
  availableNodes: Array<{ id: string; label: string; type: string }>;
  nodes?: FlowNode[];
  edges?: FlowEdge[];
}

// Extended props for inspectors whose hints depend on sibling nodes' configs,
// not just on this node's upstream outputs.
export interface NodeInspectorWithGraphProps extends NodeInspectorCommonProps {
  nodes: FlowNode[];
}

function InspectorShellComponent({
  node,
  onClose,
  onUpdate,
  onDelete,
  providers,
  inactiveProviders,
  tools,
  onAddCredential,
  disabled = false,
  availableNodes = [],
  nodes = [],
  edges = [],
  workflowId,
}: InspectorShellProps) {
  // Get responsive state
  const { isTablet, isMobile } = useWorkflowResponsive();
  const isCompact = isTablet || isMobile;

  // Builder details + credentials from React Query
  const { builderDetails } = useBuilderDetails();
  const { credentials: credentialsData, getCredentialsForIntegration, hasCredentialForIntegration } = useCredentials();

  // Identity tracks the underlying credentials data so memoized child
  // inspectors re-render when credentials change
  const credentialsAccess = useMemo<CredentialsAccess>(
    () => ({ getCredentialsForIntegration, hasCredentialForIntegration }),
    [getCredentialsForIntegration, hasCredentialForIntegration, credentialsData]
  );

  // Create a stable key from nodes data to detect structured output schema changes
  const nodesConfigKey = useMemo(() => {
    return nodes.map(n => {
      const data = n.data as Record<string, any>;
      // Track LLM structured output schemas specifically
      const llmSchema = data?.llm_config?.structured_output_schema;
      // Track tool configs as well
      const toolConfig = data?.tool_config?.tool;
      return `${n.id}|${llmSchema ? JSON.stringify(llmSchema) : 'null'}|${toolConfig ? `${toolConfig.integration_name}:${toolConfig.service_name}` : 'null'}`;
    }).join('||');
  }, [nodes]);

  // Compute available outputs for reference autocomplete
  const availableOutputs = useMemo(() => {
    if (!node) return [];
    return getAvailableOutputsForNode(node.id, nodes, edges, builderDetails);
  }, [node, nodes, edges, builderDetails, nodesConfigKey]);

  // Helper to create update function scoped to current node
  const handleUpdate = useMemo(() => {
    if (!node) return () => {};
    return (updates: Partial<FlowNode["data"]>) => {
      onUpdate(node.id, updates);
    };
  }, [node, onUpdate]);

  // Empty state
  if (!node) {
    return <InspectorEmpty />;
  }

  // Inspector selection follows the node's *effective* type: a pre-split
  // `conditional` opens the If/Else, LLM Router or Loop inspector matching its
  // `condition_type`, rather than a generic one with a condition-type picker
  // on a node the user chose by behaviour. Each of those inspectors reads and
  // writes the config key the node actually owns, so the payload is unchanged.
  const nodeType = effectiveRoutingTypeOf(node) || node.type || "llm";

  // Render node-type specific inspector
  const renderInspector = () => {
    const commonProps: NodeInspectorCommonProps = {
      node,
      onUpdate: handleUpdate,
      disabled,
      availableOutputs,
    };

    const providerProps: NodeInspectorWithProvidersProps = {
      ...commonProps,
      providers,
      inactiveProviders,
      credentials: credentialsAccess,
      onAddCredential,
    };

    const toolProps: NodeInspectorWithToolsProps = {
      ...providerProps,
      tools,
    };

    const routeProps: NodeInspectorWithRoutesProps = {
      ...providerProps,
      availableNodes,
      nodes,
      edges,
    };

    const graphProps: NodeInspectorWithGraphProps = {
      ...commonProps,
      nodes,
    };

    switch (nodeType) {
      case "llm":
        return <LLMInspector {...providerProps} />;
      case "agent":
        return <AgentInspector {...toolProps} />;
      case "tool":
        return <ToolInspector {...toolProps} />;
      case "function":
        return <FunctionInspector {...commonProps} />;
      case "transformer":
        return <TransformerInspector {...commonProps} />;
      case "if_else":
        return <IfElseInspector {...routeProps} />;
      case "llm_router":
        return <LLMRouterInspector {...routeProps} />;
      case "loop":
        return <LoopInspector {...routeProps} />;
      case "conditional":
        // Unreachable: effectiveRoutingTypeOf maps every pre-split node onto
        // one of the three cases above. Retained as the safety net for a node
        // whose config cannot be read at all, since the legacy shape must stay
        // editable through this deploy cycle.
        return <ConditionalInspector {...routeProps} />;
      case "interrupt":
        return <InterruptInspector {...commonProps} />;
      case "knowledge":
        return <KnowledgeInspector {...commonProps} />;
      case "files":
        // Keyed by node: the file-id advanced-mode toggle is transient state,
        // and inspectors render unkeyed — without this it would carry over to
        // the next files node selected.
        return <FilesInspector key={node.id} {...graphProps} />;
      case "guardrails":
        return <GuardrailsInspector {...providerProps} />;
      case "workflow":
      case "manual_trigger":
      case "schedule_trigger":
      case "webhook_trigger":
      case "api_trigger":
      case "evaluator":
      case "wait":
      case "memory":
      case "note":
      case "response":
        return (
          <MetadataDrivenInspector
            {...commonProps}
            workflowId={workflowId}
            providers={providers}
            inactiveProviders={inactiveProviders}
            definition={(builderDetails?.node_types as unknown as Record<string, import("@/lib/drafts/types").MetadataDrivenNodeType | undefined>)?.[nodeType]}
          />
        );
      case "start":
        return <StartInspector {...commonProps} />;
      case "end":
        return <EndInspector {...commonProps} />;
      default:
        return (
          <div className="p-4 text-sm text-muted-foreground text-center">
            Unknown node type: {nodeType}
          </div>
        );
    }
  };

  // Node identity header (rename/delete/close) is unmounted per the Figma
  // config-tab anatomy; its relocation is handled outside this component.
  void onClose;
  void onDelete;

  return (
    <div className="flex flex-col h-full node-inspector-density">
      {/* Scrollable content. The viewport's Radix content wrapper is inline-styled
          display:table (min-content sizing), so one unshrinkable leaf widens the
          whole column and defeats every truncate below — force it back to block. */}
      <ScrollArea className="flex-1 min-h-0 [&_[data-radix-scroll-area-viewport]>div]:block! [&_[data-radix-scroll-area-viewport]>div]:min-w-0! [&_[data-radix-scroll-area-viewport]>div]:max-w-full!">
        <div className={cn("min-w-0", isCompact ? "space-y-3 p-3" : "space-y-4 px-5 pt-4 pb-14")}>
          {node.id !== "__start__" && nodeType !== "end" && nodeType !== "note" && (
            <div className="space-y-2">
              <Label htmlFor={`port-orientation-${node.id}`} className="text-xs text-muted-foreground">
                Port orientation
              </Label>
              <Select
                value={node.data.port_orientation === "vertical" ? "vertical" : "horizontal"}
                onValueChange={(value: "horizontal" | "vertical") => handleUpdate({ port_orientation: value })}
                disabled={disabled}
              >
                <SelectTrigger id={`port-orientation-${node.id}`} className="h-8 text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="horizontal">Horizontal · left to right</SelectItem>
                  <SelectItem value="vertical">Vertical · top to bottom</SelectItem>
                </SelectContent>
              </Select>
            </div>
          )}
          {renderInspector()}
        </div>
      </ScrollArea>

      {/* Connections panel (sticky at bottom) */}
      {nodeType !== "note" && (
        <InspectorConnections
          availableOutputs={availableOutputs}
          defaultOpen={false}
        />
      )}
    </div>
  );
}

export const InspectorShell = memo(InspectorShellComponent);

// Re-export for backward compatibility
export { InspectorShell as NodeInspectorPanel };
