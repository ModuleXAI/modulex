// Modified for the self-hosted version of ModuleX.
"use client";

import { memo, useCallback, useMemo, useState } from "react";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { Separator } from "@/components/ui/separator";
import { nodePrompt, promptUpdate } from "@/lib/workflow/node-prompt";
import { ReferenceField } from "@/components/workflow/reference-field";
import { NodeToolSelector, type SelectedTool } from "@/components/node-tool-selector";
import { NodeCredentialSelector } from "@/components/node-credential-selector";
import { SectionWrapper } from "../sections/section-wrapper";
import { LLMConfigSection } from "../shared/llm-config-section";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import { MessageSquare, Wrench, ChevronDown } from "lucide-react";
import { cn } from "@/lib/utils";
import { ToolLogo } from "@/components/ui/tool-logo";
import type { NodeInspectorWithToolsProps } from "../inspector-shell";

export interface AgentInspectorProps extends NodeInspectorWithToolsProps {}

function AgentInspectorComponent({
  node,
  onUpdate,
  disabled,
  availableOutputs,
  providers,
  inactiveProviders,
  credentials,
  onAddCredential,
  tools,
}: AgentInspectorProps) {
  const nodeData = node.data as Record<string, any>;
  const config = nodeData?.agent_config || {};
  const currentTools = (config.tools as any[]) || [];

  const updateConfig = useCallback(
    (updates: Record<string, any>) => {
      onUpdate({
        agent_config: { ...config, ...updates },
      });
    },
    [config, onUpdate]
  );

  const handleLLMChange = useCallback(
    (llmConfig: any) => {
      updateConfig({ llm: llmConfig });
    },
    [updateConfig]
  );

  // Selected tools for the tool selector
  const selectedTools: SelectedTool[] = useMemo(() => {
    return currentTools.map((t: any) => ({
      integration_name: t.integration_name,
      service_name: t.service_name,
    }));
  }, [currentTools]);

  const handleToolsChange = useCallback(
    (newTools: SelectedTool[]) => {
      const updatedTools = newTools.map((newTool) => {
        const existing = currentTools.find(
          (t: any) =>
            t.integration_name === newTool.integration_name &&
            t.service_name === newTool.service_name
        );
        return existing || {
          integration_name: newTool.integration_name,
          service_name: newTool.service_name,
        };
      });
      updateConfig({ tools: updatedTools });
    },
    [currentTools, updateConfig]
  );

  const updateToolCredential = useCallback(
    (integrationName: string, serviceName: string, credentialId: string | undefined) => {
      const updatedTools = currentTools.map((t: any) => {
        if (t.integration_name === integrationName && t.service_name === serviceName) {
          return { ...t, credential_id: credentialId };
        }
        return t;
      });
      updateConfig({ tools: updatedTools });
    },
    [currentTools, updateConfig]
  );

  return (
    <div className="space-y-4">
      {/* Model Configuration */}
      <LLMConfigSection
        config={config.llm}
        nodeId={node.id}
        onChange={handleLLMChange}
        providers={providers}
        inactiveProviders={inactiveProviders}
        credentials={credentials}
        onAddCredential={onAddCredential}
        disabled={disabled}
        defaultTemperature={0.4}
        advancedContent={
          <div className="space-y-2">
            <Label htmlFor="agent-max-iterations" className="text-xs text-muted-foreground">
              Max iterations
            </Label>
            <Input
              id="agent-max-iterations"
              type="number"
              inputMode="numeric"
              value={config.max_iterations || 10}
              onChange={(e) =>
                updateConfig({ max_iterations: parseInt(e.target.value) || 10 })
              }
              min={1}
              max={50}
              disabled={disabled}
              className="h-8 text-xs font-mono"
            />
            <p className="text-xs text-muted-foreground">
              Maximum tool calls (1-50)
            </p>
          </div>
        }
      />

      {/* Instructions Section */}
      <SectionWrapper title="Instructions" icon={<MessageSquare size={16} strokeWidth={1.5} />} defaultOpen>
        <div className="space-y-4">
          <ReferenceField
            label="System prompt"
            value={config.system_prompt || ""}
            onChange={(value) => updateConfig({ system_prompt: value })}
            placeholder="You are a research assistant…"
            multiline
            rows={3}
            outputs={availableOutputs}
            disabled={disabled}
          />

          <ReferenceField
            label="Prompt template"
            value={nodePrompt(config)}
            onChange={(value) => updateConfig(promptUpdate(config, value))}
            placeholder="Research: {{query}}"
            multiline
            rows={2}
            outputs={availableOutputs}
            disabled={disabled}
          />
        </div>
      </SectionWrapper>

      {/* Tools Section */}
      <SectionWrapper title="Tools" icon={<Wrench size={16} strokeWidth={1.5} />} defaultOpen>
        <div className="space-y-4">
          <NodeToolSelector
            tools={tools}
            value={selectedTools}
            onChange={handleToolsChange}
            multiple={true}
            disabled={disabled}
          />

          {currentTools.length > 0 && (
            <>
              <Separator />
              <div className="space-y-2">
                <Label className="text-xs text-muted-foreground block">
                  Tool configuration
                </Label>
                {currentTools.map((tool: any) => {
                  const toolDef = tools.find((t) => t.name === tool.integration_name);
                  const toolAction = toolDef?.actions?.find(
                    (a) => a.name === tool.service_name
                  );
                  const toolCredentials = credentials.getCredentialsForIntegration(
                    tool.integration_name
                  );
                  return (
                    <Collapsible
                      key={`${tool.integration_name}-${tool.service_name}`}
                      className="rounded-lg border border-(--field-border) bg-fill-3"
                    >
                      <CollapsibleTrigger className="flex items-center gap-2 p-2.5 w-full hover:bg-fill-2 focus-visible:bg-fill-2 transition-colors">
                        <ToolLogo
                          toolName={tool.integration_name}
                          logo={toolDef?.logo}
                          alt={toolDef?.display_name || tool.integration_name}
                          customSize={18}
                        />
                        <div className="flex-1 min-w-0 text-left">
                          <div
                            className="text-xs font-medium truncate"
                            title={toolDef?.display_name || tool.integration_name}
                          >
                            {toolDef?.display_name || tool.integration_name}
                          </div>
                          <div
                            className="text-xs text-muted-foreground truncate"
                            title={toolAction?.display_name || tool.service_name}
                          >
                            {toolAction?.display_name || tool.service_name}
                          </div>
                        </div>
                        <ChevronDown size={12} strokeWidth={1.5} className="shrink-0 transition-transform duration-200 data-[state=open]:rotate-180" />
                      </CollapsibleTrigger>
                      <CollapsibleContent className="px-2.5 pb-2.5">
                        <div className="space-y-2 pt-1">
                          <Label className="text-xs text-muted-foreground">
                            Credential
                          </Label>
                          <NodeCredentialSelector
                            integrationName={tool.integration_name}
                            credentials={toolCredentials}
                            value={tool.credential_id}
                            onChange={(credId) =>
                              updateToolCredential(
                                tool.integration_name,
                                tool.service_name,
                                credId ?? undefined
                              )
                            }
                            onAddCredential={() =>
                              onAddCredential(tool.integration_name)
                            }
                            disabled={disabled}
                          />
                        </div>
                      </CollapsibleContent>
                    </Collapsible>
                  );
                })}
              </div>
            </>
          )}
        </div>
      </SectionWrapper>

      {/* Advanced Section */}
    </div>
  );
}

export const AgentInspector = memo(AgentInspectorComponent);
