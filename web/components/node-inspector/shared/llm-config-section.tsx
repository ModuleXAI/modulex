"use client";

import { memo, useMemo, type ReactNode } from "react";
import { Label } from "@/components/ui/label";
import { Slider } from "@/components/ui/slider";
import { NodeModelSelector } from "@/components/node-model-selector";
import { NodeCredentialSelector } from "@/components/node-credential-selector";
import { SectionWrapper } from "../sections/section-wrapper";
import { cn } from "@/lib/utils";
import { useWorkflowResponsive } from "@/hooks/use-workflow-responsive";
import type { Provider } from "@/lib/drafts/types";
import type { Credential } from "@/types/credentials";

export interface LLMConfig {
  integration_name?: string;
  provider_id?: string;
  model_id?: string;
  temperature?: number;
  credential_id?: string;
}

export interface LLMConfigSectionProps {
  config: LLMConfig | undefined;
  /**
   * Id of the node being inspected. Keys the model selector so its transient
   * provider filter never survives a switch between nodes whose committed
   * integration is identical (inspectors render unkeyed).
   */
  nodeId?: string;
  onChange: (config: LLMConfig) => void;
  providers: Provider[];
  inactiveProviders: Provider[];
  credentials: {
    getCredentialsForIntegration: (integrationName: string) => Credential[];
    hasCredentialForIntegration: (integrationName: string) => boolean;
  };
  onAddCredential: (integrationName: string) => void;
  disabled?: boolean;
  /** Kept for API compatibility; the flat layout renders no section title. */
  title?: string;
  defaultTemperature?: number;
  showTemperature?: boolean;
  /** Extra fields appended inside the collapsed "Advanced" card. */
  advancedContent?: ReactNode;
}

function LLMConfigSectionComponent({
  config,
  nodeId,
  onChange,
  providers,
  inactiveProviders,
  credentials,
  onAddCredential,
  disabled = false,
  title: _title = "Model",
  defaultTemperature = 0.7,
  showTemperature = true,
  advancedContent,
}: LLMConfigSectionProps) {
  const { isTablet, isMobile } = useWorkflowResponsive();
  const isCompact = isTablet || isMobile;
  void _title;

  const handleModelSelect = (value: {
    integration_name: string;
    provider_id: string;
    model_id: string;
  }) => {
    onChange({
      ...config,
      integration_name: value.integration_name,
      provider_id: value.provider_id,
      model_id: value.model_id,
    });
  };

  const updateLLM = (updates: Partial<LLMConfig>) => {
    onChange({ ...config, ...updates });
  };

  const integrationName = config?.integration_name;
  const integrationCredentials = useMemo(() => {
    return integrationName
      ? credentials.getCredentialsForIntegration(integrationName)
      : [];
  }, [integrationName, credentials]);

  const currentTemperature = config?.temperature ?? defaultTemperature;

  return (
    <div className={cn("space-y-4", isCompact && "space-y-3")}>
      {/* Provider + Model selects (Figma: two standalone rows) */}
      <NodeModelSelector
        key={nodeId}
        withProvider
        providers={providers}
        inactiveProviders={inactiveProviders}
        value={
          config?.integration_name && config?.provider_id && config?.model_id
            ? {
                integration_name: config.integration_name,
                provider_id: config.provider_id,
                model_id: config.model_id,
              }
            : undefined
        }
        onChange={handleModelSelect}
        disabled={disabled}
      />

      {/* Credential — always rendered; disabled until an integration exists */}
      <div className="space-y-2">
        <Label className="text-sm font-medium text-foreground">
          Credential
        </Label>
        <NodeCredentialSelector
          integrationName={integrationName ?? ""}
          credentials={integrationCredentials}
          value={config?.credential_id}
          onChange={(credentialId) =>
            updateLLM({ credential_id: credentialId ?? undefined })
          }
          onAddCredential={() =>
            integrationName && onAddCredential(integrationName)
          }
          disabled={disabled}
        />
      </div>

      {/* Advanced (collapsed card) hosts the temperature slider */}
      {(showTemperature || advancedContent) && (
        <SectionWrapper variant="card" title="Advanced" defaultOpen={false}>
          <div className="space-y-4">
            {showTemperature && (
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <Label className="text-sm font-medium text-foreground">
                    Temperature
                  </Label>
                  <span className="font-mono text-xs tabular-nums text-foreground">
                    {currentTemperature.toFixed(1)}
                  </span>
                </div>
                <Slider
                  value={[currentTemperature]}
                  onValueChange={([value]) => updateLLM({ temperature: value })}
                  min={0}
                  max={2}
                  step={0.1}
                  disabled={disabled}
                  className="w-full"
                />
                <p className="text-xs text-(--peek-muted)">
                  0 = focused, 2 = creative
                </p>
              </div>
            )}
            {advancedContent}
          </div>
        </SectionWrapper>
      )}
    </div>
  );
}

export const LLMConfigSection = memo(LLMConfigSectionComponent);
