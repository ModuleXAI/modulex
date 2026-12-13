"use client";

import { Layers, Link2, Minus, Plus } from "lucide-react";
import { cn } from "@/lib/utils";
import { NodeModelSelector } from "@/components/node-model-selector";
import { ToolLogo } from "@/components/ui/tool-logo";
import { useKnowledgeBases } from "@/hooks/use-knowledge-bases";
import { useBuilderDetails } from "@/hooks/use-builder-details";
import { useFilesIndex } from "@/hooks/use-files";
import {
  filesOperationDef,
  filesOperations,
  filesTargetField,
} from "@/lib/workflow/files-node";
import { useNodeCatalogContext } from "@/contexts/node-contexts";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

// Stop canvas interactions (drag/pan/selection) from firing when the user
// operates an on-node control. `nodrag nopan` are React Flow's own opt-outs.
const stop = (e: React.SyntheticEvent) => e.stopPropagation();

// On-node surfaces (Figma llm-node ÷3.857): identity/meta chips and
// full-width field rows in the 7px-radius chip language.
const chipClass =
  "inline-flex max-w-full items-center gap-1 rounded-[7px] border border-(--node-chip-border) bg-(--node-chip-bg) px-[6px] text-[12.4px] font-medium tracking-[-0.014em] text-foreground";
const rowClass =
  "flex w-full items-center rounded-[7px] border border-(--node-row-border) bg-(--node-row-bg)";

// Integration nodes with an integration chosen but no usable credential get
// the dashed "Connect {integration}" state (node_without_credential.png).
// Returns the integration name needing a connection, or null.
export function nodeMissingCredential(
  data: any,
  hasCredentialForIntegration?: (integrationName: string) => boolean
): string | null {
  if (!hasCredentialForIntegration) return null;
  const type = data?.nodeType;
  if (type === "tool") {
    const tool = data?.tool_config?.tool;
    const name: string | undefined = tool?.integration_name;
    if (!name || tool?.credential_id) return null;
    return hasCredentialForIntegration(name) ? null : name;
  }
  if (type === "llm" || type === "agent") {
    const cfg = type === "llm" ? data?.llm_config?.llm : data?.agent_config?.llm;
    const name: string | undefined = cfg?.integration_name;
    if (!name || cfg?.credential_id) return null;
    return hasCredentialForIntegration(name) ? null : name;
  }
  return null;
}

interface NodeInlineConfigProps {
  nodeId: string;
  data: any;
  disabled?: boolean;
  className?: string;
}

// The most-used config for a node type, editable directly on the node. Only
// llm/agent (model chip), tool (action + identity), and knowledge (Top-K)
// render anything; other types keep their static body content.
export function NodeInlineConfig({ nodeId, data, disabled, className }: NodeInlineConfigProps) {
  const {
    providers,
    availableTools,
    onConfigChange,
    hasCredentialForIntegration,
    onAddCredential,
  } = useNodeCatalogContext();
  const type = data?.nodeType;
  const missingIntegration = nodeMissingCredential(data, hasCredentialForIntegration);

  const connectRow = (integrationName: string) => {
    const def = availableTools.find((t) => t.name === integrationName);
    const displayName = def?.display_name || integrationName;
    return (
      <button
        type="button"
        disabled={disabled || !onAddCredential}
        onClick={(e) => {
          stop(e);
          onAddCredential?.(integrationName);
        }}
        className={cn(
          rowClass,
          "nodrag nopan h-9 justify-center gap-2 px-3 text-[12px] font-medium text-foreground transition-colors",
          "hover:bg-(--node-inset) focus-visible:bg-(--node-inset)",
          "disabled:pointer-events-none disabled:opacity-60"
        )}
        onPointerDown={stop}
      >
        <Link2 size={14} strokeWidth={1.5} aria-hidden="true" />
        <span className="truncate">Connect {displayName} account</span>
      </button>
    );
  };

  if (type === "llm" || type === "agent") {
    const configKey = type === "llm" ? "llm_config" : "agent_config";
    const cfg = data?.[configKey]?.llm;
    const value =
      cfg?.integration_name && cfg?.provider_id && cfg?.model_id
        ? {
            integration_name: cfg.integration_name,
            provider_id: cfg.provider_id,
            model_id: cfg.model_id,
          }
        : undefined;

    const modelPopover = (triggerContent: React.ReactNode) => (
      <div className="nodrag nopan" onPointerDown={stop} onClick={stop}>
        <Popover>
          <PopoverTrigger asChild>
            <button
              type="button"
              disabled={disabled}
              className={cn(
                chipClass,
                "h-[21px] transition-colors hover:bg-(--node-inset) focus-visible:bg-(--node-inset)",
                "disabled:pointer-events-none disabled:opacity-50"
              )}
            >
              {triggerContent}
            </button>
          </PopoverTrigger>
          <PopoverContent
            align="start"
            className="w-[280px] p-0"
            onPointerDown={stop}
            onClick={stop}
          >
            <div className="p-2">
              <NodeModelSelector
                providers={providers}
                value={value}
                disabled={disabled}
                onChange={(next) =>
                  onConfigChange(nodeId, {
                    [configKey]: { ...data?.[configKey], llm: { ...cfg, ...next } },
                  })
                }
              />
            </div>
          </PopoverContent>
        </Popover>
      </div>
    );

    // Agent bottom row: the selected tools — one tool shows its logo + name,
    // several show the distinct integrations' logos overlapping, unnamed.
    const agentToolsRow = () => {
      const agentTools: { integration_name?: string }[] = data?.agent_config?.tools ?? [];
      const integrationNames = [
        ...new Set(
          agentTools.map((t) => t.integration_name).filter((n): n is string => Boolean(n))
        ),
      ];
      if (integrationNames.length === 0) {
        return (
          <span className={cn(chipClass, "h-[21px] text-(--node-meta-fg)")}>
            No tools selected
          </span>
        );
      }
      const defs = integrationNames.map((name) => ({
        name,
        def: availableTools.find((t) => t.name === name),
      }));
      if (integrationNames.length === 1) {
        const { name, def } = defs[0];
        return (
          <span className={cn(chipClass, "h-[26px] gap-1.5")}>
            <ToolLogo
              toolName={name}
              logo={def?.logo}
              alt={def?.display_name || name}
              customSize={16}
            />
            <span className="truncate">{def?.display_name || name}</span>
          </span>
        );
      }
      return (
        <span
          className="flex items-center -space-x-2"
          title={defs.map(({ name, def }) => def?.display_name || name).join(" · ")}
        >
          {defs.map(({ name, def }) => (
            <span
              key={name}
              className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-(--node-chip-border) bg-(--node-chip-bg)"
            >
              <ToolLogo
                toolName={name}
                logo={def?.logo}
                alt={def?.display_name || name}
                customSize={18}
              />
            </span>
          ))}
        </span>
      );
    };

    // Identity (integration logo + provider name) lives in the card HEADER
    // (QA 2026-07-19) — the body carries only the selection: the model for
    // LLM, the selected tools' logos for Agent.
    return (
      <div className={cn("space-y-2", className)}>
        {missingIntegration && connectRow(missingIntegration)}
        {type === "llm" ? (
          modelPopover(
            <>
              <Layers size={13} strokeWidth={1.5} aria-hidden="true" className="shrink-0 text-(--node-icon-muted)" />
              <span className={cn("truncate", !value && "text-(--node-meta-fg)")}>
                {value?.model_id || "Select model"}
              </span>
            </>
          )
        ) : (
          agentToolsRow()
        )}
      </div>
    );
  }

  if (type === "tool") {
    const tool = data?.tool_config?.tool;
    const integrationName: string | undefined = tool?.integration_name;
    const actionName: string | undefined = tool?.service_name;
    const toolDef = integrationName
      ? availableTools.find((t) => t.name === integrationName)
      : undefined;
    const actions = toolDef?.actions ?? [];

    if (!integrationName) {
      return (
        <p className={cn("text-[12.4px] leading-[15px] font-medium tracking-[-0.018em] text-(--node-text-2)", className)}>
          No integration selected
        </p>
      );
    }

    // Identity (integration logo + name) lives in the card HEADER
    // (QA 2026-07-19) — the body carries only the action.
    return (
      <div className={cn("space-y-2", className)}>
        {missingIntegration ? (
          connectRow(missingIntegration)
        ) : actions.length > 0 ? (
          <div className="nodrag nopan" onPointerDown={stop} onClick={stop}>
            <Select
              value={actionName || undefined}
              disabled={disabled}
              onValueChange={(next) =>
                onConfigChange(nodeId, {
                  tool_config: { ...data?.tool_config, tool: { ...tool, service_name: next } },
                })
              }
            >
              <SelectTrigger className={cn(rowClass, "h-8 justify-between px-3 text-[12px]")}>
                <SelectValue placeholder="Select action" />
              </SelectTrigger>
              <SelectContent onPointerDown={stop} onClick={stop}>
                {actions.map((action) => (
                  <SelectItem key={action.name} value={action.name} className="text-[11px]">
                    {action.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        ) : (
          <div className={cn(rowClass, "h-8 px-3 text-[12px] text-(--node-text-2)")}>
            <span className="truncate">{actionName || "Service"}</span>
          </div>
        )}
      </div>
    );
  }

  if (type === "files") {
    return (
      <FilesInlineConfig
        nodeId={nodeId}
        data={data}
        disabled={disabled}
        className={className}
        onConfigChange={onConfigChange}
      />
    );
  }

  if (type === "knowledge") {
    return (
      <KnowledgeInlineConfig
        nodeId={nodeId}
        data={data}
        disabled={disabled}
        className={className}
        onConfigChange={onConfigChange}
      />
    );
  }

  return null;
}

// The operation list is served, never declared here — same contract the config
// panel honors, so the on-node picker can never offer an operation the backend
// would reject.
function FilesInlineConfig({
  nodeId,
  data,
  disabled,
  className,
  onConfigChange,
}: NodeInlineConfigProps & {
  onConfigChange: (nodeId: string, changes: Record<string, unknown>) => void;
}) {
  const { builderDetails } = useBuilderDetails();
  const operations = filesOperations(builderDetails);
  const config = data?.files_config;
  const operation: string | null = config?.operation ?? null;

  // Which field names the target is the operation's own business (Write names a
  // new file, the rest point at an existing one), so it comes from the catalog.
  const targetField = filesTargetField(filesOperationDef(builderDetails, operation));
  const targetValue: string | null = targetField ? (config?.[targetField] ?? null) : null;

  // A stored id is meaningless on a card — resolve it to the file's name off the
  // same org-scoped index the picker uses (one shared request org-wide).
  const { files } = useFilesIndex(targetField === "file_id" && !!targetValue);
  const target =
    targetField === "file_id" && targetValue
      ? (files.find((file) => file.id === targetValue)?.original_name ?? targetValue)
      : targetValue;

  return (
    <div className={cn("space-y-2", className)}>
      <div className="nodrag nopan" onPointerDown={stop} onClick={stop}>
        <Select
          value={operation || undefined}
          disabled={disabled || operations.length === 0}
          onValueChange={(next) =>
            onConfigChange(nodeId, { files_config: { ...config, operation: next } })
          }
        >
          <SelectTrigger className={cn(rowClass, "h-8 justify-between px-3 text-[12px]")}>
            <SelectValue placeholder="Select operation" />
          </SelectTrigger>
          <SelectContent onPointerDown={stop} onClick={stop}>
            {operations.map((op) => (
              <SelectItem key={op.value} value={op.value} className="text-[11px]">
                {op.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <span className={cn(chipClass, "h-[21px]")}>
        <span className={cn("truncate", !target && "text-(--node-meta-fg)")} title={target ?? undefined}>
          {target || "No file selected"}
        </span>
      </span>
    </div>
  );
}

// Knowledge branch as a component so the KB-list query mounts only on
// knowledge nodes (shared React Query cache — one request org-wide).
function KnowledgeInlineConfig({
  nodeId,
  data,
  disabled,
  className,
  onConfigChange,
}: NodeInlineConfigProps & {
  onConfigChange: (nodeId: string, changes: Record<string, unknown>) => void;
}) {
  const { knowledgeBases } = useKnowledgeBases();
  const config = data?.knowledge_config;
  // Bottom row: the selected knowledge base's name (the node stores the KB's
  // credential_id).
  const kbName =
    (config?.credential_id &&
      knowledgeBases.find((kb) => kb.credential_id === config.credential_id)?.name) ||
    null;
  const topK: number = config?.top_k ?? 5;
  const setTopK = (next: number) => {
    const clamped = Math.max(1, Math.min(50, next));
    onConfigChange(nodeId, { knowledge_config: { ...config, top_k: clamped } });
  };

  return (
    <div className={cn("space-y-2", className)}>
      {/* Identity (knowledge icon + provider type) lives in the card HEADER
          (QA 2026-07-19) — the body carries Top K, then the knowledge base
          badge below it. */}
      <div
        className="nodrag nopan flex items-center justify-between gap-2"
        onPointerDown={stop}
        onClick={stop}
      >
        <span className="text-[10.4px] font-medium uppercase text-(--node-meta-fg)">Top K</span>
        <div className={cn(chipClass, "gap-0.5 p-0.5")}>
          <button
            type="button"
            disabled={disabled}
            aria-label="Decrease Top K"
            onClick={() => setTopK(topK - 1)}
            className="flex h-5 w-5 items-center justify-center rounded-[5px] hover:bg-(--node-inset) focus-visible:bg-(--node-inset) disabled:pointer-events-none disabled:opacity-50"
          >
            <Minus size={12} strokeWidth={1.5} />
          </button>
          <span className="min-w-5 text-center font-mono text-[11px] tabular-nums">{topK}</span>
          <button
            type="button"
            disabled={disabled}
            aria-label="Increase Top K"
            onClick={() => setTopK(topK + 1)}
            className="flex h-5 w-5 items-center justify-center rounded-[5px] hover:bg-(--node-inset) focus-visible:bg-(--node-inset) disabled:pointer-events-none disabled:opacity-50"
          >
            <Plus size={12} strokeWidth={1.5} />
          </button>
        </div>
      </div>
      <span className={cn(chipClass, "h-[21px]")}>
        <span className={cn("truncate", !kbName && "text-(--node-meta-fg)")}>
          {kbName || "No knowledge base"}
        </span>
      </span>
    </div>
  );
}
