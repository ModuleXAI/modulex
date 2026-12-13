"use client";

import { memo, useCallback, useMemo } from "react";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { ReferenceField } from "@/components/workflow/reference-field";
import { SectionWrapper } from "../sections/section-wrapper";
import { ArrowRight, Info, Repeat } from "lucide-react";
import type { LoopConfig, LoopMode } from "@/lib/drafts/types";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";
import type { NodeInspectorWithRoutesProps } from "../inspector-shell";
import { loopConfigOf, loopConfigPatch, readRoutingConfig } from "@/lib/workflow/routing-node";

// One-of-N picker chrome (loop mode): unselected rides the .surface-trigger
// tiers via variant="outline"; selected is the standard selected-control read.
// The ! suffix is required — .surface-trigger's unlayered bg/border wins over
// plain utility-layer overrides.
const PICKER_UNSELECTED_CLASS = "border-(--field-border)!";
const PICKER_SELECTED_CLASS =
  "bg-(--bg-overlay)! border-(--border-strong)! text-foreground";

export interface LoopInspectorProps extends NodeInspectorWithRoutesProps {}

function LoopInspectorComponent({
  node,
  onUpdate,
  disabled,
  availableOutputs,
  availableNodes,
  nodes = [],
}: LoopInspectorProps) {
  const nodeData = node.data as Record<string, any>;
  // Mounted for `loop` nodes AND for a pre-split `conditional` in loop mode,
  // which presents as Loop but is still serialised as `conditional`. On a
  // `loop` node `loop_config` IS the LoopConfig; on a legacy one it sits a
  // level deeper. loopConfigOf / loopConfigPatch own that difference.
  const nodeType = String(nodeData?.nodeType ?? node.type ?? "loop");
  const routingConfig = useMemo(
    () => readRoutingConfig({ data: nodeData }, nodeType),
    [nodeData, nodeType]
  );
  const loopConfig = useMemo(
    () => (loopConfigOf({ data: nodeData }) || {}) as Partial<LoopConfig>,
    [nodeData]
  );

  const updateLoopConfig = useCallback(
    (updates: Partial<LoopConfig>) => {
      const newLoopConfig = { ...loopConfig, ...updates };
      // Auto-generate loop_id if not set
      if (!newLoopConfig.loop_id && updates.mode) {
        newLoopConfig.loop_id = `loop_${node.id.slice(0, 8)}`;
      }
      // Writes at the depth this node's type expects, preserving a legacy
      // node's `condition_type`.
      onUpdate(loopConfigPatch(nodeType, routingConfig, newLoopConfig));

    },
    [loopConfig, routingConfig, nodeType, onUpdate, node.id]
  );

  const bodyMemberIds = useMemo(
    () => new Set(
      nodes
        .filter((candidate) => candidate.parentId === node.id || candidate.data.parent_id === node.id)
        .map((candidate) => candidate.id),
    ),
    [node.id, nodes],
  );

  const targetNodes = useMemo(() => {
    return availableNodes.filter((n) => n.id !== node.id && !bodyMemberIds.has(n.id));
  }, [availableNodes, bodyMemberIds, node.id]);

  return (
    <div className="space-y-4">
      <SectionWrapper title="Loop Settings" icon={<Repeat size={16} strokeWidth={1.5} />} defaultOpen>
        <div className="space-y-4">
          {/* Loop ID */}
          <div className="space-y-2">
            <div className="flex items-center gap-1.5">
              <Label htmlFor="loop-id" className="text-xs text-muted-foreground">Loop ID</Label>
              <TooltipProvider>
                <Tooltip>
                  <TooltipTrigger>
                    <Info size={14} strokeWidth={1.5} className="text-muted-foreground" />
                  </TooltipTrigger>
                  <TooltipContent side="right" className="max-w-[200px]">
                    <p className="text-xs">
                      Unique identifier for this loop. Used to reference loop state fields like{" "}
                      <code className="bg-muted px-1 rounded">{`{{${loopConfig.loop_id || "loop_id"}_iteration}}`}</code>
                    </p>
                  </TooltipContent>
                </Tooltip>
              </TooltipProvider>
            </div>
            <Input
              id="loop-id"
              value={loopConfig.loop_id || ""}
              onChange={(e) => updateLoopConfig({ loop_id: e.target.value.replace(/[^a-zA-Z0-9_]/g, "_") })}
              placeholder="my_loop"
              disabled={disabled}
              className="h-8 text-xs font-mono"
            />
          </div>

          {/* Loop Mode */}
          <div className="space-y-2">
            <Label className="text-xs text-muted-foreground">Loop mode</Label>
            <div className="grid grid-cols-3 gap-1.5">
              {(["for", "foreach", "while"] as LoopMode[]).map((mode) => (
                <Button
                  key={mode}
                  variant="outline"
                  size="sm"
                  className={cn(
                    "h-7 rounded-lg text-xs",
                    loopConfig.mode === mode ? PICKER_SELECTED_CLASS : PICKER_UNSELECTED_CLASS
                  )}
                  onClick={() => updateLoopConfig({ mode })}
                  disabled={disabled}
                >
                  {mode.toUpperCase()}
                </Button>
              ))}
            </div>
            <p className="text-xs text-muted-foreground">
              {loopConfig.mode === "for" && "Fixed number of iterations"}
              {loopConfig.mode === "foreach" && "Iterate over collection items"}
              {loopConfig.mode === "while" && "Continue while condition is true"}
            </p>
          </div>

          {/* Mode-specific fields */}
          {loopConfig.mode === "for" && (
            <div className="space-y-2">
              <Label htmlFor="loop-iterations" className="text-xs text-muted-foreground">Iterations</Label>
              <Input
                id="loop-iterations"
                type="number"
                inputMode="numeric"
                min={1}
                value={loopConfig.iterations || 5}
                onChange={(e) => updateLoopConfig({ iterations: parseInt(e.target.value) || 1 })}
                disabled={disabled}
                className="h-8 text-xs"
              />
              <div className="mt-2">
                <ReferenceField
                  label="Or from state reference"
                  value={loopConfig.iterations_ref || ""}
                  onChange={(value) => updateLoopConfig({ iterations_ref: value || null })}
                  placeholder="{{node_id.count}}"
                  outputs={availableOutputs}
                  disabled={disabled}
                  singleReference
                />
              </div>
            </div>
          )}

          {loopConfig.mode === "foreach" && (
            <>
              <ReferenceField
                label="Collection"
                value={loopConfig.collection || ""}
                onChange={(value) => updateLoopConfig({ collection: value || null })}
                placeholder="{{node_id.items}}"
                outputs={availableOutputs}
                disabled={disabled}
                singleReference
                description="Reference to an array to iterate over"
              />
            </>
          )}

          {loopConfig.mode === "while" && (
            <div className="space-y-2">
              <Label htmlFor="loop-condition" className="text-xs text-muted-foreground">Condition</Label>
              <Textarea
                id="loop-condition"
                value={loopConfig.condition || ""}
                onChange={(e) => updateLoopConfig({ condition: e.target.value || null })}
                placeholder="state.get('retry_count', 0) < 3"
                rows={2}
                disabled={disabled}
                className="text-xs font-mono resize-none"
              />
              <p className="text-xs text-muted-foreground">
                Python expression that evaluates to True/False
              </p>
            </div>
          )}
        </div>
      </SectionWrapper>

      {/* Loop Targets */}
      <SectionWrapper title="Loop Flow" icon={<ArrowRight size={16} strokeWidth={1.5} />} defaultOpen>
        <div className="space-y-4">
          {/* Exit Target */}
          <div className="space-y-2">
            <Label htmlFor="loop-exit-target" className="text-xs text-muted-foreground">Exit node</Label>
            <Select
              value={loopConfig.exit_target || ""}
              onValueChange={(value) => updateLoopConfig({ exit_target: value })}
              disabled={disabled}
            >
              <SelectTrigger id="loop-exit-target" className="h-8 text-xs">
                <SelectValue placeholder="Select exit node" />
              </SelectTrigger>
              <SelectContent>
                {targetNodes.map((n) => (
                  <SelectItem key={n.id} value={n.id}>
                    <span className="truncate">{n.label}</span>
                    <Badge variant="secondary" className="ml-2 text-xs">
                      {n.type}
                    </Badge>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <p className="text-xs text-muted-foreground">
              Node to continue to after loop completes
            </p>
          </div>
        </div>
      </SectionWrapper>

      {/* Safety & Accumulation */}
      <SectionWrapper title="Safety & Output" icon={<Info size={16} strokeWidth={1.5} />} defaultOpen>
        <div className="space-y-4">
          {/* Max Iterations */}
          <div className="space-y-2">
            <Label htmlFor="loop-max-iterations" className="text-xs text-muted-foreground">Max iterations</Label>
            <Input
              id="loop-max-iterations"
              type="number"
              inputMode="numeric"
              min={1}
              max={1000}
              value={loopConfig.max_iterations || 100}
              onChange={(e) => updateLoopConfig({ max_iterations: parseInt(e.target.value) || 100 })}
              disabled={disabled}
              className="h-8 text-xs"
            />
            <p className="text-xs text-muted-foreground">
              Safety limit to prevent infinite loops
            </p>
          </div>

          {/* Accumulate Results */}
          <div className="flex items-center justify-between">
            <div className="space-y-0.5">
              <Label className="text-xs">Accumulate results</Label>
              <p className="text-xs text-muted-foreground">
                Collect outputs from each iteration
              </p>
            </div>
            <Switch
              checked={loopConfig.accumulate || false}
              onCheckedChange={(checked) => updateLoopConfig({ accumulate: checked })}
              disabled={disabled}
            />
          </div>

          {loopConfig.accumulate && (
            <ReferenceField
              label="Accumulate from"
              value={loopConfig.accumulate_from || ""}
              onChange={(value) => updateLoopConfig({ accumulate_from: value || null })}
              placeholder="{{body_node.output}}"
              outputs={availableOutputs}
              disabled={disabled}
              singleReference
              description="Choose the body result to collect, especially when the body has several endings."
            />
          )}

          {/* State Fields Preview */}
          {loopConfig.loop_id && (
            <div className="p-2 bg-fill-2 rounded-lg border space-y-2">
              <Label className="text-xs text-muted-foreground font-medium">
                Available state fields
              </Label>
              <div className="flex flex-wrap gap-1">
                <Badge variant="outline" className="text-xs font-mono">
                  {`{{${loopConfig.loop_id}_iteration}}`}
                </Badge>
                {loopConfig.mode === "foreach" && (
                  <Badge variant="outline" className="text-xs font-mono">
                    {`{{${loopConfig.loop_id}_item}}`}
                  </Badge>
                )}
                {loopConfig.accumulate && (
                  <Badge variant="outline" className="text-xs font-mono">
                    {`{{${loopConfig.loop_id}_results}}`}
                  </Badge>
                )}
              </div>
            </div>
          )}
        </div>
      </SectionWrapper>
    </div>
  );
}

export const LoopInspector = memo(LoopInspectorComponent);
