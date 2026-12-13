"use client";

import { memo, useCallback, useMemo } from "react";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ParamField } from "@/components/workflow/param-field";
import { normalizeParamDef } from "@/lib/workflow/param-schema";
import { SectionWrapper } from "../sections/section-wrapper";
import { Code, Settings } from "lucide-react";
import { useBuilderDetails } from "@/hooks/use-builder-details";
import type { NodeInspectorCommonProps } from "../inspector-shell";

// Available built-in functions
const BUILTIN_FUNCTIONS = [
  {
    name: "validate_schema",
    display_name: "Validate Schema",
    category: "validation",
    parameters: {
      schema: { type: "object", required: true, description: "JSON Schema to validate against" },
      data: { type: "any", required: false, description: "Data to validate (from input_mapping)" },
      strict: { type: "boolean", required: false, default: false },
    },
  },
  {
    name: "http_request",
    display_name: "HTTP Request",
    category: "network",
    parameters: {
      url: { type: "string", required: true },
      method: { type: "string", required: false, default: "GET", enum: ["GET", "POST", "PUT", "DELETE", "PATCH"] },
      headers: { type: "object", required: false },
      body: { type: "any", required: false },
      timeout: { type: "integer", required: false, default: 30 },
    },
  },
  {
    name: "send_webhook",
    display_name: "Send Webhook",
    category: "network",
    parameters: {
      url: { type: "string", required: true },
      event_type: { type: "string", required: true },
      payload: { type: "object", required: false },
      retry_count: { type: "integer", required: false, default: 3 },
    },
  },
];

export interface FunctionInspectorProps extends NodeInspectorCommonProps {}

function FunctionInspectorComponent({
  node,
  onUpdate,
  disabled,
  availableOutputs,
}: FunctionInspectorProps) {
  // Get function definitions from the builder-details catalog
  const builderFunctions = useBuilderDetails().getFunctions();
  const nodeData = node.data as Record<string, any>;
  const config = (nodeData?.function_config || {}) as Record<string, any>;
  const inputMapping = (config.input_mapping || {}) as Record<string, any>;
  const parameters = (config.parameters || {}) as Record<string, any>;

  const updateConfig = useCallback(
    (updates: Record<string, any>) => {
      onUpdate({
        function_config: { ...config, ...updates },
      });
    },
    [config, onUpdate]
  );

  // Get selected function definition
  const selectedFunction = useMemo(() => {
    // Check builder functions first, then built-in functions
    const builderFunc = builderFunctions?.find(
      (f: any) => f.name === config.function_name
    );
    if (builderFunc) return builderFunc;

    return BUILTIN_FUNCTIONS.find((f) => f.name === config.function_name);
  }, [builderFunctions, config.function_name]);

  // Group functions by category
  const functionsByCategory = useMemo(() => {
    const allFunctions = [
      ...BUILTIN_FUNCTIONS,
      ...(builderFunctions || []),
    ];

    const grouped: Record<string, typeof allFunctions> = {};
    allFunctions.forEach((fn) => {
      const category = fn.category || "general";
      if (!grouped[category]) grouped[category] = [];
      grouped[category].push(fn);
    });

    return grouped;
  }, [builderFunctions]);

  const updateInputMapping = useCallback(
    (key: string, value: any) => {
      updateConfig({
        input_mapping: { ...inputMapping, [key]: value },
      });
    },
    [inputMapping, updateConfig]
  );

  const updateParameter = useCallback(
    (key: string, value: any) => {
      updateConfig({
        parameters: { ...parameters, [key]: value },
      });
    },
    [parameters, updateConfig]
  );

  return (
    <div className="space-y-4">
      {/* Function Selection */}
      <SectionWrapper title="Function" icon={<Code size={16} strokeWidth={1.5} />} defaultOpen>
        <div className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="function-select" className="text-xs text-muted-foreground">
              Select function
            </Label>
            <Select
              value={config.function_name || ""}
              onValueChange={(value) => {
                const fn = [...BUILTIN_FUNCTIONS, ...(builderFunctions || [])].find(
                  (f: any) => f.name === value
                );
                updateConfig({
                  function_name: value,
                  display_name: fn?.display_name || value,
                  parameters: {},
                  input_mapping: {},
                });
              }}
              disabled={disabled}
            >
              <SelectTrigger id="function-select" className="h-9">
                <SelectValue placeholder="Select function" />
              </SelectTrigger>
              <SelectContent>
                {Object.entries(functionsByCategory).map(([category, funcs]) => (
                  <div key={category}>
                    <div className="px-2 py-1.5 text-2xs font-medium text-muted-foreground uppercase tracking-wider">
                      {category}
                    </div>
                    {funcs.map((fn) => (
                      <SelectItem key={fn.name} value={fn.name}>
                        {fn.display_name || fn.name}
                      </SelectItem>
                    ))}
                  </div>
                ))}
              </SelectContent>
            </Select>
          </div>

          {selectedFunction && (
            <div className="text-xs text-muted-foreground p-2 bg-fill-3 rounded-md">
              <code className="font-mono">{selectedFunction.name}</code>
              {selectedFunction.category && (
                <Badge variant="secondary" className="ml-2 text-xs px-1 py-0 h-3.5">
                  {selectedFunction.category}
                </Badge>
              )}
            </div>
          )}
        </div>
      </SectionWrapper>

      {/* Parameters Section */}
      {selectedFunction && Object.keys(selectedFunction.parameters || {}).length > 0 && (
        <SectionWrapper title="Parameters" icon={<Settings size={16} strokeWidth={1.5} />} defaultOpen>
          <div className="space-y-4">
            {Object.entries(selectedFunction.parameters || {}).map(
              ([paramName, paramDef]: [string, any]) => {
                // "data"-style params map upstream node outputs; others are
                // literal function arguments.
                const useInputMapping = paramName === "data" || paramDef.from_input;
                const currentValue = useInputMapping
                  ? inputMapping[paramName]
                  : parameters[paramName];

                const handleChange = useInputMapping
                  ? (value: any) => updateInputMapping(paramName, value)
                  : (value: any) => updateParameter(paramName, value);

                return (
                  <ParamField
                    key={`${node.id}-${paramName}`}
                    def={normalizeParamDef(paramName, paramDef)}
                    value={currentValue}
                    onChange={handleChange}
                    outputs={availableOutputs}
                    disabled={disabled}
                    allowReferences={useInputMapping}
                  />
                );
              }
            )}
          </div>
        </SectionWrapper>
      )}
    </div>
  );
}

export const FunctionInspector = memo(FunctionInspectorComponent);
