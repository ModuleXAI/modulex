"use client";

import * as ToggleGroupPrimitive from "@radix-ui/react-toggle-group";
import { useCallback, useState, useMemo } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { MonacoJsonEditor } from "@/components/ui/monaco-json-editor";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { statusTextClass } from "@/lib/status-styles";
import { cn } from "@/lib/utils";
import {
  Plus,
  Trash2,
  Code,
  Wand2,
  GripVertical,
  ChevronDown,
  ChevronRight,
  Copy,
  Check,
  Clipboard,
} from "lucide-react";

// Property types supported by JSON Schema
const PROPERTY_TYPES = [
  { value: "string", label: "String", icon: "Aa" },
  { value: "number", label: "Number", icon: "#" },
  { value: "integer", label: "Integer", icon: "1" },
  { value: "boolean", label: "Boolean", icon: "◯" },
  { value: "array", label: "Array", icon: "[]" },
  { value: "object", label: "Object", icon: "{}" },
] as const;

const MODE_OPTIONS = [
  {
    value: "visual",
    label: "Builder",
    icon: <Wand2 size={12} strokeWidth={1.5} aria-hidden="true" />,
  },
  {
    value: "json",
    label: "JSON",
    icon: <Code size={12} strokeWidth={1.5} aria-hidden="true" />,
  },
] as const;

// Quick start templates
const TEMPLATES = [
  {
    name: "Simple Response",
    schema: {
      type: "object",
      properties: {
        response: { type: "string", description: "The main response text" },
        confidence: { type: "number", description: "Confidence score 0-1" },
      },
      required: ["response"],
    },
  },
  {
    name: "Classification",
    schema: {
      type: "object",
      properties: {
        category: { type: "string", description: "The classified category" },
        confidence: { type: "number", description: "Confidence score 0-1" },
        reasoning: { type: "string", description: "Explanation for classification" },
      },
      required: ["category", "confidence"],
    },
  },
  {
    name: "Extraction",
    schema: {
      type: "object",
      properties: {
        items: {
          type: "array",
          items: {
            type: "object",
            properties: {
              name: { type: "string" },
              value: { type: "string" },
            },
          },
          description: "Extracted items",
        },
      },
      required: ["items"],
    },
  },
  {
    name: "Analysis",
    schema: {
      type: "object",
      properties: {
        summary: { type: "string", description: "Brief summary" },
        key_points: { type: "array", items: { type: "string" }, description: "Key points" },
        sentiment: { type: "string", description: "Overall sentiment" },
        score: { type: "number", description: "Relevance score 0-100" },
      },
      required: ["summary", "key_points"],
    },
  },
];

type PropertyType = (typeof PROPERTY_TYPES)[number]["value"];

interface SchemaProperty {
  id: string;
  name: string;
  type: PropertyType;
  description: string;
  required: boolean;
  // For arrays
  itemType?: PropertyType;
  // For nested objects
  properties?: SchemaProperty[];
  // Expanded state for nested
  expanded?: boolean;
  // Enum values for string type
  enum?: string[];
}

interface StructuredOutputBuilderProps {
  value: Record<string, any> | null;
  onChange: (value: Record<string, any> | null) => void;
  disabled?: boolean;
  height?: number;
  className?: string;
}

// Generate unique ID
const generateId = () => Math.random().toString(36).substring(2, 9);

// Convert schema to properties
function schemaToProperties(schema: Record<string, any> | null): SchemaProperty[] {
  if (!schema || !schema.properties) return [];

  const requiredFields = schema.required || [];

  return Object.entries(schema.properties).map(([name, prop]: [string, any]) => {
    const property: SchemaProperty = {
      id: generateId(),
      name,
      type: prop.type || "string",
      description: prop.description || "",
      required: requiredFields.includes(name),
      expanded: false,
    };

    // Handle arrays
    if (prop.type === "array" && prop.items) {
      property.itemType = prop.items.type || "string";
      if (prop.items.type === "object" && prop.items.properties) {
        property.properties = schemaToProperties(prop.items);
      }
    }

    // Handle nested objects
    if (prop.type === "object" && prop.properties) {
      property.properties = schemaToProperties(prop);
    }

    // Handle enums
    if (prop.enum) {
      property.enum = prop.enum;
    }

    return property;
  });
}

// Convert properties to schema
function propertiesToSchema(properties: SchemaProperty[]): Record<string, any> | null {
  if (properties.length === 0) return null;

  const schema: Record<string, any> = {
    type: "object",
    properties: {},
    required: [],
  };

  properties.forEach((prop) => {
    const propSchema: Record<string, any> = {
      type: prop.type,
    };

    if (prop.description) {
      propSchema.description = prop.description;
    }

    if (prop.enum && prop.enum.length > 0) {
      propSchema.enum = prop.enum;
    }

    // Handle arrays
    if (prop.type === "array") {
      if (prop.itemType === "object" && prop.properties) {
        propSchema.items = propertiesToSchema(prop.properties);
      } else {
        propSchema.items = { type: prop.itemType || "string" };
      }
    }

    // Handle nested objects
    if (prop.type === "object" && prop.properties) {
      const nested = propertiesToSchema(prop.properties);
      if (nested) {
        propSchema.properties = nested.properties;
        if (nested.required?.length > 0) {
          propSchema.required = nested.required;
        }
      }
    }

    schema.properties[prop.name] = propSchema;

    if (prop.required) {
      schema.required.push(prop.name);
    }
  });

  if (schema.required.length === 0) {
    delete schema.required;
  }

  return schema;
}

// Property row component
function PropertyRow({
  property,
  onUpdate,
  onRemove,
  depth = 0,
  disabled,
}: {
  property: SchemaProperty;
  onUpdate: (updates: Partial<SchemaProperty>) => void;
  onRemove: () => void;
  depth?: number;
  disabled?: boolean;
}) {
  const [isExpanded, setIsExpanded] = useState(property.expanded ?? false);
  const hasChildren = property.type === "object" || (property.type === "array" && property.itemType === "object");

  const addNestedProperty = useCallback(() => {
    const newProp: SchemaProperty = {
      id: generateId(),
      name: "",
      type: "string",
      description: "",
      required: false,
    };
    onUpdate({
      properties: [...(property.properties || []), newProp],
    });
    setIsExpanded(true);
  }, [property.properties, onUpdate]);

  const updateNestedProperty = useCallback(
    (id: string, updates: Partial<SchemaProperty>) => {
      onUpdate({
        properties: (property.properties || []).map((p) =>
          p.id === id ? { ...p, ...updates } : p
        ),
      });
    },
    [property.properties, onUpdate]
  );

  const removeNestedProperty = useCallback(
    (id: string) => {
      onUpdate({
        properties: (property.properties || []).filter((p) => p.id !== id),
      });
    },
    [property.properties, onUpdate]
  );

  return (
    <div className={cn("group", depth > 0 && "ml-4 pl-3 border-l-2 border-fill-2")}>
      <div
        className={cn(
          "p-2.5 rounded-lg border transition-colors",
          "hover:border-border bg-card",
          depth === 0 && "bg-fill-3"
        )}
      >
        {/* Header: Name + Actions */}
        <div className="flex items-center gap-2 mb-2">
          {/* Expand/Collapse for nested types */}
          {hasChildren && (
            <button
              type="button"
              onClick={() => setIsExpanded(!isExpanded)}
              aria-label={isExpanded ? 'Collapse property' : 'Expand property'}
              aria-expanded={isExpanded}
              className="p-1 hover:bg-fill-2 rounded shrink-0"
              disabled={disabled}
            >
              {isExpanded ? (
                <ChevronDown size={14} strokeWidth={1.5} className="text-muted-foreground" aria-hidden="true" />
              ) : (
                <ChevronRight size={14} strokeWidth={1.5} className="text-muted-foreground" aria-hidden="true" />
              )}
            </button>
          )}

          {/* Property Name */}
          <Input
            value={property.name}
            onChange={(e) => onUpdate({ name: e.target.value })}
            placeholder="property_name"
            aria-label="Property name"
            name="propertyName"
            autoComplete="off"
            spellCheck={false}
            className="h-7 text-xs font-mono flex-1"
            disabled={disabled}
          />

          {/* Required Toggle */}
          <button
            type="button"
            onClick={() => onUpdate({ required: !property.required })}
            className={cn(
              "shrink-0 px-2 py-1 rounded text-xs font-medium transition-colors border",
              property.required
                ? "bg-primary/10 text-primary border-primary/20"
                : "bg-fill-3 text-muted-foreground border-transparent hover:bg-fill-2"
            )}
            disabled={disabled}
          >
            {property.required ? "Required" : "Optional"}
          </button>

          {/* Remove Button */}
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={`Remove property ${property.name || ''}`.trim()}
            className="h-7 w-7 shrink-0 opacity-50 hover:opacity-100 transition-opacity"
            onClick={onRemove}
            disabled={disabled}
          >
            <Trash2 size={14} strokeWidth={1.5} className="text-muted-foreground hover:text-destructive" aria-hidden="true" />
          </Button>
        </div>

        {/* Type Selection */}
        <div className="flex items-center gap-2 mb-2">
          <Label className="text-xs text-muted-foreground shrink-0 w-10">Type</Label>
          <Select
            value={property.type}
            onValueChange={(value: PropertyType) => {
              const updates: Partial<SchemaProperty> = { type: value };
              if (value === "array") {
                updates.itemType = "string";
              }
              if (value === "object" && !property.properties) {
                updates.properties = [];
              }
              onUpdate(updates);
            }}
            disabled={disabled}
          >
            <SelectTrigger className="h-7 flex-1 text-xs">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {PROPERTY_TYPES.map((type) => (
                <SelectItem key={type.value} value={type.value} className="text-xs">
                  <span className="flex items-center gap-2">
                    <span className="font-mono text-muted-foreground w-5 text-center">
                      {type.icon}
                    </span>
                    {type.label}
                  </span>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        {/* Array Item Type - shown only when type is array */}
        {property.type === "array" && (
          <div className="flex items-center gap-2 mb-2 pl-10">
            <Label className="text-xs text-muted-foreground shrink-0">Items</Label>
            <Select
              value={property.itemType || "string"}
              onValueChange={(value: PropertyType) => {
                const updates: Partial<SchemaProperty> = { itemType: value };
                if (value === "object" && !property.properties) {
                  updates.properties = [];
                }
                onUpdate(updates);
              }}
              disabled={disabled}
            >
              <SelectTrigger className="h-7 flex-1 text-xs">
                <SelectValue placeholder="Item type" />
              </SelectTrigger>
              <SelectContent>
                {PROPERTY_TYPES.map((type) => (
                  <SelectItem key={type.value} value={type.value} className="text-xs">
                    <span className="flex items-center gap-2">
                      <span className="font-mono text-muted-foreground w-5 text-center">
                        {type.icon}
                      </span>
                      {type.label}
                    </span>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        )}

        {/* Description */}
        <div className="flex items-start gap-2">
          <Label htmlFor={`prop-desc-${property.name || 'root'}`} className="text-xs text-muted-foreground shrink-0 w-10 pt-1.5">Desc</Label>
          <Input
            id={`prop-desc-${property.name || 'root'}`}
            name="description"
            autoComplete="off"
            value={property.description}
            onChange={(e) => onUpdate({ description: e.target.value })}
            placeholder="Brief description…"
            className="h-7 text-xs flex-1"
            disabled={disabled}
          />
        </div>
      </div>

      {/* Nested Properties */}
      {hasChildren && isExpanded && (
        <div className="mt-2 space-y-2">
          {(property.properties || []).map((nestedProp) => (
            <PropertyRow
              key={nestedProp.id}
              property={nestedProp}
              onUpdate={(updates) => updateNestedProperty(nestedProp.id, updates)}
              onRemove={() => removeNestedProperty(nestedProp.id)}
              depth={depth + 1}
              disabled={disabled}
            />
          ))}
          <Button
            variant="outline"
            size="sm"
            className="ml-4 h-7 text-xs"
            onClick={addNestedProperty}
            disabled={disabled}
          >
            <Plus size={14} strokeWidth={1.5} className="mr-1.5" />
            Add nested property
          </Button>
        </div>
      )}
    </div>
  );
}

export function StructuredOutputBuilder({
  value,
  onChange,
  disabled = false,
  height = 200,
  className,
}: StructuredOutputBuilderProps) {
  const [mode, setMode] = useState<"visual" | "json">("visual");
  const [properties, setProperties] = useState<SchemaProperty[]>(() =>
    schemaToProperties(value)
  );
  const [copied, setCopied] = useState(false);
  // Raw text the user is typing in JSON mode. While non-null it is authoritative
  // for the editor, so invalid intermediate JSON is preserved verbatim instead
  // of being pushed upstream and re-stringified (which corrupted the text).
  const [jsonDraft, setJsonDraft] = useState<string | null>(null);

  // Sync properties to schema
  const updateSchema = useCallback(
    (newProperties: SchemaProperty[]) => {
      setProperties(newProperties);
      onChange(propertiesToSchema(newProperties));
    },
    [onChange]
  );

  // Add new property
  const addProperty = useCallback(() => {
    const newProp: SchemaProperty = {
      id: generateId(),
      name: "",
      type: "string",
      description: "",
      required: false,
    };
    updateSchema([...properties, newProp]);
  }, [properties, updateSchema]);

  // Update property
  const updateProperty = useCallback(
    (id: string, updates: Partial<SchemaProperty>) => {
      updateSchema(
        properties.map((p) => (p.id === id ? { ...p, ...updates } : p))
      );
    },
    [properties, updateSchema]
  );

  // Remove property
  const removeProperty = useCallback(
    (id: string) => {
      updateSchema(properties.filter((p) => p.id !== id));
    },
    [properties, updateSchema]
  );

  // Handle JSON mode change
  const handleJsonChange = useCallback(
    (jsonValue: string) => {
      setJsonDraft(jsonValue);
      try {
        const parsed = jsonValue ? JSON.parse(jsonValue) : null;
        onChange(parsed);
        setProperties(schemaToProperties(parsed));
      } catch {
        // Invalid JSON: keep the raw text in the editor (draft), do NOT push a
        // string to a Record<string, any> | null consumer.
      }
    },
    [onChange]
  );

  // Handle paste from clipboard
  const handlePaste = useCallback(async () => {
    try {
      const text = await navigator.clipboard.readText();
      const parsed = JSON.parse(text);
      onChange(parsed);
      setProperties(schemaToProperties(parsed));
    } catch {
      // Invalid JSON, ignore
    }
  }, [onChange]);

  // Copy to clipboard
  const handleCopy = useCallback(async () => {
    if (value) {
      await navigator.clipboard.writeText(JSON.stringify(value, null, 2));
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  }, [value]);

  // Current schema for display
  const currentSchema = useMemo(
    () => propertiesToSchema(properties),
    [properties]
  );

  return (
    <div className={cn("space-y-2", className)}>
      {/* Mode Toggle & Actions */}
      <div className="flex items-center justify-between">
        <ToggleGroupPrimitive.Root
          type="single"
          value={mode}
          disabled={disabled}
          aria-label="Editor mode"
          onValueChange={(next) => {
            // Radix emits "" when the selected item is re-clicked; ignoring it
            // blocks deselection AND preserves an in-progress jsonDraft.
            if (!next) return;
            if (next === "json") setJsonDraft(null);
            setMode(next as "visual" | "json");
          }}
          className="inline-flex items-center rounded-[7px] border border-(--seg-outline-border) bg-(--seg-outline-track) p-[3px]"
        >
          {MODE_OPTIONS.map((option) => (
            <ToggleGroupPrimitive.Item
              key={option.value}
              value={option.value}
              className={cn(
                "flex h-7 items-center gap-1.5 rounded-[5px] border border-transparent bg-transparent px-[9px] text-xs font-medium text-(--peek-muted) transition-colors",
                "hover:text-foreground focus-visible:text-foreground",
                "data-[state=on]:border-(--seg-outline-border) data-[state=on]:bg-(--seg-outline-track) data-[state=on]:text-foreground",
                "disabled:pointer-events-none disabled:opacity-50"
              )}
            >
              {option.icon}
              {option.label}
            </ToggleGroupPrimitive.Item>
          ))}
        </ToggleGroupPrimitive.Root>

        <div className="flex items-center gap-1">
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                className="h-6 w-6 text-(--peek-muted) hover:text-foreground"
                onClick={handlePaste}
                disabled={disabled}
              >
                <Clipboard size={13} strokeWidth={1.5} />
              </Button>
            </TooltipTrigger>
            <TooltipContent side="top" className="text-xs">
              Paste JSON from clipboard
            </TooltipContent>
          </Tooltip>

          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                className="h-6 w-6 text-(--peek-muted) hover:text-foreground"
                onClick={handleCopy}
                disabled={disabled || !value}
              >
                {copied ? (
                  <Check size={13} strokeWidth={1.5} className={statusTextClass.success} />
                ) : (
                  <Copy size={13} strokeWidth={1.5} />
                )}
              </Button>
            </TooltipTrigger>
            <TooltipContent side="top" className="text-xs">
              Copy schema
            </TooltipContent>
          </Tooltip>
        </div>
      </div>

      {/* Visual Builder Mode */}
      {mode === "visual" && (
        <div className="space-y-1">
          {properties.length === 0 ? (
            <div className="rounded-lg border border-dashed border-(--field-border-strong) p-[11px] text-center">
              <div className="text-xs text-(--peek-muted)">
                Start from scratch or use a template
              </div>
              <div className="mt-2 flex flex-wrap items-center justify-center gap-1">
                {TEMPLATES.map((template) => (
                  <button
                    key={template.name}
                    type="button"
                    className={cn(
                      "flex h-[25px] items-center rounded-full border border-(--chip-outline-border) bg-(--chip-outline-bg)",
                      "px-[7px] text-xs font-normal text-foreground transition-colors",
                      "hover:border-(--field-border-strong) disabled:pointer-events-none disabled:opacity-50"
                    )}
                    onClick={() => {
                      onChange(template.schema);
                      setProperties(schemaToProperties(template.schema));
                    }}
                    disabled={disabled}
                  >
                    {template.name}
                  </button>
                ))}
              </div>
              <button
                type="button"
                className="mx-auto mt-2 flex h-[26px] items-center justify-center gap-1 text-xs font-medium text-foreground transition-colors hover:text-(--peek-muted) disabled:pointer-events-none disabled:opacity-50"
                onClick={addProperty}
                disabled={disabled}
              >
                <Plus size={12} strokeWidth={2} aria-hidden="true" />
                Add property manually
              </button>
            </div>
          ) : (
            <>
              {/* Properties */}
              <div className="space-y-2 max-h-[280px] overflow-y-auto pr-1">
                {properties.map((prop) => (
                  <PropertyRow
                    key={prop.id}
                    property={prop}
                    onUpdate={(updates) => updateProperty(prop.id, updates)}
                    onRemove={() => removeProperty(prop.id)}
                    disabled={disabled}
                  />
                ))}
              </div>

              {/* Add Property Button */}
              <Button
                variant="outline"
                size="sm"
                className="w-full h-8 text-xs mt-2"
                onClick={addProperty}
                disabled={disabled}
              >
                <Plus size={14} strokeWidth={1.5} className="mr-1.5" />
                Add property
              </Button>
            </>
          )}
        </div>
      )}

      {/* JSON Mode */}
      {mode === "json" && (
        <MonacoJsonEditor
          value={jsonDraft ?? (value ? JSON.stringify(value, null, 2) : "")}
          onChange={handleJsonChange}
          placeholder='{"type": "object", "properties": {...}}'
          height={height}
          fontSize={10}
          lineHeight={15}
          disabled={disabled}
        />
      )}
    </div>
  );
}
