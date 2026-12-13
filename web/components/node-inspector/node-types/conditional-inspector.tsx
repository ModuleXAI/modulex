"use client";

import { memo, useCallback, useMemo } from "react";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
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
import { LLMConfigSection } from "../shared/llm-config-section";
import { GitBranch, Code, Bot, Plus, Trash2, ArrowRight, Repeat, Info, GripVertical } from "lucide-react";
import type { LoopMode, LoopConfig } from "@/lib/drafts/types";
import type { OutputReference } from "@/lib/workflow/reference-utils";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import { Switch } from "@/components/ui/switch";
import type { NodeInspectorWithRoutesProps } from "../inspector-shell";
import { useBuilderDetails } from "@/hooks/use-builder-details";
import { isUnaryOperator, normalizeOperator } from "@/lib/workflow/routing-node";
import { RouteNameField } from "../shared/route-name-field";

// Pre-split routing inspector. Still mounted for `conditional` nodes the
// backend has not migrated yet — it is the only inspector that still writes
// `condition_type`, because that is what a legacy node's shape requires.

// One-of-N picker chrome (Condition Type / Loop mode): unselected rides the
// .surface-trigger tiers via variant="outline"; selected is the standard
// selected-control read. The ! suffix is required — .surface-trigger's
// unlayered bg/border wins over plain utility-layer overrides.
const PICKER_UNSELECTED_CLASS = "border-(--field-border)!";
const PICKER_SELECTED_CLASS =
  "bg-(--bg-overlay)! border-(--border-strong)! text-foreground";

// Expression branch type
interface ExpressionBranch {
  id: string;
  source: string;
  operator: string;
  value: string;
  target: string; // Direct target node ID
}

// Condition Builder Component
interface ConditionBuilderProps {
  branches: ExpressionBranch[];
  defaultTarget: string;
  onChange: (branches: ExpressionBranch[]) => void;
  onDefaultTargetChange: (target: string) => void;
  disabled?: boolean;
  availableOutputs: OutputReference[];
  operators: Array<{ value: string; label: string }>;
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

      {/* Unlimited branches: handles and edges are both uncapped now, so an
          added condition always gets a port and an edge. */}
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

export interface ConditionalInspectorProps extends NodeInspectorWithRoutesProps {}

function ConditionalInspectorComponent({
  node,
  onUpdate,
  disabled,
  availableOutputs,
  availableNodes,
  providers,
  inactiveProviders,
  credentials,
  onAddCredential,
}: ConditionalInspectorProps) {
  const nodeData = node.data as Record<string, any>;
  const config = useMemo(
    () => (nodeData?.conditional_config || {}) as Record<string, any>,
    [nodeData?.conditional_config],
  );
  const routes = useMemo(
    () => (config.routes || {}) as Record<string, any>,
    [config.routes],
  );
  const conditionType = (config.condition_type || "expression") as string;
  const loopConfig = useMemo(
    () => (config.loop_config || {}) as Partial<LoopConfig>,
    [config.loop_config],
  );
  const expressionBranches = (config.expression_branches || []) as ExpressionBranch[];

  // Condition operators, resolved if_else → conditional → local canonical list.
  const operators = useBuilderDetails().getConditionOperators();

  const updateConfig = useCallback(
    (updates: Record<string, any>) => {
      onUpdate({
        conditional_config: { ...config, ...updates },
      });
    },
    [config, onUpdate]
  );

  // Update expression branches and generate routes from targets
  const updateExpressionBranches = useCallback(
    (branches: ExpressionBranch[]) => {
      // Generate routes from branch targets
      const newRoutes: Record<string, string> = {};
      branches.forEach((branch, index) => {
        if (branch.target) {
          const routeName = `condition_${index + 1}`;
          newRoutes[routeName] = branch.target;
        }
      });
      // Add default route
      if (config.default_target) {
        newRoutes["default"] = config.default_target;
      }
      // Always include condition_type to ensure it's persisted
      updateConfig({
        condition_type: "expression",
        expression_branches: branches,
        routes: newRoutes,
      });
    },
    [config.default_target, updateConfig]
  );

  // Update default target
  const updateDefaultTarget = useCallback(
    (target: string) => {
      const newRoutes = { ...routes, default: target };
      // Always include condition_type to ensure it's persisted
      updateConfig({
        condition_type: "expression",
        default_target: target,
        routes: newRoutes,
      });
    },
    [routes, updateConfig]
  );

  const handleLLMChange = useCallback(
    (llmConfig: any) => {
      updateConfig({ llm: llmConfig });
    },
    [updateConfig]
  );

  const updateLoopConfig = useCallback(
    (updates: Partial<LoopConfig>) => {
      const nextLoopConfig = { ...loopConfig, ...updates };
      if (!nextLoopConfig.loop_id && updates.mode) {
        nextLoopConfig.loop_id = `loop_${node.id.slice(0, 8)}`;
      }
      updateConfig({ loop_config: nextLoopConfig });
    },
    [loopConfig, node.id, updateConfig]
  );

  // Route management
  const addRoute = useCallback(() => {
    const routeNames = Object.keys(routes);
    let newName = "route_1";
    let counter = 1;
    while (routeNames.includes(newName)) {
      counter++;
      newName = `route_${counter}`;
    }
    updateConfig({
      routes: { ...routes, [newName]: "" },
    });
  }, [routes, updateConfig]);

  const removeRoute = useCallback(
    (routeName: string) => {
      const newRoutes = { ...routes };
      delete newRoutes[routeName];
      updateConfig({ routes: newRoutes });
    },
    [routes, updateConfig]
  );

  // Rebuilt in place rather than delete-then-append, so a rename keeps its row
  // where it is. Row identity is positional; reordering on every keystroke
  // remounts the input and drops focus mid-word.
  const updateRoute = useCallback(
    (oldName: string, newName: string, target: string) => {
      updateConfig({
        routes: Object.fromEntries(
          Object.entries(routes).map(([key, value]) =>
            key === oldName ? [newName, target] : [key, value]
          )
        ),
      });
    },
    [routes, updateConfig]
  );

  // Filter out current node from available targets
  const targetNodes = useMemo(() => {
    return availableNodes.filter((n) => n.id !== node.id);
  }, [availableNodes, node.id]);

  return (
    <div className="space-y-4">
      {/* Condition Type Toggle */}
      <SectionWrapper title="Condition Type" icon={<GitBranch size={16} strokeWidth={1.5} />} defaultOpen>
        <div className="space-y-4">
          <div className="flex gap-2">
            <Button
              variant="outline"
              size="sm"
              className={cn(
                "flex-1 h-8 rounded-lg text-xs",
                conditionType === "expression" ? PICKER_SELECTED_CLASS : PICKER_UNSELECTED_CLASS
              )}
              onClick={() => updateConfig({ condition_type: "expression" })}
              disabled={disabled}
            >
              <Code size={14} strokeWidth={1.5} className="mr-1.5" />
              Expression
            </Button>
            <Button
              variant="outline"
              size="sm"
              className={cn(
                "flex-1 h-8 rounded-lg text-xs",
                conditionType === "llm" ? PICKER_SELECTED_CLASS : PICKER_UNSELECTED_CLASS
              )}
              onClick={() => updateConfig({ condition_type: "llm" })}
              disabled={disabled}
            >
              <Bot size={14} strokeWidth={1.5} className="mr-1.5" />
              LLM
            </Button>
          </div>
        </div>
      </SectionWrapper>

      {/* Expression Config */}
      {conditionType === "expression" && (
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
      )}

      {/* LLM Config */}
      {conditionType === "llm" && (
        <>
          <LLMConfigSection
            config={config.llm}
            nodeId={node.id}
            onChange={handleLLMChange}
            providers={providers}
            inactiveProviders={inactiveProviders}
            credentials={credentials}
            onAddCredential={onAddCredential}
            disabled={disabled}
            defaultTemperature={0.1}
            title="LLM Decision"
          />

          <SectionWrapper title="Prompt" icon={<Bot size={16} strokeWidth={1.5} />} defaultOpen>
            <ReferenceField
              label="Decision prompt"
              value={config.prompt_template || ""}
              onChange={(value) => updateConfig({ prompt_template: value })}
              placeholder="Based on {{analysis}}, respond with only: 'approve' or 'reject'"
              multiline
              rows={3}
              outputs={availableOutputs}
              disabled={disabled}
              description="LLM should respond with one of the route names"
            />
          </SectionWrapper>
        </>
      )}

      {/* Loop Config */}
      {conditionType === "loop" && (
        <>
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
                <div className="space-y-2">
                  <Label htmlFor="loop-accumulate-from" className="text-xs text-muted-foreground">Accumulate from</Label>
                  <Select
                    value={loopConfig.accumulate_from || ""}
                    onValueChange={(value) => updateLoopConfig({ accumulate_from: value || null })}
                    disabled={disabled}
                  >
                    <SelectTrigger id="loop-accumulate-from" className="h-8 text-xs">
                      <SelectValue placeholder="Select source node" />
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
                    Node whose output to collect each iteration
                  </p>
                </div>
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
        </>
      )}

      {/* Routes Section - LLM type uses manual routes */}
      {conditionType === "llm" && (
      <SectionWrapper
        title="Routes"
        icon={<ArrowRight size={16} strokeWidth={1.5} />}
        badge={
          <Badge variant="secondary" className="text-xs px-1.5 h-4">
            {Object.keys(routes).length}
          </Badge>
        }
        defaultOpen
      >
        <div className="space-y-2">
          {Object.entries(routes).map(([routeName, target], index) => (
            <div
              // Positional: the key IS the value being edited, so keying by it
              // remounts the field on every committed keystroke.
              key={index}
              className="flex items-start gap-2 p-2 bg-fill-3 rounded-lg border"
            >
              <RouteNameField
                value={routeName}
                otherNames={Object.keys(routes).filter((k) => k !== routeName)}
                onCommit={(next) => updateRoute(routeName, next, target as string)}
                disabled={disabled}
              />

              <ArrowRight size={14} strokeWidth={1.5} className="mt-1.5 text-muted-foreground shrink-0" />

              <Select
                value={(target as string) || ""}
                onValueChange={(value) => updateRoute(routeName, routeName, value)}
                disabled={disabled}
              >
                <SelectTrigger aria-label="Route target node" className="h-7 text-xs flex-1">
                  <SelectValue placeholder="Target node" />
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

              <Button
                variant="ghost"
                size="icon"
                aria-label={`Remove route ${routeName}`}
                className="mt-0.5 h-6 w-6 shrink-0 text-muted-foreground hover:text-destructive"
                onClick={() => removeRoute(routeName)}
                disabled={disabled || Object.keys(routes).length <= 1}
              >
                <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
              </Button>
            </div>
          ))}

          <Button
            variant="outline"
            size="sm"
            className="w-full h-7 text-xs"
            onClick={addRoute}
            disabled={disabled}
          >
            <Plus size={14} strokeWidth={2} className="mr-1.5" />
            Add route
          </Button>
        </div>
      </SectionWrapper>
      )}
    </div>
  );
}

export const ConditionalInspector = memo(ConditionalInspectorComponent);
