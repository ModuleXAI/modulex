"use client";

import { memo, useCallback, useMemo } from "react";
import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Slider } from "@/components/ui/slider";
import { Separator } from "@/components/ui/separator";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ReferenceField } from "@/components/workflow/reference-field";
import { SectionWrapper } from "../sections/section-wrapper";
import { Database, Search, Settings, Loader2 } from "lucide-react";
import { useKnowledgeBases } from "@/hooks/use-knowledge-bases";
import type { NodeInspectorCommonProps } from "../inspector-shell";

const OUTPUT_FORMATS = [
  { value: "chunks", label: "Chunks (Array)" },
  { value: "context", label: "Context (String)" },
  { value: "both", label: "Both" },
];

export interface KnowledgeInspectorProps extends NodeInspectorCommonProps {}

function KnowledgeInspectorComponent({
  node,
  onUpdate,
  disabled,
  availableOutputs,
}: KnowledgeInspectorProps) {
  const nodeData = node.data as Record<string, any>;
  const config = (nodeData?.knowledge_config || {}) as Record<string, any>;

  const { knowledgeBases, loading: kbLoading } = useKnowledgeBases();

  // Filter only active knowledge bases that have credential_id
  const activeKnowledgeBases = useMemo(() => {
    return knowledgeBases.filter(kb => kb.status === "active" && kb.credential_id);
  }, [knowledgeBases]);

  const updateConfig = useCallback(
    (updates: Record<string, any>) => {
      onUpdate({
        knowledge_config: { ...config, ...updates },
      });
    },
    [config, onUpdate]
  );

  // Get selected KB name for display (the node stores the KB's credential_id)
  const selectedKB = useMemo(() => {
    if (!config.credential_id) return null;
    return knowledgeBases.find(kb => kb.credential_id === config.credential_id);
  }, [config.credential_id, knowledgeBases]);

  return (
    <div className="space-y-4">
      {/* Knowledge Base Section */}
      <SectionWrapper title="Knowledge base" icon={<Database size={16} strokeWidth={1.5} />} defaultOpen>
        <div className="space-y-2">
          <Label htmlFor="knowledge-base-select" className="text-xs text-muted-foreground">
            Knowledge base
          </Label>
          {kbLoading ? (
            <div className="flex items-center gap-2 h-9 px-3 bg-fill-3 rounded-md border border-fill-2" role="status" aria-live="polite">
              <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin text-muted-foreground" aria-hidden="true" />
              <span className="text-xs text-muted-foreground">Loading…</span>
            </div>
          ) : activeKnowledgeBases.length === 0 ? (
            <div className="flex items-center gap-2 h-9 px-3 bg-fill-3 rounded-md border border-dashed border-fill-2">
              <Database size={14} strokeWidth={1.5} className="text-muted-foreground" />
              <span className="text-xs text-muted-foreground">
                No knowledge bases available
              </span>
            </div>
          ) : (
            <Select
              value={config.credential_id || ""}
              onValueChange={(value) => updateConfig({ credential_id: value })}
              disabled={disabled}
            >
              <SelectTrigger id="knowledge-base-select" className="h-9">
                <SelectValue placeholder="Select…">
                  {selectedKB ? (
                    <div className="flex items-center gap-2 min-w-0">
                      <Database size={14} strokeWidth={1.5} className="text-muted-foreground shrink-0" />
                      <span className="truncate text-xs" title={selectedKB.name}>{selectedKB.name}</span>
                    </div>
                  ) : (
                    <span className="text-xs text-muted-foreground">Select…</span>
                  )}
                </SelectValue>
              </SelectTrigger>
              <SelectContent align="start" className="min-w-[200px]">
                {activeKnowledgeBases.map((kb) => (
                  <SelectItem
                    key={kb.id}
                    value={kb.credential_id!}
                    className="py-1.5 cursor-pointer"
                  >
                    <div className="flex items-center justify-between gap-3 w-full">
                      <div className="flex items-center gap-2 min-w-0">
                        <Database size={14} strokeWidth={1.5} className="text-muted-foreground shrink-0" />
                        <span className="text-xs truncate">{kb.name}</span>
                      </div>
                      <span className="text-xs text-muted-foreground font-mono tabular-nums shrink-0">
                        {kb.document_count}/{kb.total_chunks}
                      </span>
                    </div>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
          {selectedKB && (
            <p className="text-xs text-muted-foreground">
              {selectedKB.document_count} docs · {selectedKB.total_chunks} chunks
            </p>
          )}
        </div>
      </SectionWrapper>

      {/* Query Section */}
      <SectionWrapper title="Query" icon={<Search size={16} strokeWidth={1.5} />} defaultOpen>
        <ReferenceField
          label="Query template"
          value={config.query || ""}
          onChange={(value) => updateConfig({ query: value })}
          placeholder="{{user_question}}"
          multiline
          rows={2}
          outputs={availableOutputs}
          disabled={disabled}
        />
      </SectionWrapper>

      {/* Retrieval Settings */}
      <SectionWrapper title="Settings" icon={<Settings size={16} strokeWidth={1.5} />} defaultOpen>
        <div className="space-y-4">
          {/* Top K */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <Label className="text-xs text-muted-foreground">Top K</Label>
              <Badge variant="count" className="text-xs font-mono font-normal px-1.5 py-0.5">
                {config.top_k || 5}
              </Badge>
            </div>
            <Slider
              value={[config.top_k || 5]}
              onValueChange={([value]) => updateConfig({ top_k: value })}
              min={1}
              max={50}
              step={1}
              disabled={disabled}
              className="w-full"
            />
          </div>

          {/* Min Score */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <Label className="text-xs text-muted-foreground">
                Min score
              </Label>
              <Badge variant="count" className="text-xs font-mono font-normal px-1.5 py-0.5">
                {(config.min_score || 0.3).toFixed(2)}
              </Badge>
            </div>
            <Slider
              value={[config.min_score || 0.3]}
              onValueChange={([value]) => updateConfig({ min_score: value })}
              min={0}
              max={1}
              step={0.05}
              disabled={disabled}
              className="w-full"
            />
          </div>

          <Separator />

          {/* Output Format */}
          <div className="space-y-2">
            <Label htmlFor="knowledge-output-format" className="text-xs text-muted-foreground">
              Output format
            </Label>
            <Select
              value={config.output_format || "context"}
              onValueChange={(value) => updateConfig({ output_format: value })}
              disabled={disabled}
            >
              <SelectTrigger id="knowledge-output-format" className="h-9">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {OUTPUT_FORMATS.map((fmt) => (
                  <SelectItem key={fmt.value} value={fmt.value}>
                    {fmt.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {/* Include metadata/source toggles */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <Label className="text-xs">Include metadata</Label>
              <Switch
                checked={config.include_metadata !== false}
                onCheckedChange={(checked) =>
                  updateConfig({ include_metadata: checked })
                }
                disabled={disabled}
              />
            </div>
            <div className="flex items-center justify-between">
              <Label className="text-xs">Include source</Label>
              <Switch
                checked={config.include_source !== false}
                onCheckedChange={(checked) =>
                  updateConfig({ include_source: checked })
                }
                disabled={disabled}
              />
            </div>
          </div>
        </div>
      </SectionWrapper>
    </div>
  );
}

export const KnowledgeInspector = memo(KnowledgeInspectorComponent);
