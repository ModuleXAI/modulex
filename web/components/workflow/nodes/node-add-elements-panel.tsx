"use client";

import {
  ArrowRightLeft,
  Bot,
  Braces,
  ChevronRight,
  Code,
  Database,
  FileText,
  GitBranch,
  Hash,
  KeyRound,
  ListChecks,
  MessageSquare,
  Repeat,
  Route,
  Search,
  Shield,
  SlidersHorizontal,
  Thermometer,
  Wrench,
  type LucideIcon,
} from "lucide-react";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import {
  NodePanelShell,
  nodePanelCommandClass,
  nodePanelGroupClass,
} from "@/components/workflow/nodes/node-panel-shell";

type ElementHue = "action" | "info" | "logic" | "output";

interface NodeElement {
  key: string;
  label: string;
  icon: LucideIcon;
  hue: ElementHue;
}

// Glyph tints for the white logo tiles (disc-strength values — the tile bg is
// --logo-tile-bg white in both themes, so the fg-strength logic gray would
// wash out in dark).
const HUE_GLYPH: Record<ElementHue, string> = {
  action: "var(--nt-action-disc)",
  info: "var(--status-info-1)",
  logic: "var(--nt-logic-disc)",
  output: "var(--nt-output-disc)",
};

// The configurable inputs each node type exposes, mirroring its inspector's
// real sections/fields (components/node-inspector/node-types/*). Selecting an
// element opens the node's Config tab — the panel adds no new data paths.
const NODE_ELEMENTS: Record<string, NodeElement[]> = {
  llm: [
    { key: "model", label: "Model", icon: Bot, hue: "action" },
    { key: "credential", label: "Credential", icon: KeyRound, hue: "info" },
    { key: "temperature", label: "Temperature", icon: Thermometer, hue: "action" },
    { key: "system_prompt", label: "System prompt", icon: MessageSquare, hue: "info" },
    { key: "prompt_template", label: "Prompt template", icon: FileText, hue: "info" },
    { key: "structured_output", label: "Structured output", icon: Braces, hue: "output" },
  ],
  agent: [
    { key: "model", label: "Model", icon: Bot, hue: "action" },
    { key: "credential", label: "Credential", icon: KeyRound, hue: "info" },
    { key: "system_prompt", label: "System prompt", icon: MessageSquare, hue: "info" },
    { key: "prompt_template", label: "Prompt template", icon: FileText, hue: "info" },
    { key: "tools", label: "Tools", icon: Wrench, hue: "action" },
    { key: "max_iterations", label: "Max iterations", icon: Hash, hue: "logic" },
  ],
  tool: [
    { key: "integration", label: "Integration", icon: Wrench, hue: "action" },
    { key: "action", label: "Action", icon: SlidersHorizontal, hue: "action" },
    { key: "credential", label: "Credential", icon: KeyRound, hue: "info" },
    { key: "parameters", label: "Parameters", icon: Braces, hue: "output" },
  ],
  knowledge: [
    { key: "provider", label: "Provider", icon: Database, hue: "action" },
    { key: "embedding_model", label: "Embedding model", icon: Bot, hue: "action" },
    { key: "query", label: "Query", icon: Search, hue: "info" },
    { key: "settings", label: "Retrieval settings", icon: SlidersHorizontal, hue: "logic" },
  ],
  files: [
    { key: "operation", label: "Operation", icon: SlidersHorizontal, hue: "action" },
    { key: "file_id", label: "File", icon: FileText, hue: "action" },
    { key: "file_name", label: "File name", icon: FileText, hue: "info" },
    { key: "content", label: "Content", icon: MessageSquare, hue: "info" },
    { key: "folder_id", label: "Folder", icon: Database, hue: "logic" },
  ],
  function: [
    { key: "function", label: "Function", icon: Code, hue: "logic" },
    { key: "parameters", label: "Parameters", icon: Braces, hue: "output" },
  ],
  transformer: [
    { key: "source", label: "Source", icon: ArrowRightLeft, hue: "logic" },
    { key: "operations", label: "Operations", icon: ListChecks, hue: "logic" },
  ],
  if_else: [
    { key: "branches", label: "Conditions", icon: ListChecks, hue: "logic" },
    { key: "default", label: "Default path", icon: Route, hue: "info" },
  ],
  llm_router: [
    { key: "model", label: "Model", icon: Bot, hue: "action" },
    { key: "routes", label: "Routes", icon: Route, hue: "info" },
    { key: "default", label: "Default path", icon: Route, hue: "info" },
  ],
  loop: [
    { key: "mode", label: "Loop mode", icon: Repeat, hue: "logic" },
    { key: "body", label: "Body", icon: ListChecks, hue: "logic" },
    { key: "exit", label: "Exit", icon: Route, hue: "info" },
  ],
  // Pre-split routing node — still editable until the backend migration runs.
  conditional: [
    { key: "condition_type", label: "Condition type", icon: GitBranch, hue: "logic" },
    { key: "branches", label: "Conditions", icon: ListChecks, hue: "logic" },
    { key: "routes", label: "Routes", icon: Route, hue: "info" },
  ],
  interrupt: [
    { key: "message", label: "Message", icon: MessageSquare, hue: "info" },
    { key: "resume_schema", label: "Resume schema", icon: Braces, hue: "output" },
  ],
  guardrails: [
    { key: "source", label: "Source", icon: ArrowRightLeft, hue: "logic" },
    { key: "validation", label: "Validation type", icon: Shield, hue: "logic" },
    { key: "failure", label: "Failure handling", icon: Route, hue: "info" },
  ],
  start: [{ key: "input_parameters", label: "Input parameters", icon: Braces, hue: "info" }],
};

interface NodeAddElementsPanelProps {
  x: number;
  y: number;
  nodeType: string;
  // Selecting an element focuses the node's Config tab.
  onSelect: (elementKey: string) => void;
  onClose: () => void;
}

// The "Add elements" panel (add_element_to_node_panel_light): searchable list
// of the node's configurable inputs, each with a soft-tinted icon tile.
export function NodeAddElementsPanel({
  x,
  y,
  nodeType,
  onSelect,
  onClose,
}: NodeAddElementsPanelProps) {
  const elements = NODE_ELEMENTS[nodeType] ?? [];

  return (
    <NodePanelShell x={x} y={y} title="Add elements" onClose={onClose}>
      <Command loop className={nodePanelCommandClass}>
        <CommandInput placeholder="Search…" autoFocus className="h-9 text-[13px]" />
        <CommandList className="max-h-[240px] px-[11px] pb-5">
          <CommandEmpty>No elements for this node.</CommandEmpty>
          <CommandGroup heading="Elements" className={nodePanelGroupClass}>
            {elements.map((element) => {
              const Icon = element.icon;
              return (
                <CommandItem
                  key={element.key}
                  value={element.label}
                  onSelect={() => onSelect(element.key)}
                  className="h-[35px] gap-2 rounded-[11px] p-[5px] text-[16px] font-normal text-foreground data-[selected=true]:bg-(--panel-row-hover)"
                >
                  <span
                    className="flex size-6 shrink-0 items-center justify-center rounded-[4px] border border-(--tile-border) bg-(--logo-tile-bg) shadow-(--tile-shadow)"
                    style={{ color: HUE_GLYPH[element.hue] }}
                  >
                    <Icon size={16} strokeWidth={1.5} />
                  </span>
                  {element.label}
                  <ChevronRight
                    size={14}
                    strokeWidth={1.5}
                    className="ml-auto shrink-0 text-(--node-meta-fg)"
                    aria-hidden="true"
                  />
                </CommandItem>
              );
            })}
          </CommandGroup>
        </CommandList>
      </Command>
    </NodePanelShell>
  );
}
