"use client";

import { memo, useCallback } from "react";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Slider } from "@/components/ui/slider";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ReferenceField } from "@/components/workflow/reference-field";
import { MonacoJsonEditor } from "@/components/ui/monaco-json-editor";
import { SectionWrapper } from "../sections/section-wrapper";
import { Shield, FileJson, Regex, Eye, Brain, AlertTriangle, ChevronRight } from "lucide-react";
import type { NodeInspectorWithProvidersProps } from "../inspector-shell";

// Validation type options
const VALIDATION_TYPES = [
  { value: "json_validation", label: "JSON Validation", icon: FileJson, description: "Validate against JSON schema" },
  { value: "regex_validation", label: "Regex validation", icon: Regex, description: "Match patterns with regex" },
  { value: "pii_detection", label: "PII Detection", icon: Eye, description: "Detect sensitive information" },
  { value: "hallucination_check", label: "Hallucination check", icon: Brain, description: "Verify factual accuracy" },
] as const;

type ValidationType = typeof VALIDATION_TYPES[number]["value"];

const PII_TYPES = [
  "email",
  "phone",
  "credit_card",
  "ssn",
  "ip_address",
  "mac_address",
  "iban",
  "url",
  "date_of_birth",
  "passport",
  "drivers_license",
  "tax_id",
];

const PII_ACTIONS = [
  { value: "block", label: "Block" },
  { value: "mask", label: "Mask" },
  { value: "flag", label: "Flag only" },
];

const FAILURE_ACTIONS = [
  { value: "block", label: "Block" },
  { value: "warn", label: "Warn" },
  { value: "transform", label: "Transform" },
  { value: "route", label: "Route" },
];

const HALLUCINATION_METHODS = [
  { value: "self_check", label: "Self check" },
  { value: "knowledge_base", label: "Knowledge base" },
  { value: "hybrid", label: "Hybrid" },
];

export interface GuardrailsInspectorProps extends NodeInspectorWithProvidersProps {}

function GuardrailsInspectorComponent({
  node,
  onUpdate,
  disabled,
  availableOutputs,
}: GuardrailsInspectorProps) {
  const nodeData = node.data as Record<string, any>;
  const config = (nodeData?.guardrails_config || {}) as Record<string, any>;
  const validationType = config.validation_type as ValidationType | undefined;

  const updateConfig = useCallback(
    (updates: Record<string, any>) => {
      onUpdate({
        guardrails_config: { ...config, ...updates },
      });
    },
    [config, onUpdate]
  );

  const handleValidationTypeChange = useCallback(
    (type: ValidationType) => {
      // When changing type, reset other validation configs and set the new one
      const newConfig: Record<string, any> = {
        validation_type: type,
        source: config.source,
        on_failure: config.on_failure || "block",
        failure_route: config.failure_route,
      };

      // Initialize the selected validation type with defaults
      switch (type) {
        case "json_validation":
          newConfig.json_validation = { schema: null, strict_mode: false };
          break;
        case "regex_validation":
          newConfig.regex_validation = { pattern: "", match_mode: "contains", negate: false };
          break;
        case "pii_detection":
          newConfig.pii_detection = { pii_types: ["email", "phone", "credit_card"], action: "mask", mask_char: "*" };
          break;
        case "hallucination_check":
          newConfig.hallucination_check = { method: "self_check", confidence_threshold: 0.7 };
          break;
      }

      onUpdate({ guardrails_config: newConfig });
    },
    [config.source, config.on_failure, config.failure_route, onUpdate]
  );

  const updateValidation = useCallback(
    (key: string, updates: Record<string, any>) => {
      updateConfig({
        [key]: { ...config[key], ...updates },
      });
    },
    [config, updateConfig]
  );

  const selectedType = VALIDATION_TYPES.find(t => t.value === validationType);
  const SelectedIcon = selectedType?.icon || Shield;

  return (
    <div className="space-y-4">
      {/* Source Section */}
      <SectionWrapper title="Source" icon={<Shield size={16} strokeWidth={1.5} />} defaultOpen>
        <ReferenceField
          label="Input data"
          value={config.source || ""}
          onChange={(value) => updateConfig({ source: value })}
          placeholder="{{nodeId}}"
          outputs={availableOutputs}
          disabled={disabled}
          singleReference
          description="Reference the data to validate"
        />
      </SectionWrapper>

      {/* Validation Type Selection */}
      <SectionWrapper title="Validation Type" icon={<SelectedIcon size={16} strokeWidth={1.5} />} defaultOpen>
        <div className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="guardrails-validation-type" className="text-xs text-muted-foreground">
              Select guardrail
            </Label>
            <Select
              value={validationType || ""}
              onValueChange={(value) => handleValidationTypeChange(value as ValidationType)}
              disabled={disabled}
            >
              <SelectTrigger id="guardrails-validation-type" className="h-9">
                <SelectValue placeholder="Choose validation type…" />
              </SelectTrigger>
              <SelectContent>
                {VALIDATION_TYPES.map((type) => {
                  const Icon = type.icon;
                  return (
                    <SelectItem key={type.value} value={type.value}>
                      <div className="flex items-center gap-2">
                        <Icon size={14} strokeWidth={1.5} className="text-muted-foreground" />
                        <span>{type.label}</span>
                      </div>
                    </SelectItem>
                  );
                })}
              </SelectContent>
            </Select>
            {selectedType && (
              <p className="text-xs text-muted-foreground">
                {selectedType.description}
              </p>
            )}
          </div>

          {/* Empty state */}
          {!validationType && (
            <div className="flex items-center gap-2 p-3 rounded-md bg-fill-3 border border-dashed">
              <ChevronRight size={14} strokeWidth={1.5} className="text-muted-foreground" />
              <p className="text-xs text-muted-foreground">
                Select a validation type to configure guardrails
              </p>
            </div>
          )}
        </div>
      </SectionWrapper>

      {/* JSON Validation Config */}
      {validationType === "json_validation" && (
        <SectionWrapper title="JSON Configuration" icon={<FileJson size={16} strokeWidth={1.5} />} defaultOpen>
          <div className="space-y-4">
            <div className="space-y-2">
              <Label className="text-xs text-muted-foreground">
                JSON Schema
              </Label>
              <div className="rounded-md border overflow-hidden">
                <MonacoJsonEditor
                  value={config.json_validation?.schema || null}
                  onChange={(value) =>
                    updateValidation("json_validation", { schema: value })
                  }
                  height={120}
                  disabled={disabled}
                />
              </div>
              <p className="text-xs text-muted-foreground">
                Define the expected JSON structure
              </p>
            </div>

            <div className="flex items-center justify-between">
              <div>
                <Label className="text-xs">Strict mode</Label>
                <p className="text-xs text-muted-foreground">
                  Reject additional properties
                </p>
              </div>
              <Switch
                checked={config.json_validation?.strict_mode || false}
                onCheckedChange={(checked) =>
                  updateValidation("json_validation", { strict_mode: checked })
                }
                disabled={disabled}
              />
            </div>
          </div>
        </SectionWrapper>
      )}

      {/* Regex Validation Config */}
      {validationType === "regex_validation" && (
        <SectionWrapper title="Regex Configuration" icon={<Regex size={16} strokeWidth={1.5} />} defaultOpen>
          <div className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="guardrails-regex-pattern" className="text-xs text-muted-foreground">
                Pattern
              </Label>
              <Input
                id="guardrails-regex-pattern"
                value={config.regex_validation?.pattern || ""}
                onChange={(e) =>
                  updateValidation("regex_validation", { pattern: e.target.value })
                }
                placeholder="^[A-Za-z0-9]+$"
                disabled={disabled}
                className="h-8 text-xs font-mono"
              />
              <p className="text-xs text-muted-foreground">
                Regular expression pattern to match
              </p>
            </div>

            <div className="space-y-2">
              <Label htmlFor="guardrails-regex-match-mode" className="text-xs text-muted-foreground">
                Match mode
              </Label>
              <Select
                value={config.regex_validation?.match_mode || "contains"}
                onValueChange={(value) =>
                  updateValidation("regex_validation", { match_mode: value })
                }
                disabled={disabled}
              >
                <SelectTrigger id="guardrails-regex-match-mode" className="h-9">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="full_match">Full match</SelectItem>
                  <SelectItem value="contains">Contains</SelectItem>
                  <SelectItem value="search">Search</SelectItem>
                </SelectContent>
              </Select>
            </div>

            <div className="flex items-center justify-between">
              <div>
                <Label className="text-xs">Negate</Label>
                <p className="text-xs text-muted-foreground">
                  Fail if pattern matches
                </p>
              </div>
              <Switch
                checked={config.regex_validation?.negate || false}
                onCheckedChange={(checked) =>
                  updateValidation("regex_validation", { negate: checked })
                }
                disabled={disabled}
              />
            </div>
          </div>
        </SectionWrapper>
      )}

      {/* PII Detection Config */}
      {validationType === "pii_detection" && (
        <SectionWrapper title="PII Configuration" icon={<Eye size={16} strokeWidth={1.5} />} defaultOpen>
          <div className="space-y-4">
            <div className="space-y-2">
              <Label className="text-xs text-muted-foreground">
                PII Types to Detect
              </Label>
              <div className="grid grid-cols-2 gap-1.5 p-2 bg-fill-3 rounded-md max-h-[160px] overflow-y-auto">
                {PII_TYPES.map((piiType) => {
                  const selected = config.pii_detection?.pii_types?.includes(piiType);
                  return (
                    <label
                      key={piiType}
                      className="flex items-center gap-1.5 text-xs cursor-pointer hover:bg-fill-2 rounded px-1 py-0.5"
                    >
                      <Checkbox
                        checked={selected}
                        onCheckedChange={(checked) => {
                          const current = config.pii_detection?.pii_types || [];
                          const updated = checked
                            ? [...current, piiType]
                            : current.filter((t: string) => t !== piiType);
                          updateValidation("pii_detection", { pii_types: updated });
                        }}
                        disabled={disabled}
                        className="h-3 w-3"
                      />
                      <span className="capitalize">{piiType.replace(/_/g, " ")}</span>
                    </label>
                  );
                })}
              </div>
            </div>

            <div className="space-y-2">
              <Label htmlFor="guardrails-pii-action" className="text-xs text-muted-foreground">
                Action
              </Label>
              <Select
                value={config.pii_detection?.action || "mask"}
                onValueChange={(value) =>
                  updateValidation("pii_detection", { action: value })
                }
                disabled={disabled}
              >
                <SelectTrigger id="guardrails-pii-action" className="h-9">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {PII_ACTIONS.map((a) => (
                    <SelectItem key={a.value} value={a.value}>
                      {a.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            {config.pii_detection?.action === "mask" && (
              <div className="space-y-2">
                <Label htmlFor="guardrails-pii-mask-char" className="text-xs text-muted-foreground">
                  Mask character
                </Label>
                <Input
                  id="guardrails-pii-mask-char"
                  value={config.pii_detection?.mask_char || "*"}
                  onChange={(e) =>
                    updateValidation("pii_detection", {
                      mask_char: e.target.value.charAt(0) || "*",
                    })
                  }
                  maxLength={1}
                  disabled={disabled}
                  className="h-8 text-xs font-mono w-16"
                />
              </div>
            )}
          </div>
        </SectionWrapper>
      )}

      {/* Hallucination Check Config */}
      {validationType === "hallucination_check" && (
        <SectionWrapper title="Hallucination Configuration" icon={<Brain size={16} strokeWidth={1.5} />} defaultOpen>
          <div className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="guardrails-hallucination-method" className="text-xs text-muted-foreground">
                Detection method
              </Label>
              <Select
                value={config.hallucination_check?.method || "self_check"}
                onValueChange={(value) =>
                  updateValidation("hallucination_check", { method: value })
                }
                disabled={disabled}
              >
                <SelectTrigger id="guardrails-hallucination-method" className="h-9">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {HALLUCINATION_METHODS.map((m) => (
                    <SelectItem key={m.value} value={m.value}>
                      {m.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <Label className="text-xs text-muted-foreground">
                  Confidence threshold
                </Label>
                <span className="text-xs font-mono tabular-nums bg-muted px-1.5 py-0.5 rounded">
                  {(config.hallucination_check?.confidence_threshold || 0.7).toFixed(2)}
                </span>
              </div>
              <Slider
                value={[config.hallucination_check?.confidence_threshold || 0.7]}
                onValueChange={([value]) =>
                  updateValidation("hallucination_check", {
                    confidence_threshold: value,
                  })
                }
                min={0}
                max={1}
                step={0.05}
                disabled={disabled}
              />
              <p className="text-xs text-muted-foreground">
                Higher values require more confidence to pass
              </p>
            </div>
          </div>
        </SectionWrapper>
      )}

      {/* Failure Handling - only show when a validation type is selected */}
      {validationType && (
        <SectionWrapper title="Failure Handling" icon={<AlertTriangle size={16} strokeWidth={1.5} />} defaultOpen={false}>
          <div className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="guardrails-on-failure" className="text-xs text-muted-foreground">
                On failure
              </Label>
              <Select
                value={config.on_failure || "block"}
                onValueChange={(value) => updateConfig({ on_failure: value })}
                disabled={disabled}
              >
                <SelectTrigger id="guardrails-on-failure" className="h-9">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {FAILURE_ACTIONS.map((a) => (
                    <SelectItem key={a.value} value={a.value}>
                      {a.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            {config.on_failure === "route" && (
              <div className="space-y-2">
                <Label htmlFor="guardrails-failure-route" className="text-xs text-muted-foreground">
                  Failure route
                </Label>
                <Input
                  id="guardrails-failure-route"
                  value={config.failure_route || ""}
                  onChange={(e) => updateConfig({ failure_route: e.target.value })}
                  placeholder="error_handler"
                  disabled={disabled}
                  className="h-8 text-xs font-mono"
                />
              </div>
            )}
          </div>
        </SectionWrapper>
      )}
    </div>
  );
}

export const GuardrailsInspector = memo(GuardrailsInspectorComponent);
