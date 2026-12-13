"use client";

import { memo, useCallback, useMemo } from "react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ParamField } from "@/components/workflow/param-field";
import { ReferenceField } from "@/components/workflow/reference-field";
import { normalizeParamDef } from "@/lib/workflow/param-schema";
import { SectionWrapper } from "../sections/section-wrapper";
import { ArrowRightLeft, Plus, Trash2, GripVertical } from "lucide-react";
import type { NodeInspectorCommonProps } from "../inspector-shell";
import { useBuilderDetails } from "@/hooks/use-builder-details";
import type { BuilderDetail } from "@/lib/drafts/types";

// Extract unique example values for a specific parameter from examples
function getExampleValuesForParam(
  examples: Record<string, any> | null | undefined,
  paramName: string
): string[] {
  if (!examples) return [];

  const values = new Set<string>();
  Object.values(examples).forEach((example) => {
    const paramValue = example?.params?.[paramName];
    if (paramValue !== undefined && paramValue !== null) {
      values.add(String(paramValue));
    }
  });

  return Array.from(values);
}

export interface TransformerInspectorProps extends NodeInspectorCommonProps {}

function TransformerInspectorComponent({
  node,
  onUpdate,
  disabled,
  availableOutputs,
}: TransformerInspectorProps) {
  const nodeData = node.data as Record<string, any>;
  const config = (nodeData?.transformer_config || {}) as Record<string, any>;
  const operations = (config.operations || []) as any[];

  // Get transformer operations from the builder-details catalog
  const transformerOperations = useBuilderDetails().getTransformers();

  // Group operations by category
  const groupedOperations = useMemo(() => {
    const grouped: Record<string, BuilderDetail[]> = {};
    transformerOperations.forEach((op) => {
      const category = op.category || 'other';
      if (!grouped[category]) {
        grouped[category] = [];
      }
      grouped[category].push(op);
    });
    return grouped;
  }, [transformerOperations]);

  const updateConfig = useCallback(
    (updates: Record<string, any>) => {
      onUpdate({
        transformer_config: { ...config, ...updates },
      });
    },
    [config, onUpdate]
  );

  // Get first available operation type for default
  const getDefaultOperationType = useCallback(() => {
    const firstCategory = Object.keys(groupedOperations)[0];
    if (firstCategory && groupedOperations[firstCategory]?.length > 0) {
      return groupedOperations[firstCategory][0].name;
    }
    return '';
  }, [groupedOperations]);

  const addOperation = useCallback(() => {
    updateConfig({
      operations: [...operations, { type: getDefaultOperationType(), params: {} }],
    });
  }, [operations, updateConfig, getDefaultOperationType]);

  const removeOperation = useCallback(
    (index: number) => {
      const newOps = operations.filter((_: any, i: number) => i !== index);
      updateConfig({ operations: newOps });
    },
    [operations, updateConfig]
  );

  const updateOperation = useCallback(
    (index: number, updates: Record<string, any>) => {
      const newOps = operations.map((op: any, i: number) =>
        i === index ? { ...op, ...updates } : op
      );
      updateConfig({ operations: newOps });
    },
    [operations, updateConfig]
  );

  // Find operation definition from store data
  const getOperationDef = useCallback((type: string): BuilderDetail | null => {
    return transformerOperations.find((op) => op.name === type) || null;
  }, [transformerOperations]);

  return (
    <div className="space-y-4">
      {/* Source Section */}
      <SectionWrapper title="Source" icon={<ArrowRightLeft size={16} strokeWidth={1.5} />} defaultOpen>
        <ReferenceField
          label="Input data"
          value={config.source || ""}
          onChange={(value) => updateConfig({ source: value })}
          placeholder="{{nodeId}}"
          outputs={availableOutputs}
          disabled={disabled}
          singleReference
          description="Reference the data to transform"
        />
      </SectionWrapper>

      {/* Operations Section */}
      <SectionWrapper
        title="Operations"
        icon={<ArrowRightLeft size={16} strokeWidth={1.5} />}
        badge={
          <Badge variant="secondary" className="text-2xs px-1.5 h-4">
            {operations.length}
          </Badge>
        }
        defaultOpen
      >
        <div className="space-y-2">
          {operations.map((op: any, index: number) => {
            const opDef = getOperationDef(op.type);

            return (
              <div
                key={index}
                className="flex gap-2 p-2 bg-fill-3 rounded-lg border group"
              >
                <div className="flex items-center text-muted-foreground cursor-move opacity-0 group-hover:opacity-100 transition-opacity">
                  <GripVertical size={14} strokeWidth={1.5} />
                </div>

                <div className="flex-1 space-y-2">
                  {/* Operation type */}
                  <Select
                    value={op.type}
                    onValueChange={(value) =>
                      updateOperation(index, { type: value, params: {} })
                    }
                    disabled={disabled}
                  >
                    <SelectTrigger aria-label="Operation type" className="h-7 text-xs">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {Object.entries(groupedOperations).map(([category, ops]) => (
                        <div key={category}>
                          <div className="px-2 py-1 text-xs font-medium text-muted-foreground uppercase">
                            {category}
                          </div>
                          {ops.map((o) => (
                            <SelectItem key={o.name} value={o.name}>
                              {o.display_name}
                            </SelectItem>
                          ))}
                        </div>
                      ))}
                    </SelectContent>
                  </Select>

                  {/* Operation params */}
                  {opDef?.parameters && opDef.parameters.length > 0 && (
                    <div className="space-y-2">
                      {opDef.parameters.map((param) => {
                        const exampleValues = getExampleValuesForParam(
                          opDef.examples,
                          param.name
                        );
                        return (
                          <ParamField
                            key={`${node.id}-${index}-${param.name}`}
                            def={normalizeParamDef(param.name, param)}
                            value={op.params?.[param.name]}
                            onChange={(value) =>
                              updateOperation(index, {
                                params: { ...op.params, [param.name]: value },
                              })
                            }
                            outputs={availableOutputs}
                            disabled={disabled}
                            suggestions={
                              exampleValues.length > 0 ? exampleValues : undefined
                            }
                          />
                        );
                      })}
                    </div>
                  )}
                </div>

                <Button
                  variant="ghost"
                  size="icon"
                  aria-label="Remove operation"
                  className="h-6 w-6 shrink-0 text-muted-foreground hover:text-destructive"
                  onClick={() => removeOperation(index)}
                  disabled={disabled}
                >
                  <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                </Button>
              </div>
            );
          })}

          <Button
            variant="outline"
            size="sm"
            className="w-full h-7 text-xs"
            onClick={addOperation}
            disabled={disabled}
          >
            <Plus size={14} strokeWidth={2} className="mr-1.5" />
            Add operation
          </Button>
        </div>
      </SectionWrapper>
    </div>
  );
}

export const TransformerInspector = memo(TransformerInspectorComponent);
