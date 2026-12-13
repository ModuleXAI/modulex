"use client";

import { memo, useCallback, useMemo } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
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
import { ArrowRight, Code, GripVertical, Plus, Trash2 } from "lucide-react";
import type { OutputReference } from "@/lib/workflow/reference-utils";
import type { ConditionOperatorDefinition } from "@/lib/drafts/types";
import type { NodeInspectorWithRoutesProps } from "../inspector-shell";
import { useBuilderDetails } from "@/hooks/use-builder-details";
import {
  isUnaryOperator,
  normalizeOperator,
  readRoutingConfig,
  routingConfigPatch,
} from "@/lib/workflow/routing-node";

// Expression branch type
interface ExpressionBranch {
  id: string;
  source: string;
  operator: string;
  value: string;
  target: string; // Direct target node ID
}

interface ConditionBuilderProps {
  branches: ExpressionBranch[];
  defaultTarget: string;
  onChange: (branches: ExpressionBranch[]) => void;
  onDefaultTargetChange: (target: string) => void;
  disabled?: boolean;
  availableOutputs: OutputReference[];
  operators: ConditionOperatorDefinition[];
  targetNodes: Array<{ id: string; label: string; type: string }>;
}

function ConditionBuilder({
  branches,
  defaultTarget,
  onChange,
  onDefaultTargetChange,
  disabled,
  availableOutputs,
  operators,
  targetNodes,
}: ConditionBuilderProps) {
  const addBranch = useCallback(() => {
    const newBranch: ExpressionBranch = {
      id: `branch_${Date.now()}`,
      source: "",
      operator: operators[0]?.value || "equals",
      value: "",
      target: "",
    };
    onChange([...branches, newBranch]);
  }, [branches, onChange, operators]);

  const updateBranch = useCallback(
    (id: string, updates: Partial<ExpressionBranch>) => {
      onChange(
        branches.map((b) => (b.id === id ? { ...b, ...updates } : b))
      );
    },
    [branches, onChange]
  );

  const removeBranch = useCallback(
    (id: string) => {
      onChange(branches.filter((b) => b.id !== id));
    },
    [branches, onChange]
  );

  return (
    <div className="space-y-2">
      {branches.map((branch, index) => {
        // A stored branch may still carry a pre-split operator spelling; the
        // dropdown only lists canonical values, so normalise before matching.
        const operator = normalizeOperator(branch.operator);
        const isUnary = isUnaryOperator(operator);
        const selectedNode = targetNodes.find((n) => n.id === branch.target);

        return (
          <div
            key={branch.id}
            className="p-2.5 bg-fill-3 rounded-lg border space-y-2 group"
          >
            {/* Branch header */}
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <GripVertical size={14} strokeWidth={1.5} className="text-muted-foreground opacity-0 group-hover:opacity-100 transition-opacity cursor-move" />
                <Badge variant="outline" className="text-xs font-mono h-5">
                  {index === 0 ? "IF" : "ELSE IF"}
                </Badge>
              </div>
              <Button
                variant="ghost"
                size="icon"
                aria-label="Remove condition"
                className="h-5 w-5 text-muted-foreground hover:text-destructive"
                onClick={() => removeBranch(branch.id)}
                // The backend rejects an if_else with no branches, so the last
                // one cannot be deleted.
                disabled={disabled || branches.length <= 1}
              >
                <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
              </Button>
            </div>

            {/* Condition row */}
            <div className="flex items-center gap-1.5">
              {/* Source (left operand) */}
              <div className="flex-1 min-w-0">
                <ReferenceField
                  value={branch.source}
                  onChange={(value) => updateBranch(branch.id, { source: value })}
                  placeholder="{{node.field}}"
                  outputs={availableOutputs}
                  disabled={disabled}
                  aria-label="Condition source"
                />
              </div>

              {/* Operator */}
              <Select
                value={operator}
                onValueChange={(value) => updateBranch(branch.id, { operator: value, value: isUnaryOperator(value) ? "" : branch.value })}
                disabled={disabled}
              >
                <SelectTrigger aria-label="Condition operator" className="h-8 w-[100px] text-xs shrink-0">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {operators.map((op) => (
                    <SelectItem key={op.value} value={op.value} className="text-xs">
                      {op.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>

              {/* Value (right operand) - hidden for unary operators */}
              {!isUnary && (
                <div className="w-24 shrink-0">
                  <ReferenceField
                    value={branch.value}
                    onChange={(value) => updateBranch(branch.id, { value })}
                    placeholder="value"
                    aria-label="Comparison value"
                    outputs={availableOutputs}
                    disabled={disabled}
                  />
                </div>
              )}
            </div>

            {/* Target node selection */}
            <div className="flex items-center gap-1.5">
              <span className="text-xs text-muted-foreground shrink-0">THEN</span>
              <ArrowRight size={14} strokeWidth={1.5} className="text-muted-foreground shrink-0" />
              <Select
                value={branch.target}
                onValueChange={(value) => updateBranch(branch.id, { target: value })}
                disabled={disabled}
              >
                <SelectTrigger aria-label="Then target node" className="h-7 text-xs flex-1">
                  <SelectValue placeholder="Select target node">
                    {selectedNode && (
                      <span className="flex items-center gap-1.5">
                        <span className="truncate">{selectedNode.label}</span>
                      </span>
                    )}
                  </SelectValue>
                </SelectTrigger>
                <SelectContent>
                  {targetNodes.map((n) => (
                    <SelectItem key={n.id} value={n.id} className="text-xs">
                      <span className="flex items-center gap-2">
                        <span className="truncate">{n.label}</span>
                        <Badge variant="secondary" className="text-xs h-4">
                          {n.type}
                        </Badge>
                      </span>
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>
        );
      })}

      {/* Default (ELSE) branch */}
      <div className="p-2.5 bg-fill-3 rounded-lg border border-dashed space-y-2">
        <Badge variant="secondary" className="text-xs font-mono h-5">
          ELSE
        </Badge>
        <div className="flex items-center gap-1.5">
          <span className="text-xs text-muted-foreground shrink-0">No match</span>
          <ArrowRight size={14} strokeWidth={1.5} className="text-muted-foreground shrink-0" />
          <Select
            value={defaultTarget}
            onValueChange={onDefaultTargetChange}
            disabled={disabled}
          >
            <SelectTrigger aria-label="Default target node" className="h-7 text-xs flex-1">
              <SelectValue placeholder="Select default target" />
            </SelectTrigger>
            <SelectContent>
              {targetNodes.map((n) => (
                <SelectItem key={n.id} value={n.id} className="text-xs">
                  <span className="flex items-center gap-2">
                    <span className="truncate">{n.label}</span>
                    <Badge variant="secondary" className="text-xs h-4">
                      {n.type}
                    </Badge>
                  </span>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>

      <Button
        variant="outline"
        size="sm"
        className="w-full h-7 text-xs"
        onClick={addBranch}
        disabled={disabled}
      >
        <Plus size={14} strokeWidth={2} className="mr-1.5" />
        Add condition
      </Button>
    </div>
  );
}

export interface IfElseInspectorProps extends NodeInspectorWithRoutesProps {}

function IfElseInspectorComponent({
  node,
  onUpdate,
  disabled,
  availableOutputs,
  availableNodes,
}: IfElseInspectorProps) {
  const nodeData = node.data as Record<string, any>;
  // Mounted for `if_else` nodes AND for a pre-split `conditional` in expression
  // mode, which presents as If/Else but is still serialised as `conditional`.
  // Read and write the key that node actually owns — never a hardcoded one.
  const nodeType = String(nodeData?.nodeType ?? node.type ?? "if_else");
  const config = useMemo(
    () => readRoutingConfig({ data: nodeData }, nodeType) ?? {},
    [nodeData, nodeType]
  );
  const routes = useMemo(() => (config.routes || {}) as Record<string, string>, [config.routes]);
  const expressionBranches = (config.expression_branches || []) as ExpressionBranch[];

  // if_else is where the canonical operator list lives from the split onward;
  // the accessor falls back through the deprecated entry to a local constant.
  const operators = useBuilderDetails().getConditionOperators();

  const updateConfig = useCallback(
    (updates: Record<string, any>) => {
      // Spreading the existing config preserves a legacy node's `condition_type`.
      onUpdate(routingConfigPatch(nodeType, config, updates));
    },
    [nodeType, config, onUpdate]
  );

  // Update expression branches and mirror their targets into `routes`. The
  // backend unions branch targets, route values and default_target when
  // building the allowed target set, and the realtime server's handle-wiring
  // patches address `routes/{handle}` — so the mirror stays.
  const updateExpressionBranches = useCallback(
    (branches: ExpressionBranch[]) => {
      const newRoutes: Record<string, string> = {};
      branches.forEach((branch, index) => {
        if (branch.target) {
          newRoutes[`condition_${index + 1}`] = branch.target;
        }
      });
      if (config.default_target) {
        newRoutes["default"] = config.default_target;
      }
      updateConfig({ expression_branches: branches, routes: newRoutes });
    },
    [config.default_target, updateConfig]
  );

  const updateDefaultTarget = useCallback(
    (target: string) => {
      updateConfig({ default_target: target, routes: { ...routes, default: target } });
    },
    [routes, updateConfig]
  );

  // Filter out current node from available targets
  const targetNodes = useMemo(() => {
    return availableNodes.filter((n) => n.id !== node.id);
  }, [availableNodes, node.id]);

  return (
    <div className="space-y-4">
      <SectionWrapper title="Conditions" icon={<Code size={16} strokeWidth={1.5} />} defaultOpen>
        <div className="space-y-4">
          <ConditionBuilder
            branches={expressionBranches}
            defaultTarget={config.default_target || ""}
            onChange={updateExpressionBranches}
            onDefaultTargetChange={updateDefaultTarget}
            disabled={disabled}
            availableOutputs={availableOutputs}
            operators={operators}
            targetNodes={targetNodes}
          />

          {/* Advanced: Raw expression fallback */}
          <details className="text-xs">
            <summary className="text-muted-foreground cursor-pointer hover:text-foreground">
              Advanced: Custom Python Expression
            </summary>
            <div className="mt-2 space-y-2">
              <Textarea
                value={config.expression || ""}
                aria-label="Custom Python expression"
                onChange={(e) => updateConfig({ expression: e.target.value })}
                placeholder="'high' if int(state.get('score', 0)) >= 7 else 'low'"
                rows={3}
                disabled={disabled}
                className="text-xs font-mono resize-none"
              />
              <p className="text-muted-foreground">
                Override with custom Python expression. Available: <code className="bg-muted px-1 rounded">state</code> object
              </p>
            </div>
          </details>
        </div>
      </SectionWrapper>
    </div>
  );
}

export const IfElseInspector = memo(IfElseInspectorComponent);
