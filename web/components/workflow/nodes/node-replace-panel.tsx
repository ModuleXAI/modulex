"use client";

import { Check } from "lucide-react";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { cn } from "@/lib/utils";
import { addableNodeTypes, getNodeTypeMeta } from "@/lib/workflow/node-type-meta";
import { nodeFamilyVars } from "@/lib/node-colors";
import { useBuilderDetails } from "@/hooks/use-builder-details";
import {
  NodePanelShell,
  nodePanelCommandClass,
  nodePanelGroupClass,
} from "@/components/workflow/nodes/node-panel-shell";

interface NodeReplacePanelProps {
  x: number;
  y: number;
  // The node type being replaced (its row is dimmed and checked).
  currentType: string;
  onPick: (type: string) => void;
  onClose: () => void;
}

// The "Replace" panel (Figma 1:3107 / 1:3212): same shell as Add node, with
// the current type shown as a header chip and checked in the list — the
// current row keeps a persistent hover-tint fill and a full-strength label.
// Picking another type swaps the node in place (id/position/edges preserved).
export function NodeReplacePanel({ x, y, currentType, onPick, onClose }: NodeReplacePanelProps) {
  const { builderDetails } = useBuilderDetails();
  const types = addableNodeTypes(builderDetails);
  const currentMeta = getNodeTypeMeta(currentType);
  const CurrentIcon = currentMeta.icon;

  return (
    <NodePanelShell
      x={x}
      y={y}
      title="Replace"
      onClose={onClose}
      headerRight={
        <span className="inline-flex h-[27px] max-w-[150px] items-center gap-[5px] rounded-[7px] border border-(--panel-chip-border) bg-(--panel-bg) px-[9px] text-[12px] font-medium leading-none text-foreground shadow-(--tile-shadow)">
          <CurrentIcon size={16} strokeWidth={1.5} aria-hidden="true" className="shrink-0" />
          <span className="truncate">{currentMeta.label}</span>
        </span>
      }
    >
      <Command loop className={nodePanelCommandClass}>
        <CommandInput placeholder="Search nodes…" autoFocus className="h-9 text-[13px]" />
        <CommandList className="max-h-[240px] px-[11px] pb-5">
          <CommandEmpty>No node type found.</CommandEmpty>
          <CommandGroup heading="Nodes" className={nodePanelGroupClass}>
            {types.map((type) => {
              const meta = getNodeTypeMeta(type);
              const definition = (builderDetails?.node_types as unknown as Record<string, { label?: string; description?: string }> | undefined)?.[type];
              const label = definition?.label || meta.label;
              const description = definition?.description || meta.description;
              const fam = nodeFamilyVars[meta.family];
              const Icon = meta.icon;
              const isCurrent = type === currentType;
              return (
                <CommandItem
                  key={type}
                  value={`${label} ${meta.type} ${description}`}
                  onSelect={() => (isCurrent ? onClose() : onPick(type))}
                  className={cn(
                    "h-[35px] gap-2 rounded-[11px] p-[5px] text-[16px] font-normal text-foreground data-[selected=true]:bg-(--panel-row-hover)",
                    isCurrent && "bg-(--panel-row-hover)"
                  )}
                >
                  <span
                    className="flex size-6 shrink-0 items-center justify-center rounded-[4px] border border-(--tile-border) bg-(--logo-tile-bg) shadow-(--tile-shadow)"
                    style={{ color: fam.disc }}
                  >
                    <Icon size={16} strokeWidth={1.5} />
                  </span>
                  {label}
                  {isCurrent && (
                    <span
                      className="ml-auto flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-(--nt-output-disc)"
                      aria-label="Current type"
                    >
                      {/* inline size beats CommandItem's [&_svg]:size-4 deterministically */}
                      <Check size={11} strokeWidth={3} className="text-white" style={{ width: 11, height: 11 }} />
                    </span>
                  )}
                </CommandItem>
              );
            })}
          </CommandGroup>
        </CommandList>
      </Command>
    </NodePanelShell>
  );
}
