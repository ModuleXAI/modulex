// Modified for the self-hosted version of ModuleX.
"use client";

import { nodePrompt } from "@/lib/workflow/node-prompt";
import {
  Node,
  NodeContent,
  NodeFooter,
  NodeHeader,
  NodeTitle,
} from "@/components/ai-elements/node";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import {
  ArrowDownUp,
  ArrowRightLeft,
  CheckCircle2,
  Clock,
  Copy,
  CornerDownRight,
  ListPlus,
  MoreVertical,
  PauseCircle,
  Pencil,
  PencilLine,
  Plus,
  Power,
  RefreshCw,
  RotateCcw,
  Trash2,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { memo, useCallback, useEffect, useState, type ReactNode } from "react";
import { useNodeContext } from "@/contexts/node-contexts";
import {
  useInternalNode,
  useReactFlow,
  useNodeConnections,
  useUpdateNodeInternals,
} from "@xyflow/react";
import { getNodeTypeMeta } from "@/lib/workflow/node-type-meta";
import {
  effectiveRoutingType,
  isBranchRoutingType,
  isLoopType,
  loopConfigOf,
  readRoutingConfig,
} from "@/lib/workflow/routing-node";
import { NodeAvatar } from "@/components/workflow/nodes/node-avatar";
import { NodeTypeBadge } from "@/components/workflow/nodes/node-type-badge";
import {
  NodeInlineConfig,
  nodeMissingCredential,
} from "@/components/workflow/nodes/node-inline-config";
import { defaultProviderIconName, isLocalModulexIcon, resolveIconName } from "@/lib/icons";
import type { Provider, ToolDefinition } from "@/lib/drafts/types";
import {
  MEMBER_NODE_WIDTH,
  NODE_MIN_HEIGHT,
  NODE_WIDTH,
} from "@/lib/workflow/layout-geometry";

type NodeVisualState = "selected" | "invalid" | "running" | "completed" | "error";

export function nodeCardPresentation(parentId: unknown, viewportCompact: boolean) {
  const isContainerMember = typeof parentId === "string" && parentId.length > 0;
  return {
    isContainerMember,
    usesCompactChrome: isContainerMember || viewportCompact,
    showsDetails: !isContainerMember,
    width: isContainerMember ? MEMBER_NODE_WIDTH : NODE_WIDTH,
  };
}

// Resolve the header logo string for an integration node. Returns null for logic
// nodes and unconfigured integration nodes (the caller then shows the type icon).
function resolveNodeLogo(
  data: any,
  availableTools: ToolDefinition[],
  providers: Provider[]
): string | null {
  const type = data?.nodeType;
  if (type === "tool") {
    const integrationName = data?.tool_config?.tool?.integration_name;
    if (!integrationName) return null;
    return availableTools.find((t) => t.name === integrationName)?.logo || null;
  }
  if (type === "llm" || type === "agent") {
    const cfg = type === "llm" ? data?.llm_config?.llm : data?.agent_config?.llm;
    const integrationName: string | undefined = cfg?.integration_name;
    const providerId: string | undefined = cfg?.provider_id;
    if (!integrationName && !providerId) return null;
    const prov =
      providers.find((p) => p.name === integrationName) ||
      providers.find((p) => p.models?.some((m) => m.provider_id === providerId));
    if (prov?.logo) return prov.logo;
    if (providerId) {
      const candidate = defaultProviderIconName(providerId);
      return isLocalModulexIcon(resolveIconName(candidate)) ? candidate : null;
    }
    return null;
  }
  return null;
}

// Header TITLE for identity-driven nodes: the selected integration/provider
// name sits right of the header logo (QA 2026-07-19). Returns null when
// nothing is selected yet — the caller then shows "{Type} Node" beside the
// type's default icon — and for non-identity node types (label as before).
function resolveNodeIdentityTitle(
  data: any,
  availableTools: ToolDefinition[],
  providers: Provider[]
): string | null {
  const type = data?.nodeType;
  if (type === "tool") {
    const integrationName = data?.tool_config?.tool?.integration_name;
    if (!integrationName) return null;
    const def = availableTools.find((t) => t.name === integrationName);
    return def?.display_name || integrationName;
  }
  if (type === "llm" || type === "agent") {
    const cfg = type === "llm" ? data?.llm_config?.llm : data?.agent_config?.llm;
    const integrationName: string | undefined = cfg?.integration_name;
    const providerId: string | undefined = cfg?.provider_id;
    if (!integrationName && !providerId) return null;
    const prov =
      providers.find((p) => p.name === integrationName) ||
      providers.find((p) => p.models?.some((m) => m.provider_id === providerId));
    return prov?.display_name || integrationName || null;
  }
  return null;
}

const IDENTITY_NODE_TYPES = new Set(["llm", "agent", "tool"]);

// Micro-label for inset panels (PROMPT / OUTPUT / MESSAGE…). Light theme is
// plain near-black text; dark wraps it in a hairline chip — both ride the
// --node-label-chip-* tokens (transparent in light) so one markup path works.
function InsetLabel({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center rounded-[4px] border border-(--node-label-chip-border) bg-(--node-label-chip-bg) px-[2.5px] py-px text-[10.4px] font-medium uppercase leading-none text-foreground">
      {children}
    </span>
  );
}

// Neutral inset panel — the Figma container for prompt/code/message previews.
function InsetPanel({
  label,
  compact,
  className,
  children,
}: {
  label?: ReactNode;
  compact?: boolean;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div
      className={cn(
        "rounded-[7px] border border-(--node-inset-border) bg-(--node-inset)",
        compact ? "p-1.5" : "p-2",
        className
      )}
    >
      {label && <div className="mb-[2.5px] flex h-4 items-center">{label}</div>}
      {children}
    </div>
  );
}

// Footer status chip on status tokens (running=info per the sampled system).
const STATUS_CHIP: Record<string, { hue: string; label: string; pulse?: boolean }> = {
  running: { hue: "info", label: "Running", pulse: true },
  completed: { hue: "success", label: "Completed" },
  error: { hue: "danger", label: "Error" },
  pending: { hue: "neutral", label: "Queued" },
};

function StatusChip({ hue, label, pulse }: { hue: string; label: string; pulse?: boolean }) {
  return (
    <span
      className="inline-flex h-[21px] items-center gap-1.5 rounded-[7px] border px-[6px] text-[10.4px] font-medium leading-none"
      style={{
        backgroundColor: `var(--status-${hue}-0)`,
        color: `var(--status-${hue}-1)`,
        borderColor: `var(--status-${hue}-br)`,
      }}
    >
      <span
        className={cn("h-1.5 w-1.5 rounded-full", pulse && "motion-safe:animate-pulse")}
        style={{ backgroundColor: `var(--status-${hue}-1)` }}
        aria-hidden="true"
      />
      {label}
    </span>
  );
}

// Footer run-meta ("382 Tokens · ⏱ 0.0 sec", Figma llm-node footer): read
// tokens/duration out of the node's run output ONLY if the backend actually
// sent them — never fabricated. Only explicit telemetry envelopes are
// consulted (top level, `usage`, `metrics`); no descent into arbitrary
// payload fields, which could surface user data as telemetry.
function getRunMeta(output: unknown): { tokens?: number; seconds?: number } | null {
  if (!output || typeof output !== "object" || Array.isArray(output)) return null;

  const TOKEN_KEYS = ["total_tokens", "token_count"];
  const SECOND_KEYS = ["duration", "execution_time", "elapsed"];
  const MS_KEYS = ["duration_ms", "execution_time_ms", "elapsed_ms"];

  const asMetric = (value: unknown): number | undefined =>
    typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : undefined;

  const record = output as Record<string, unknown>;
  const envelopes = [record, record.usage, record.metrics].filter(
    (o): o is Record<string, unknown> =>
      typeof o === "object" && o !== null && !Array.isArray(o)
  );

  let tokens: number | undefined;
  let seconds: number | undefined;
  for (const envelope of envelopes) {
    if (tokens === undefined) {
      for (const key of TOKEN_KEYS) {
        tokens = asMetric(envelope[key]);
        if (tokens !== undefined) break;
      }
    }
    if (seconds === undefined) {
      for (const key of SECOND_KEYS) {
        seconds = asMetric(envelope[key]);
        if (seconds !== undefined) break;
      }
    }
    if (seconds === undefined) {
      for (const key of MS_KEYS) {
        const ms = asMetric(envelope[key]);
        if (ms !== undefined) {
          seconds = ms / 1000;
          break;
        }
      }
    }
  }

  if (tokens === undefined && seconds === undefined) return null;
  return { tokens, seconds };
}

const railButtonClass =
  "nodrag nopan flex h-7 w-7 items-center justify-center rounded-full border border-(--rail-border) bg-(--rail-bg) text-(--rail-fg) transition-colors hover:text-foreground focus-visible:text-foreground data-active:border-(--rail-active-border) data-active:bg-(--rail-active-bg) data-active:text-white data-active:hover:text-white";

type ConditionalRow = { id: string; title: string; detail: string; connected: boolean };

export const UniversalNode = memo(({
  id,
  data,
  selected,
}: {
  id: string;
  data: any;
  selected?: boolean;
}) => {
  const { getEdges } = useReactFlow();
  const internalNode = useInternalNode(id);

  // Flipping orientation moves every handle to a different edge of the card.
  // ReactFlow caches handle bounds at mount and re-reads them only when asked,
  // and it derives BOTH the edge anchor and the connection snap zone from that
  // cache — so a stale one shows up twice: edges land off their port, and a
  // vertical node still snaps on its left/right. Asking from the node, in an
  // effect, guarantees the new handles are in the DOM first; asking from the
  // canvas right after setNodes re-measures the layout that is being replaced.
  const updateNodeInternals = useUpdateNodeInternals();
  useEffect(() => {
    updateNodeInternals(id);
  }, [id, data.port_orientation, updateNodeInternals]);

  const isVerticalPorts = data.port_orientation === "vertical";

  const {
    executionState,
    isRunning,
    nodeOutputs,
    interruptData,
    isChatTargetSelectionMode,
    chatSelectedTargets,
    invalidNodeIds,
    selectedNodeId,
    openNodePanel,
    isViewOnly,
    isCompactNode,
    onDelete,
    onOutputClick,
    onDuplicate,
    onToggleEnabled,
    onReplace,
    onAddElements,
    onEdit,
    onRename,
    onConfigChange,
    availableTools,
    providers,
    onQuickAdd,
    hasCredentialForIntegration,
  } = useNodeContext();

  // Inline rename (kebab → Rename) — home of the removed inspector-header
  // rename affordance. Draft is committed on Enter/blur, discarded on Escape.
  const [renameDraft, setRenameDraft] = useState<string | null>(null);
  const commitRename = useCallback(() => {
    if (renameDraft !== null && onRename) {
      const next = renameDraft.trim();
      if (next && next !== (data.label || "")) onRename(id, next);
    }
    setRenameDraft(null);
  }, [renameDraft, onRename, id, data.label]);

  // Reactive outgoing-connection count for this node's source side, so the
  // "add next" affordance appears/disappears the moment an edge is (dis)connected.
  const sourceConnections = useNodeConnections({ handleType: "source" });

  const nodeExecutionState = executionState[id];
  const nodeOutput = nodeOutputs[id];
  const isInterrupted = interruptData?.nodeId === id;
  const nodeLabel = String(data?.label || id);
  const isTargetSelected = isChatTargetSelectionMode && chatSelectedTargets.includes(nodeLabel);
  const isInvalid = invalidNodeIds.has(id);
  const isSelected = selectedNodeId === id;
  const isEnabled = data.enabled !== false; // Default to true
  const presentation = nodeCardPresentation(data.parent_id, isCompactNode);
  const { isContainerMember, usesCompactChrome, showsDetails } = presentation;

  // Presented type: a pre-split `conditional` reads as the split type its
  // `condition_type` corresponds to, so a node picked from the palette by
  // behaviour is badged and labelled as that behaviour. Display only — the
  // node is still serialised as `conditional`.
  const displayType = effectiveRoutingType(data.nodeType, readRoutingConfig({ data }, data.nodeType));
  const meta = getNodeTypeMeta(displayType);
  const nodeLogo = resolveNodeLogo(data, availableTools, providers);
  // Identity nodes title with their selected integration/provider; before a
  // selection they read "{Type} Node" beside the type's default icon. Other
  // node types keep the user label.
  const headerTitle = IDENTITY_NODE_TYPES.has(data.nodeType)
    ? resolveNodeIdentityTitle(data, availableTools, providers) ?? `${meta.label} Node`
    : data.label || "Untitled";
  const missingIntegration = nodeMissingCredential(data, hasCredentialForIntegration);

  // The box-shadow selection/execution ring is carried by a single
  // [data-node-state] attribute (styled in app/globals.css); opacity/cursor
  // cues stay as classes.
  const nodeVisualState: NodeVisualState | undefined = isChatTargetSelectionMode
    ? isTargetSelected
      ? "selected"
      : undefined
    : isSelected && !isRunning
    ? "selected"
    : isInvalid && !isRunning && !nodeExecutionState
    ? "invalid"
    : nodeExecutionState === "running"
    ? "running"
    : nodeExecutionState === "completed"
    ? "completed"
    : nodeExecutionState === "error"
    ? "error"
    : undefined;

  const stateClass = cn(
    isChatTargetSelectionMode && !isTargetSelected && "opacity-60 hover:opacity-100 cursor-pointer",
    nodeExecutionState === "pending" && isRunning && "opacity-50",
    !isEnabled && "opacity-50 grayscale-30"
  );

  // Textual state chip (colorblind a11y): execution/disabled/needs-setup only.
  // Idle nodes carry no chip — the Figma footer is a run-meta row, shown when
  // the run output actually surfaced tokens/duration.
  const statusChip = nodeExecutionState
    ? STATUS_CHIP[nodeExecutionState]
    : !isEnabled
    ? { hue: "neutral", label: "Disabled" }
    : isInvalid
    ? { hue: "danger", label: "Needs setup" }
    : null;
  const runMeta = getRunMeta(nodeOutput);

  // Which rail button owns the currently open node-anchored panel.
  const activeRailPanel = openNodePanel?.nodeId === id ? openNodePanel.kind : null;

  const description = data.description || meta.description || "";

  // Branch path rows (if_else conditions / llm_router routes / default). Their
  // ids feed the shared node wrapper, which places ports from the geometry contract.
  // Covers the three post-split types and the pre-split `conditional` alias.
  const getConditionalRows = (): ConditionalRow[] | undefined => {
    const routingConfig = readRoutingConfig({ data }, data.nodeType);
    if (!isBranchRoutingType(data.nodeType, routingConfig)) return undefined;
    // Post-split the node's own type carries the behaviour; a legacy
    // `conditional` still declares it inside the config.
    const branchKind =
      data.nodeType === "llm_router" ||
      (data.nodeType === "conditional" && data.conditional_config?.condition_type === "llm")
        ? "llm"
        : "expression";
    const currentEdges = getEdges();
    const routes: Record<string, string> = routingConfig?.routes || {};
    const isConnected = (handleId: string) =>
      currentEdges.some((edge) => edge.source === id && edge.sourceHandle === handleId);

    const describeBranch = (branch: any, fallback: string): string => {
      if (!branch || typeof branch !== "object") return fallback;
      if (typeof branch.expression === "string" && branch.expression.trim()) return branch.expression;
      const parts = [branch.source, branch.operator, branch.value]
        .filter((p) => typeof p === "string" && p.trim())
        .map(String);
      if (parts.length > 0) return parts.join(" ");
      if (typeof branch.target === "string" && branch.target) return `Route to ${branch.target}`;
      return fallback;
    };

    if (branchKind === "expression") {
      const branches = routingConfig?.expression_branches || [];
      const routeKeys = Object.keys(routes);
      const defaultTarget = routingConfig?.default_target;
      const rows: ConditionalRow[] = [];

      if (branches.length > 0) {
        // Every branch gets a handle: the inspector allows any number, and a
        // branch without a handle silently routes nowhere.
        for (let i = 0; i < branches.length; i++) {
          const handleId = `branch-${i}`;
          rows.push({
            id: handleId,
            title: i === 0 ? "IF" : "ELIF",
            detail: describeBranch(branches[i], "Condition"),
            connected: isConnected(handleId),
          });
        }
      } else if (routeKeys.length > 0) {
        // Uncapped, same reason as the branch loop above: a route without a
        // handle can never hold its edge.
        const nonDefaultKeys = routeKeys.filter((k) => k !== "default");
        nonDefaultKeys.forEach((routeName) => {
          rows.push({
            id: `branch:${routeName}`,
            title: routeName,
            detail: routes[routeName] ? `Route to ${routes[routeName]}` : "Condition",
            connected: isConnected(`branch:${routeName}`),
          });
        });
      }

      rows.push({
        id: "default",
        title: "ELSE",
        detail: defaultTarget ? `Route to ${defaultTarget}` : "Default path",
        connected: isConnected("default") || !!defaultTarget,
      });
      return rows;
    }

    // llm_router: one row per route key, plus the default path. Every route
    // gets a handle — a capped list leaves the rest unwireable.
    const routeKeys = Object.keys(routes);
    const routerDefaultTarget = routingConfig?.default_target;
    if (routeKeys.length === 0 && !routerDefaultTarget) return undefined;
    return [
      ...routeKeys.map((outcome) => ({
        id: `route:${outcome}`,
        title: outcome,
        detail: routes[outcome] ? `Route to ${routes[outcome]}` : "Route",
        connected: isConnected(`route:${outcome}`),
      })),
      {
        id: "default",
        title: "ELSE",
        detail: routerDefaultTarget ? `Route to ${routerDefaultTarget}` : "Default path",
        connected: isConnected("default") || !!routerDefaultTarget,
      },
    ];
  };

  const conditionalRows = getConditionalRows();
  const hasPathRows = !!conditionalRows && conditionalRows.length > 0;

  // Per-type body content in the sampled grammar (inset previews / path rows).
  const getNodeContent = () => {
    const type = data.nodeType || "unknown";

    // llm / agent / tool / knowledge render their body through NodeInlineConfig.
    if (type === "llm" || type === "agent") {
      const cfg = type === "llm" ? data.llm_config : data.agent_config;
      const promptText = nodePrompt(cfg) || cfg?.system_prompt || "";
      return (
        <InsetPanel label={<InsetLabel>Prompt</InsetLabel>} compact={usesCompactChrome} className="mt-[12px]">
          <p
            className={cn(
              "whitespace-pre-wrap text-[12.4px] font-medium leading-[17.4px] tracking-[-0.014em] text-(--node-text-3)",
              usesCompactChrome ? "line-clamp-3" : "line-clamp-5",
              !promptText && "text-(--node-meta-fg)"
            )}
          >
            {promptText || "No prompt configured"}
          </p>
        </InsetPanel>
      );
    }

    if (type === "tool" || type === "knowledge" || type === "files") return null;

    if (type === "function" && data.function_config) {
      return (
        <InsetPanel label={<InsetLabel>Function</InsetLabel>} compact={usesCompactChrome} className="mt-[12px]">
          <p className="truncate font-mono text-[12px] text-foreground">
            {data.function_config.display_name || data.function_config.function_name || "Function"}
          </p>
          {data.function_config._detail?.category && (
            <p className="mt-0.5 truncate text-[12.4px] font-medium leading-[17.4px] tracking-[-0.014em] text-(--node-text-3)">
              {data.function_config._detail.category}
            </p>
          )}
        </InsetPanel>
      );
    }

    if (type === "transformer" && data.transformer_config) {
      return (
        <InsetPanel label={<InsetLabel>Transform</InsetLabel>} compact={usesCompactChrome} className="mt-[12px]">
          <p className="truncate font-mono text-[12px] text-foreground">
            {data.transformer_config.display_name || data.transformer_config.type || "Transformer"}
          </p>
          {data.transformer_config._detail?.extra_info && (
            <p className="mt-0.5 truncate text-[12.4px] font-medium leading-[17.4px] tracking-[-0.014em] text-(--node-text-3)">
              {data.transformer_config._detail.extra_info.input_type} →{" "}
              {data.transformer_config._detail.extra_info.output_type}
            </p>
          )}
        </InsetPanel>
      );
    }

    if (type === "if_else" || type === "llm_router" || type === "loop" || type === "conditional") {
      if (hasPathRows) {
        return (
          <div
            className={cn(
              "mt-[10px] border-t border-(--node-row-border)/60 pt-2.5",
              // Bleed to the card edge by negating the density's body padding.
              usesCompactChrome ? "-mx-2 px-2" : "-mx-[10.5px] px-[10.5px]"
            )}
          >
            <div className="mb-2 flex items-center justify-between">
              <span className="text-[12px] font-medium text-foreground">Paths</span>
            </div>
            <div className="space-y-1.5">
              {conditionalRows!.map((row) => (
                <div key={row.id} className="relative">
                  <div className="rounded-[7px] border border-(--node-row-border) bg-(--node-row-bg) px-2.5 py-2">
                    <p className="truncate text-[10.4px] font-medium uppercase text-(--node-meta-fg)">{row.title}</p>
                    <p className="mt-0.5 flex items-start gap-1 text-[12px] font-medium leading-snug tracking-[-0.014em] text-foreground">
                      <CornerDownRight size={11} strokeWidth={1.5} className="mt-px shrink-0 text-(--node-meta-fg)" aria-hidden="true" />
                      <span className="line-clamp-1">{row.detail}</span>
                    </p>
                  </div>
                </div>
              ))}
            </div>
          </div>
        );
      }
      if (isLoopType(data.nodeType, readRoutingConfig({ data }, data.nodeType))) {
        // Flat post-split, nested inside conditional_config before it —
        // loopConfigOf owns that difference.
        const loopCfg = loopConfigOf({ data });
        return (
          <InsetPanel label={<InsetLabel>Loop</InsetLabel>} compact={usesCompactChrome} className="mt-[12px]">
            <p className="truncate font-mono text-[12px] text-foreground">
              {loopCfg?.loop_id || "loop"}
            </p>
          </InsetPanel>
        );
      }
      return null;
    }

    if (type === "interrupt" && data.interrupt_config) {
      return (
        <InsetPanel label={<InsetLabel>Message</InsetLabel>} compact={usesCompactChrome} className="mt-[12px]">
          <p className={cn("text-[12.4px] font-medium leading-[17.4px] tracking-[-0.014em] text-(--node-text-3)", usesCompactChrome ? "line-clamp-2" : "line-clamp-3")}>
            {data.interrupt_config.message || "Waiting for input"}
          </p>
        </InsetPanel>
      );
    }

    if (type === "guardrails" && data.guardrails_config) {
      const config = data.guardrails_config;
      const enabledChecks = [
        config.json_validation?.enabled && "JSON",
        config.regex_validation?.enabled && "Regex",
        config.pii_detection?.enabled && "PII",
        config.hallucination_check?.enabled && "Hallucination",
      ].filter(Boolean);

      return (
        <InsetPanel label={<InsetLabel>Checks</InsetLabel>} compact={usesCompactChrome} className="mt-[12px]">
          <p className="truncate text-[12.4px] font-medium tracking-[-0.014em] text-foreground">
            {enabledChecks.length > 0 ? enabledChecks.join(" · ") : "No checks enabled"}
          </p>
          <p className="mt-0.5 truncate text-[12.4px] font-medium leading-[17.4px] tracking-[-0.014em] text-(--node-text-3)">
            On fail: {config.on_failure || "block"}
          </p>
        </InsetPanel>
      );
    }

    return null;
  };

  // A single-source terminal node (no branch handles, no outgoing edge) offers
  // the "add next" affordance in the action rail.
  const isTerminal =
    data.handles?.source === true && !hasPathRows && sourceConnections.length === 0;
  const showQuickAdd = isTerminal && !isRunning && !isViewOnly && !!onQuickAdd;

  const nodeHandles = hasPathRows
    ? { ...(data.handles || {}), source: false }
    : data.handles;
  const sourcePortIds = Array.from(
    new Set([
      ...(hasPathRows ? conditionalRows!.map((row) => row.id) : ["out"]),
      ...getEdges()
        .filter((edge) => edge.source === id)
        .map((edge) => edge.sourceHandle || "out"),
    ]),
  );
  const namedSourcePorts = sourcePortIds.filter(
    (port) => !["out", "error", "body", "exit"].includes(port),
  );
  const sourcePorts = sourcePortIds.map((port) => ({
    id: port,
    branchIndex: Math.max(0, namedSourcePorts.indexOf(port)),
  }));
  const renderedHeight = internalNode?.measured.height ?? NODE_MIN_HEIGHT;
  // Top-level nodes keep the shared geometry width. Members start at the
  // engine fallback and report their rendered width back to server layout.
  const cardStyle = {
    width: presentation.width,
    minWidth: presentation.width,
    maxWidth: presentation.width,
  };

  const header = (
    <NodeHeader>
      <NodeAvatar
        icon={meta.icon}
        label={data.label || meta.label}
        logo={nodeLogo}
        compact={usesCompactChrome}
      />
      {renameDraft !== null ? (
        <input
          value={renameDraft}
          onChange={(e) => setRenameDraft(e.target.value)}
          onBlur={commitRename}
          onKeyDown={(e) => {
            e.stopPropagation();
            if (e.key === "Enter") commitRename();
            if (e.key === "Escape") setRenameDraft(null);
          }}
          onClick={(e) => e.stopPropagation()}
          onPointerDown={(e) => e.stopPropagation()}
          aria-label="Node name"
          autoFocus
          onFocus={(e) => e.currentTarget.select()}
          className={cn(
            "nodrag nopan min-w-0 flex-1 rounded-[4px] border border-(--node-field-border) bg-(--node-field-bg) px-1 py-0 text-[12px] font-medium leading-[18px] text-foreground outline-none",
            usesCompactChrome && "text-[11px]",
          )}
        />
      ) : (
        <NodeTitle className={cn("flex-1", usesCompactChrome && "text-[11px]")}>
          {headerTitle}
        </NodeTitle>
      )}
      {!isViewOnly && (
        // Kebab: light #434446 per mock; dark rides the pinned --node-kebab-fg (formerly --peek-muted, frozen when peek re-based to Sharp).
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              aria-label="Node actions"
              onClick={(e) => e.stopPropagation()}
              onPointerDown={(e) => e.stopPropagation()}
              className="nodrag nopan -mr-1 flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-[#434446] transition-colors hover:bg-(--node-inset) hover:text-foreground focus-visible:bg-(--node-inset) focus-visible:text-foreground data-[state=open]:bg-(--node-inset) data-[state=open]:text-foreground dark:text-(--node-kebab-fg) dark:hover:text-foreground"
            >
              <MoreVertical size={15.5} strokeWidth={2} />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent
            align="end"
            className="w-44"
            onPointerDown={(e) => e.stopPropagation()}
            onClick={(e) => e.stopPropagation()}
          >
            {onReplace && (
              <DropdownMenuItem onSelect={() => onReplace(id)}>
                <RefreshCw size={14} strokeWidth={1.5} />
                Replace
              </DropdownMenuItem>
            )}
            {onAddElements && (
              <DropdownMenuItem onSelect={() => onAddElements(id)}>
                <ListPlus size={14} strokeWidth={1.5} />
                Add elements
              </DropdownMenuItem>
            )}
            {onRename && (
              <DropdownMenuItem onSelect={() => setRenameDraft(data.label || "")}>
                <PencilLine size={14} strokeWidth={1.5} />
                Rename
              </DropdownMenuItem>
            )}
            <DropdownMenuItem onSelect={() => onDuplicate(id)}>
              <Copy size={14} strokeWidth={1.5} />
              Duplicate
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => onToggleEnabled(id)}>
              <Power size={14} strokeWidth={1.5} />
              {isEnabled ? "Disable" : "Enable"}
            </DropdownMenuItem>
            <DropdownMenuItem
              onSelect={() =>
                onConfigChange(id, {
                  port_orientation: isVerticalPorts ? "horizontal" : "vertical",
                })
              }
            >
              {isVerticalPorts ? (
                <ArrowRightLeft size={14} strokeWidth={1.5} />
              ) : (
                <ArrowDownUp size={14} strokeWidth={1.5} />
              )}
              {isVerticalPorts ? "Horizontal ports" : "Vertical ports"}
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem
              variant="destructive"
              onSelect={() => onDelete(id)}
            >
              <Trash2 size={14} strokeWidth={1.5} />
              Delete
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </NodeHeader>
  );

  // When interrupted, show a highlighted node (form is shown in floating panel)
  if (isInterrupted) {
    return (
      <div className="relative group">
        <NodeTypeBadge type={displayType} compact={usesCompactChrome} />
        <Node
          handles={nodeHandles}
          handleDirection={isVerticalPorts ? "vertical" : "horizontal"}
          sourcePorts={sourcePorts}
          nodeHeight={renderedHeight}
          nodeWidth={presentation.width}
          data-node-state="interrupt"
          data-compact={usesCompactChrome ? "true" : undefined}
          data-container-member={isContainerMember ? "true" : undefined}
          className="relative transition-[box-shadow,border-color] duration-200"
          style={cardStyle}
        >
          <NodeHeader>
            <NodeAvatar icon={meta.icon} label={data.label || meta.label} logo={nodeLogo} compact={usesCompactChrome} />
            <NodeTitle className={cn("flex-1", usesCompactChrome && "text-[11px]")}>
              {headerTitle}
            </NodeTitle>
          </NodeHeader>
          {showsDetails && (
            <NodeContent>
              <InsetPanel label={<InsetLabel>Message</InsetLabel>} compact={usesCompactChrome} className="mt-[12px]">
                <p className="flex items-center gap-1.5 text-[12.4px] font-medium leading-[17.4px] tracking-[-0.014em] text-(--node-text-3)">
                  <PauseCircle size={12} strokeWidth={1.5} className="shrink-0" aria-hidden="true" />
                  See input panel below
                </p>
              </InsetPanel>
            </NodeContent>
          )}
          {showsDetails && (
            <NodeFooter>
              <StatusChip hue="warning" label="Waiting for input" pulse />
            </NodeFooter>
          )}
        </Node>
      </div>
    );
  }

  // Normal node view
  return (
    <div className="relative group">
      <NodeTypeBadge
        type={displayType}
        selected={nodeVisualState === "selected"}
        compact={usesCompactChrome}
      />
      {/* Chat target selection check */}
      {isChatTargetSelectionMode && isTargetSelected && (
        <div className="absolute -right-1 -top-1 z-50">
          <div className="flex h-5 w-5 items-center justify-center rounded-full bg-primary">
            <CheckCircle2 size={14} strokeWidth={1.5} className="text-primary-foreground" />
          </div>
        </div>
      )}
      {/* Floating action rail at the card's right edge (Figma replace-panel ÷1.5).
          History (Clock) is omitted per ruling; Delete kept (destructive must
          stay reachable — logged adaptation). */}
      {!isRunning && !isViewOnly && (
        <div
          className={cn(
            "absolute left-full top-1/2 z-40 ml-3 flex -translate-y-1/2 flex-col items-center gap-2 transition-opacity duration-150",
            selected || isSelected || activeRailPanel
              ? "opacity-100"
              : "opacity-0 group-focus-within:opacity-100 group-hover:opacity-100"
          )}
        >
          {showQuickAdd && (
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  aria-label="Add next node"
                  data-active={activeRailPanel === "quick-add" || undefined}
                  onClick={(e) => {
                    e.stopPropagation();
                    onQuickAdd?.(id);
                  }}
                  className={railButtonClass}
                >
                  <Plus size={15} strokeWidth={2} />
                </button>
              </TooltipTrigger>
              <TooltipContent side="right" className="text-xs">Add next node</TooltipContent>
            </Tooltip>
          )}
          {onReplace && (
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  aria-label="Replace node"
                  data-active={activeRailPanel === "replace" || undefined}
                  onClick={(e) => {
                    e.stopPropagation();
                    onReplace(id);
                  }}
                  className={railButtonClass}
                >
                  <RotateCcw size={15} strokeWidth={2} />
                </button>
              </TooltipTrigger>
              <TooltipContent side="right" className="text-xs">Replace</TooltipContent>
            </Tooltip>
          )}
          {onEdit && (
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  aria-label="Edit node"
                  onClick={(e) => {
                    e.stopPropagation();
                    onEdit(id);
                  }}
                  className={railButtonClass}
                >
                  <Pencil size={15} strokeWidth={2} />
                </button>
              </TooltipTrigger>
              <TooltipContent side="right" className="text-xs">Edit</TooltipContent>
            </Tooltip>
          )}
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                aria-label="Delete node"
                onClick={(e) => {
                  e.stopPropagation();
                  onDelete(id);
                }}
                className={railButtonClass}
              >
                <Trash2 size={15} strokeWidth={2} />
              </button>
            </TooltipTrigger>
            <TooltipContent side="right" className="text-xs">Delete</TooltipContent>
          </Tooltip>
        </div>
      )}
      <Node
        handles={nodeHandles}
        handleDirection={isVerticalPorts ? "vertical" : "horizontal"}
        sourcePorts={sourcePorts}
        nodeHeight={renderedHeight}
        nodeWidth={presentation.width}
        data-node-state={nodeVisualState}
        data-compact={usesCompactChrome ? "true" : undefined}
        data-container-member={isContainerMember ? "true" : undefined}
        data-node-incomplete={missingIntegration ? "true" : undefined}
        className={cn(
          "relative transition-[box-shadow,border-color,opacity] duration-200",
          stateClass
        )}
        style={cardStyle}
      >
        {header}
        {(showsDetails || hasPathRows) && (
          <NodeContent>
            {showsDetails && description && (
              <p className={cn("pt-[10px] text-[12.4px] font-medium leading-[15px] tracking-[-0.018em] text-(--node-text-2)", usesCompactChrome ? "line-clamp-1" : "line-clamp-2")}>
                {description}
              </p>
            )}
            {getNodeContent()}
            {showsDetails && <NodeInlineConfig nodeId={id} data={data} disabled={isViewOnly} className="mt-[10px]" />}
          </NodeContent>
        )}
        {showsDetails && (statusChip || runMeta) && (
          <NodeFooter className="gap-[9px]">
            {statusChip && (
              <StatusChip hue={statusChip.hue} label={statusChip.label} pulse={statusChip.pulse} />
            )}
            {runMeta && (
              <span className="flex h-4 items-center gap-[9px] text-[10.4px] leading-none tracking-[-0.026em] text-(--node-meta-fg)">
                {runMeta.tokens !== undefined && <span>{runMeta.tokens} Tokens</span>}
                {runMeta.seconds !== undefined && (
                  <span className="flex items-center gap-1">
                    <Clock size={9.5} strokeWidth={2} aria-hidden="true" />
                    {runMeta.seconds.toFixed(1)} sec
                  </span>
                )}
              </span>
            )}
          </NodeFooter>
        )}
        {/* Node Output - shown as a note below the node */}
        {showsDetails && nodeOutput && (() => {
          // Deep recursive search for media types (with base64 validation)
          let hasAudio = false;
          let hasImage = false;

          // Helper to validate base64 (not URL)
          const isValidBase64Preview = (str: string): boolean => {
            if (str.length < 100) return false;
            if (str.startsWith('http://') || str.startsWith('https://') || str.startsWith('//')) return false;
            const base64Pattern = /^[A-Za-z0-9+/]{50,}={0,2}$|^(SUQz|\/9j\/|iVBOR|R0lGOD|AAAA|data:audio|data:image)/;
            return base64Pattern.test(str.substring(0, 100));
          };

          const searchMediaDeep = (obj: any, depth: number = 0): void => {
            if (depth > 5 || (hasAudio && hasImage)) return;

            if (typeof obj === 'object' && obj !== null) {
              for (const [key, value] of Object.entries(obj)) {
                const lowerKey = key.toLowerCase();

                if (lowerKey.includes('audio') && typeof value === 'string' && isValidBase64Preview(value)) {
                  hasAudio = true;
                }
                if (lowerKey.includes('image') && typeof value === 'string' && isValidBase64Preview(value)) {
                  hasImage = true;
                }

                // Recurse into nested objects
                if (typeof value === 'object' && value !== null) {
                  searchMediaDeep(value, depth + 1);
                }
              }
            }
          };

          if (typeof nodeOutput === 'object') {
            searchMediaDeep(nodeOutput);
          }

          return (
            <div
              role="button"
              tabIndex={0}
              aria-label={`Expand output of ${data.label || 'Node'}`}
              className="mx-[10.5px] mb-[13px] mt-1 cursor-pointer rounded-[7px] border border-(--node-inset-border) bg-(--node-inset) p-2 transition-[border-color,background-color] duration-150 hover:border-(--node-border) focus-visible:border-(--node-border)"
              onClick={(e) => {
                e.stopPropagation();
                onOutputClick(id, data.label || 'Node', nodeOutput);
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  e.stopPropagation();
                  onOutputClick(id, data.label || 'Node', nodeOutput);
                }
              }}
            >
              <div className="mb-2 flex items-center justify-between">
                <div className="flex items-center gap-1.5">
                  <span
                    className="h-1.5 w-1.5 rounded-full motion-safe:animate-pulse"
                    style={{ backgroundColor: "var(--status-success-1)" }}
                    aria-hidden="true"
                  />
                  <InsetLabel>Output</InsetLabel>
                  {hasAudio && (
                    <div className="flex h-4 w-4 items-center justify-center rounded bg-(--node-chip-bg) border border-(--node-chip-border)" title="Contains audio">
                      <svg className="h-2.5 w-2.5 text-foreground" fill="currentColor" viewBox="0 0 24 24">
                        <path d="M12 3v9.28a4.39 4.39 0 00-1.5-.28C8.01 12 6 14.01 6 16.5S8.01 21 10.5 21c2.31 0 4.2-1.75 4.45-4H15V6h4V3h-7z"/>
                      </svg>
                    </div>
                  )}
                  {hasImage && (
                    <div className="flex h-4 w-4 items-center justify-center rounded bg-(--node-chip-bg) border border-(--node-chip-border)" title="Contains image">
                      <svg className="h-2.5 w-2.5 text-foreground" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M4 16l4.586-4.586a2 2 0 012.828 0L16 16m-2-2l1.586-1.586a2 2 0 012.828 0L20 14m-6-6h.01M6 20h12a2 2 0 002-2V6a2 2 0 00-2-2H6a2 2 0 00-2 2v12a2 2 0 002 2z" />
                      </svg>
                    </div>
                  )}
                </div>
                <span className="text-[10.4px] font-medium text-(--node-meta-fg)">Click to expand</span>
              </div>
              <div className="max-h-[120px] overflow-y-auto font-mono text-[11px] leading-relaxed text-(--node-text-3)">
                {typeof nodeOutput === 'object' ? (
                  Object.entries(nodeOutput).map(([key, value]) => {
                    // Deep recursive check for media in this field (with base64 validation)
                    let isMedia = false;

                    const isValidBase64Text = (str: string): boolean => {
                      if (str.length < 100) return false;
                      if (str.startsWith('http://') || str.startsWith('https://') || str.startsWith('//')) return false;
                      const base64Pattern = /^[A-Za-z0-9+/]{50,}={0,2}$|^(SUQz|\/9j\/|iVBOR|R0lGOD|AAAA|data:audio|data:image)/;
                      return base64Pattern.test(str.substring(0, 100));
                    };

                    const hasMediaDeep = (obj: any, depth: number = 0): boolean => {
                      if (depth > 5) return false;

                      if (typeof obj === 'object' && obj !== null) {
                        for (const [k, v] of Object.entries(obj)) {
                          const lowerKey = k.toLowerCase();
                          if ((lowerKey.includes('audio') || lowerKey.includes('image')) && typeof v === 'string' && isValidBase64Text(v)) {
                            return true;
                          }
                          if (typeof v === 'object' && v !== null && hasMediaDeep(v, depth + 1)) {
                            return true;
                          }
                        }
                      }
                      return false;
                    };

                    // Check if key is media or value contains media (validate base64)
                    if ((key.toLowerCase().includes('audio') || key.toLowerCase().includes('image')) && typeof value === 'string' && isValidBase64Text(value)) {
                      isMedia = true;
                    } else if (typeof value === 'object' && value !== null) {
                      isMedia = hasMediaDeep(value);
                    }

                    return (
                      <div key={key} className="mb-1.5 last:mb-0">
                        <span className="font-medium text-foreground">{key}:</span>{' '}
                        <span className="wrap-break-word">
                          {isMedia ? (
                            <span className="italic opacity-75">[Media content - click to view]</span>
                          ) : typeof value === 'string' ? (
                            value.length > 180 ? value.substring(0, 180) + '...' : value
                          ) : value === undefined || value === null ? (
                            <span className="italic opacity-75">null</span>
                          ) : (() => {
                            const str = JSON.stringify(value) ?? '';
                            return str.length > 180 ? str.substring(0, 180) + '...' : str;
                          })()}
                        </span>
                      </div>
                    );
                  })
                ) : (
                  <span className="wrap-break-word">{String(nodeOutput).length > 250 ? String(nodeOutput).substring(0, 250) + '...' : String(nodeOutput)}</span>
                )}
              </div>
            </div>
          );
        })()}
      </Node>
    </div>
  );
});

UniversalNode.displayName = "UniversalNode";
