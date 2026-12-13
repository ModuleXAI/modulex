"use client";

import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { addableNodeTypes, getNodeTypeMeta } from "@/lib/workflow/node-type-meta";
import { nodeFamilyVars } from "@/lib/node-colors";
import { useBuilderDetails } from "@/hooks/use-builder-details";
import {
  NodePanelShell,
  nodePanelCommandClass,
  nodePanelGroupClass,
} from "@/components/workflow/nodes/node-panel-shell";

interface NodeTypePickerProps {
  // Screen coordinates to anchor the floating menu near.
  x: number;
  y: number;
  onPick: (type: string) => void;
  onClose: () => void;
}

// The "Add node" panel (node_add_panel_light): panel shell + search + icon
// rows. Opened by the terminal "add next" affordance and by
// drag-from-handle-to-empty-canvas. cmdk keeps it keyboard-navigable.
export function NodeTypePicker({ x, y, onPick, onClose }: NodeTypePickerProps) {
  const { builderDetails } = useBuilderDetails();
  const types = addableNodeTypes(builderDetails);
  const isTrigger = (type: string) => {
    const definition = (builderDetails?.node_types as unknown as Record<string, { category?: string }> | undefined)?.[type];
    return definition?.category === "trigger" || type.endsWith("_trigger");
  };
  const renderType = (type: string) => {
    const meta = getNodeTypeMeta(type);
    const definition = (builderDetails?.node_types as unknown as Record<string, { label?: string; description?: string }> | undefined)?.[type];
    const label = definition?.label || meta.label;
    const description = definition?.description || meta.description;
    const fam = nodeFamilyVars[meta.family];
    const Icon = meta.icon;
    return (
      <CommandItem
        key={type}
        value={`${label} ${meta.type} ${description}`}
        onSelect={() => onPick(type)}
        className="h-[35px] gap-2 rounded-[11px] p-[5px] text-[16px] font-normal text-foreground data-[selected=true]:bg-(--panel-row-hover)"
      >
        <span
          className="flex size-6 shrink-0 items-center justify-center rounded-[4px] border border-(--tile-border) bg-(--logo-tile-bg) shadow-(--tile-shadow)"
          style={{ color: fam.disc }}
        >
          <Icon size={16} strokeWidth={1.5} />
        </span>
        {label}
      </CommandItem>
    );
  };
  return (
    <NodePanelShell x={x} y={y} title="Add node" onClose={onClose}>
      <Command loop className={nodePanelCommandClass}>
        <CommandInput placeholder="Search nodes…" autoFocus className="h-9 text-[13px]" />
        <CommandList className="max-h-[240px] px-[11px] pb-5">
          <CommandEmpty>No node type found.</CommandEmpty>
          <CommandGroup heading="Nodes" className={nodePanelGroupClass}>
            {types.filter((type) => !isTrigger(type)).map(renderType)}
          </CommandGroup>
          <CommandGroup heading="Triggers" className={nodePanelGroupClass}>
            {types.filter(isTrigger).map(renderType)}
          </CommandGroup>
        </CommandList>
      </Command>
    </NodePanelShell>
  );
}
