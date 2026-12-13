"use client";

import { memo, useCallback, useState } from "react";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { TypedValueInput } from "@/components/workflow/param-field";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { SectionWrapper } from "../sections/section-wrapper";
import { Play, Plus, X, Settings } from "lucide-react";
import { cn } from "@/lib/utils";
import type { NodeInspectorCommonProps } from "../inspector-shell";

const PARAM_TYPES = [
  { value: "string", label: "String" },
  { value: "integer", label: "Integer" },
  { value: "number", label: "Number" },
  { value: "boolean", label: "Boolean" },
  { value: "array", label: "Array" },
  { value: "object", label: "Object" },
];

export interface StartInspectorProps extends NodeInspectorCommonProps {}

function StartInspectorComponent({
  node,
  onUpdate,
  disabled,
}: StartInspectorProps) {
  const nodeData = node.data as Record<string, any>;
  const inputParameters = (nodeData?.inputParameters || {}) as Record<string, any>;

  const [newKey, setNewKey] = useState("");
  const [newType, setNewType] = useState("string");
  const [newValue, setNewValue] = useState("");

  const updateInputParameters = useCallback(
    (params: Record<string, any>) => {
      onUpdate({ inputParameters: params });
    },
    [onUpdate]
  );

  // Normalize parameter - convert old format to new format with type info
  const normalizeParam = (value: any): { value: any; type: string } => {
    if (value && typeof value === "object" && "value" in value && "type" in value) {
      return value;
    }
    if (typeof value === "number") {
      return { value, type: Number.isInteger(value) ? "integer" : "number" };
    }
    if (typeof value === "boolean") {
      return { value, type: "boolean" };
    }
    if (Array.isArray(value)) {
      return { value, type: "array" };
    }
    if (typeof value === "object" && value !== null) {
      return { value, type: "object" };
    }
    return { value, type: "string" };
  };

  const handleAddParameter = useCallback(() => {
    if (!newKey.trim()) return;

    let parsedValue: any = newValue;
    try {
      if (newType !== "string") {
        parsedValue = JSON.parse(newValue);
      }
    } catch {
      // Keep as string if parse fails
    }

    updateInputParameters({
      ...inputParameters,
      [newKey.trim()]: { value: parsedValue, type: newType },
    });

    setNewKey("");
    setNewValue("");
    setNewType("string");
  }, [newKey, newType, newValue, inputParameters, updateInputParameters]);

  const handleRemoveParameter = useCallback(
    (key: string) => {
      const newParams = { ...inputParameters };
      delete newParams[key];
      updateInputParameters(newParams);
    },
    [inputParameters, updateInputParameters]
  );

  const handleUpdateParameterValue = useCallback(
    (key: string, newVal: any) => {
      const normalized = normalizeParam(inputParameters[key]);
      updateInputParameters({
        ...inputParameters,
        [key]: { ...normalized, value: newVal },
      });
    },
    [inputParameters, updateInputParameters]
  );

  const handleUpdateParameterType = useCallback(
    (key: string, newType: string) => {
      const normalized = normalizeParam(inputParameters[key]);
      let convertedValue = normalized.value;

      try {
        switch (newType) {
          case "string":
            convertedValue = String(normalized.value);
            break;
          case "integer":
            convertedValue = parseInt(String(normalized.value), 10);
            break;
          case "number":
            convertedValue = parseFloat(String(normalized.value));
            break;
          case "boolean":
            convertedValue = normalized.value === "true" || normalized.value === true;
            break;
          case "array":
            if (!Array.isArray(normalized.value)) {
              convertedValue =
                typeof normalized.value === "string"
                  ? JSON.parse(normalized.value)
                  : [normalized.value];
            }
            break;
          case "object":
            if (
              typeof normalized.value !== "object" ||
              Array.isArray(normalized.value)
            ) {
              convertedValue =
                typeof normalized.value === "string"
                  ? JSON.parse(normalized.value)
                  : { value: normalized.value };
            }
            break;
        }
      } catch {
        // Keep original value if conversion fails
      }

      updateInputParameters({
        ...inputParameters,
        [key]: { value: convertedValue, type: newType },
      });
    },
    [inputParameters, updateInputParameters]
  );

  const paramEntries = Object.entries(inputParameters);

  return (
    <div className="space-y-4">
      {/* Workflow Info */}
      <SectionWrapper title="Workflow Entry" icon={<Play size={16} strokeWidth={1.5} />} defaultOpen>
        <div className="text-xs text-muted-foreground space-y-1 p-2 bg-fill-3 rounded-md">
          <p>This is the entry point of your workflow.</p>
          <p>Define input parameters that will be passed when the workflow runs.</p>
        </div>
      </SectionWrapper>

      {/* Input Parameters */}
      <SectionWrapper
        title="Input Parameters"
        icon={<Settings size={16} strokeWidth={1.5} />}
        badge={
          <Badge variant="secondary" className="text-xs px-1.5 h-4">
            {paramEntries.length}
          </Badge>
        }
        defaultOpen
      >
        <div className="space-y-2">
          {/* Existing parameters */}
          {paramEntries.map(([key, rawValue]) => {
            const param = normalizeParam(rawValue);

            return (
              <div
                key={key}
                className="p-2.5 bg-fill-3 rounded-lg border space-y-2"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-mono font-medium truncate">
                    {key}
                  </span>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={`Remove parameter ${key}`}
                    className="h-5 w-5 text-muted-foreground hover:text-destructive"
                    onClick={() => handleRemoveParameter(key)}
                    disabled={disabled}
                  >
                    <X size={14} strokeWidth={1.5} aria-hidden="true" />
                  </Button>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <div className="space-y-2">
                    <Label htmlFor={`start-param-type-${key}`} className="text-xs text-muted-foreground">
                      Type
                    </Label>
                    <Select
                      value={param.type}
                      onValueChange={(value) =>
                        handleUpdateParameterType(key, value)
                      }
                      disabled={disabled}
                    >
                      <SelectTrigger id={`start-param-type-${key}`} className="h-8 text-xs">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {PARAM_TYPES.map((t) => (
                          <SelectItem key={t.value} value={t.value}>
                            {t.label}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                </div>

                <div className="space-y-2">
                  <Label htmlFor={`start-param-value-${key}`} className="text-xs text-muted-foreground">
                    Default value
                  </Label>
                  <TypedValueInput
                    id={`start-param-value-${key}`}
                    type={param.type as "string" | "integer" | "number" | "boolean" | "object" | "array"}
                    value={param.value}
                    onChange={(value) => handleUpdateParameterValue(key, value)}
                    placeholder="Enter default value"
                    disabled={disabled}
                    aria-label={`Default value for ${key}`}
                  />
                </div>
              </div>
            );
          })}

          {/* Add new parameter */}
          <div className="p-2.5 border border-dashed rounded-lg space-y-2">
            <Label className="text-xs text-muted-foreground">
              Add parameter
            </Label>

            <Input
              value={newKey}
              onChange={(e) => setNewKey(e.target.value)}
              placeholder="Parameter name"
              aria-label="New parameter name"
              disabled={disabled}
              className="h-7 text-xs font-mono"
            />

            <div className="grid grid-cols-2 gap-2">
              <Select
                value={newType}
                onValueChange={setNewType}
                disabled={disabled}
              >
                <SelectTrigger aria-label="New parameter type" className="h-7 text-xs">
                  <SelectValue placeholder="Type" />
                </SelectTrigger>
                <SelectContent>
                  {PARAM_TYPES.map((t) => (
                    <SelectItem key={t.value} value={t.value}>
                      {t.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>

              <Input
                value={newValue}
                onChange={(e) => setNewValue(e.target.value)}
                placeholder="Default"
                aria-label="New parameter default value"
                disabled={disabled}
                className="h-7 text-xs font-mono"
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    handleAddParameter();
                  }
                }}
              />
            </div>

            <Button
              variant="outline"
              size="sm"
              className="w-full h-7 text-xs"
              onClick={handleAddParameter}
              disabled={disabled || !newKey.trim()}
            >
              <Plus size={14} strokeWidth={2} className="mr-1.5" />
              Add parameter
            </Button>
          </div>
        </div>
      </SectionWrapper>
    </div>
  );
}

export const StartInspector = memo(StartInspectorComponent);
