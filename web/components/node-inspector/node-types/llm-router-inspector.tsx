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
import { ReferenceField } from "@/components/workflow/reference-field";
import { SectionWrapper } from "../sections/section-wrapper";
import { LLMConfigSection } from "../shared/llm-config-section";
import { ArrowRight, Bot, Info, Plus, Trash2 } from "lucide-react";
import type { NodeInspectorWithRoutesProps } from "../inspector-shell";
import { readRoutingConfig, routingConfigPatch } from "@/lib/workflow/routing-node";
import { RouteNameField } from "../shared/route-name-field";

export interface LLMRouterInspectorProps extends NodeInspectorWithRoutesProps {}

function LLMRouterInspectorComponent({
  node,
  onUpdate,
  disabled,
  availableOutputs,
  availableNodes,
  providers,
  inactiveProviders,
  credentials,
  onAddCredential,
}: LLMRouterInspectorProps) {
  const nodeData = node.data as Record<string, any>;
  // Mounted for `llm_router` nodes AND for a pre-split `conditional` in LLM
  // mode, which presents as LLM Router but is still serialised as
  // `conditional`. Read and write the key that node actually owns.
  const nodeType = String(nodeData?.nodeType ?? node.type ?? "llm_router");
  const config = useMemo(
    () => readRoutingConfig({ data: nodeData }, nodeType) ?? {},
    [nodeData, nodeType]
  );
  const routes = useMemo(() => (config.routes || {}) as Record<string, string>, [config.routes]);

  const updateConfig = useCallback(
    (updates: Record<string, any>) => {
      // Spreading the existing config preserves a legacy node's `condition_type`.
      onUpdate(routingConfigPatch(nodeType, config, updates));
    },
    [nodeType, config, onUpdate]
  );

  const handleLLMChange = useCallback(
    (llmConfig: any) => {
      updateConfig({ llm: llmConfig });
    },
    [updateConfig]
  );

  const addRoute = useCallback(() => {
    const routeNames = Object.keys(routes);
    let counter = 1;
    let newName = "option_1";
    while (routeNames.includes(newName)) {
      counter++;
      newName = `option_${counter}`;
    }
    updateConfig({ routes: { ...routes, [newName]: "" } });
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
          placeholder="Classify this request: {{input.message}}"
          multiline
          rows={3}
          outputs={availableOutputs}
          disabled={disabled}
          description="The route names are appended automatically — the model is asked to reply with exactly one of them."
        />
      </SectionWrapper>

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
          <p className="flex items-start gap-1.5 text-xs text-muted-foreground">
            <Info size={13} strokeWidth={1.5} className="mt-px shrink-0" aria-hidden="true" />
            <span>
              Exactly one route runs — the one the model names. Route names are the
              answers it can give, so write them as decision labels
              (<code className="bg-muted px-1 rounded">sales</code>,{" "}
              <code className="bg-muted px-1 rounded">refund</code>), not{" "}
              <code className="bg-muted px-1 rounded">route_1</code>.
            </span>
          </p>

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
                onCommit={(next) => updateRoute(routeName, next, target)}
                disabled={disabled}
              />

              <ArrowRight size={14} strokeWidth={1.5} className="mt-1.5 text-muted-foreground shrink-0" />

              <Select
                value={target || ""}
                onValueChange={(value) => updateRoute(routeName, routeName, value)}
                disabled={disabled}
              >
                <SelectTrigger aria-label="Route target node" className="h-7 text-xs flex-1 mt-0">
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
                // The backend rejects an llm_router with an empty routes map.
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

          {/* Default path — reachable from the canvas now that the node renders
              a `default` handle. */}
          <div className="p-2.5 bg-fill-3 rounded-lg border border-dashed space-y-2">
            <Badge variant="secondary" className="text-xs font-mono h-5">
              ELSE
            </Badge>
            <div className="flex items-center gap-1.5">
              <span className="text-xs text-muted-foreground shrink-0">No match</span>
              <ArrowRight size={14} strokeWidth={1.5} className="text-muted-foreground shrink-0" />
              <Select
                value={config.default_target || ""}
                onValueChange={(value) => updateConfig({ default_target: value })}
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
        </div>
      </SectionWrapper>
    </div>
  );
}

export const LLMRouterInspector = memo(LLMRouterInspectorComponent);
