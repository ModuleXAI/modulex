"use client";

import { memo, useCallback } from "react";
import { Label } from "@/components/ui/label";
import { ReferenceField } from "@/components/workflow/reference-field";
import { MonacoJsonEditor } from "@/components/ui/monaco-json-editor";
import { SectionWrapper } from "../sections/section-wrapper";
import { Pause, FileJson, FileText } from "lucide-react";
import type { NodeInspectorCommonProps } from "../inspector-shell";

export interface InterruptInspectorProps extends NodeInspectorCommonProps {}

function InterruptInspectorComponent({
  node,
  onUpdate,
  disabled,
  availableOutputs,
}: InterruptInspectorProps) {
  const nodeData = node.data as Record<string, any>;
  const config = (nodeData?.interrupt_config || {}) as Record<string, any>;

  const updateConfig = useCallback(
    (updates: Record<string, any>) => {
      onUpdate({
        interrupt_config: { ...config, ...updates },
      });
    },
    [config, onUpdate]
  );

  return (
    <div className="space-y-4">
      {/* Message Section */}
      <SectionWrapper title="Message" icon={<Pause size={16} strokeWidth={1.5} />} defaultOpen>
        <ReferenceField
          label="Prompt message"
          value={config.message || ""}
          onChange={(value) => updateConfig({ message: value })}
          placeholder="Please review and approve: {{generated_content}}"
          multiline
          rows={4}
          outputs={availableOutputs}
          disabled={disabled}
          description="Message shown to the user when workflow pauses"
        />
      </SectionWrapper>

      {/* Resume Schema Section */}
      <SectionWrapper title="Resume Schema" icon={<FileJson size={16} strokeWidth={1.5} />} defaultOpen={false}>
        <div className="space-y-2">
          <Label className="text-xs text-muted-foreground">
            Expected Input Schema (JSON)
          </Label>
          <div className="rounded-md border overflow-hidden">
            <MonacoJsonEditor
              value={config.resume_schema || null}
              onChange={(value) => updateConfig({ resume_schema: value })}
              placeholder='{"type": "object", "properties": {"decision": {"type": "string"}}}'
              height={120}
              disabled={disabled}
            />
          </div>
          <p className="text-xs text-muted-foreground">
            JSON schema to validate user input before resuming
          </p>
        </div>
      </SectionWrapper>

      {/* Examples Section */}
      <SectionWrapper title="Examples" icon={<FileText size={16} strokeWidth={1.5} />} defaultOpen={false}>
        <div className="space-y-2">
          <Label className="text-xs text-muted-foreground">
            Example Responses (JSON)
          </Label>
          <div className="rounded-md border overflow-hidden">
            <MonacoJsonEditor
              value={config.examples || null}
              onChange={(value) => updateConfig({ examples: value })}
              placeholder='{"approve": {"decision": "approved", "notes": "Approved"}}'
              height={100}
              disabled={disabled}
            />
          </div>
          <p className="text-xs text-muted-foreground">
            Example responses to guide user input
          </p>
        </div>
      </SectionWrapper>
    </div>
  );
}

export const InterruptInspector = memo(InterruptInspectorComponent);
