// Modified for the self-hosted version of ModuleX.
"use client";

import { memo, useCallback } from "react";
import { nodePrompt, promptUpdate } from "@/lib/workflow/node-prompt";
import { ReferenceField } from "@/components/workflow/reference-field";
import { StructuredOutputBuilder } from "@/components/ui/structured-output-builder";
import { SectionWrapper } from "../sections/section-wrapper";
import { LLMConfigSection } from "../shared/llm-config-section";
import type { NodeInspectorWithProvidersProps } from "../inspector-shell";

export interface LLMInspectorProps extends NodeInspectorWithProvidersProps {}

function LLMInspectorComponent({
  node,
  onUpdate,
  disabled,
  availableOutputs,
  providers,
  inactiveProviders,
  credentials,
  onAddCredential,
}: LLMInspectorProps) {
  const nodeData = node.data as Record<string, any>;
  const config = (nodeData?.llm_config || {}) as Record<string, any>;

  const updateConfig = useCallback(
    (updates: Record<string, any>) => {
      onUpdate({
        llm_config: { ...config, ...updates },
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

  return (
    <div className="space-y-4">
      {/* Provider → Model → Credential (+ Advanced) — flat field groups */}
      <LLMConfigSection
        config={config.llm}
        nodeId={node.id}
        onChange={handleLLMChange}
        providers={providers}
        inactiveProviders={inactiveProviders}
        credentials={credentials}
        onAddCredential={onAddCredential}
        disabled={disabled}
        defaultTemperature={0.7}
      />

      {/* Prompt — composite editor with bottom toolbar (@-insert) */}
      <ReferenceField
        label="Prompt"
        value={nodePrompt(config)}
        onChange={(value) => updateConfig(promptUpdate(config, value))}
        placeholder="Process the following: {{message}}"
        multiline
        rows={6}
        outputs={availableOutputs}
        disabled={disabled}
        variant="composite"
      />

      {/* Instructions */}
      <ReferenceField
        label="Instructions"
        value={config.system_prompt || ""}
        onChange={(value) => updateConfig({ system_prompt: value })}
        placeholder="Add Instructions"
        multiline
        rows={3}
        outputs={availableOutputs}
        disabled={disabled}
        className="h-[78px] min-h-0 resize-none p-[13px] pr-8 placeholder:text-(--field-placeholder)"
      />

      {/* Structured Output */}
      <SectionWrapper
        variant="card"
        title="Structured Output"
        icon={
          <span
            aria-hidden="true"
            className="font-mono text-xs leading-none text-(--peek-muted)"
          >
            {"{}"}
          </span>
        }
        defaultOpen={false}
      >
        <div className="space-y-2">
          <StructuredOutputBuilder
            value={config.structured_output_schema || null}
            onChange={(value) =>
              updateConfig({ structured_output_schema: value })
            }
            disabled={disabled}
            height={100}
          />
          <div className="text-xs text-(--peek-muted)">
            Define the expected output structure. Use Builder or JSON for direct input.
          </div>
        </div>
      </SectionWrapper>
    </div>
  );
}

export const LLMInspector = memo(LLMInspectorComponent);
