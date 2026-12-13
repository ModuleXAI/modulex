"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Info, Loader2, Plus, RotateCcw, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { TimezoneSelector } from "@/components/schedules/timezone-selector";
import { NodeModelSelector } from "@/components/node-model-selector";
import { ReferenceField } from "@/components/workflow/reference-field";
import { useOrgWorkflows } from "@/hooks/use-project-bindings";
import { schedulesAPI } from "@/lib/api/schedules";
import {
  workflowsAPI,
  type WorkflowWebhooksResponse,
} from "@/lib/api/workflows";
import type {
  MetadataDrivenNodeType,
  NodeFieldSpec,
  NodeTypeOptionDefinition,
  Provider,
} from "@/lib/drafts/types";
import { cn } from "@/lib/utils";
import { useWorkflowSyncStore } from "@/stores/workflow-sync-store";
import type { NodeInspectorCommonProps } from "../inspector-shell";
import { SectionWrapper } from "../sections/section-wrapper";

interface MetadataDrivenInspectorProps extends NodeInspectorCommonProps {
  definition?: MetadataDrivenNodeType;
  workflowId?: string;
  providers: Provider[];
  inactiveProviders: Provider[];
}

interface KeyValueRow {
  key: string;
  value: string;
}

function fieldLabel(value: string): string {
  return value
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function asString(value: unknown): string {
  if (value === null || value === undefined) return "";
  return typeof value === "string" ? value : JSON.stringify(value);
}

function KeyValueEditor({
  value,
  onChange,
  outputs,
  disabled,
  label,
}: {
  value: Record<string, unknown>;
  onChange: (value: Record<string, unknown>) => void;
  outputs: NodeInspectorCommonProps["availableOutputs"];
  disabled: boolean;
  label: string;
}) {
  const serialized = JSON.stringify(value || {});
  const lastSerialized = useRef(serialized);
  const [rows, setRows] = useState<KeyValueRow[]>(() =>
    Object.entries(value || {}).map(([key, item]) => ({ key, value: asString(item) })),
  );

  useEffect(() => {
    if (lastSerialized.current !== serialized) {
      lastSerialized.current = serialized;
      setRows(Object.entries(value || {}).map(([key, item]) => ({ key, value: asString(item) })));
    }
  }, [serialized, value]);

  const commit = useCallback((nextRows: KeyValueRow[]) => {
    setRows(nextRows);
    onChange(Object.fromEntries(nextRows.filter((row) => row.key.trim()).map((row) => [row.key.trim(), row.value])));
  }, [onChange]);

  return (
    <div className="space-y-2">
      {rows.map((row, index) => (
        <div key={index} className="grid grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)_28px] items-start gap-1.5">
          <Input
            aria-label={`${label} key ${index + 1}`}
            value={row.key}
            onChange={(event) => commit(rows.map((item, itemIndex) => itemIndex === index ? { ...item, key: event.target.value } : item))}
            placeholder="Name"
            disabled={disabled}
            className="h-8 text-xs font-mono"
          />
          <ReferenceField
            value={row.value}
            onChange={(next) => commit(rows.map((item, itemIndex) => itemIndex === index ? { ...item, value: next } : item))}
            outputs={outputs}
            placeholder="Value"
            disabled={disabled}
            aria-label={`${label} value ${index + 1}`}
          />
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={`Remove ${label} row ${index + 1}`}
            onClick={() => commit(rows.filter((_, itemIndex) => itemIndex !== index))}
            disabled={disabled}
            className="h-8 w-7 text-muted-foreground hover:text-destructive"
          >
            <Trash2 size={14} strokeWidth={1.5} />
          </Button>
        </div>
      ))}
      <Button
        type="button"
        variant="outline"
        size="sm"
        onClick={() => setRows((current) => [...current, { key: "", value: "" }])}
        disabled={disabled}
        className="h-8 gap-1.5 text-xs"
      >
        <Plus size={14} strokeWidth={1.5} />
        Add row
      </Button>
    </div>
  );
}

type Criterion = { name?: string; description?: string; weight?: number };

function CriteriaEditor({
  value,
  onChange,
  disabled,
}: {
  value: Criterion[];
  onChange: (value: Criterion[]) => void;
  disabled: boolean;
}) {
  return (
    <div className="space-y-2">
      {value.map((criterion, index) => (
        <div key={index} className="space-y-2 rounded-lg border border-(--field-border) bg-(--field-section-bg) p-2.5">
          <div className="flex gap-2">
            <Input
              value={criterion.name || ""}
              onChange={(event) => onChange(value.map((item, itemIndex) => itemIndex === index ? { ...item, name: event.target.value } : item))}
              placeholder="Criterion name"
              aria-label={`Criterion ${index + 1} name`}
              disabled={disabled}
              className="h-8 min-w-0 flex-1 text-xs"
            />
            <Input
              type="number"
              inputMode="decimal"
              min={0}
              step="any"
              value={criterion.weight ?? 1}
              onChange={(event) => onChange(value.map((item, itemIndex) => itemIndex === index ? { ...item, weight: Number(event.target.value) } : item))}
              aria-label={`Criterion ${index + 1} weight`}
              disabled={disabled}
              className="h-8 w-20 text-xs font-mono"
            />
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={`Remove criterion ${index + 1}`}
              onClick={() => onChange(value.filter((_, itemIndex) => itemIndex !== index))}
              disabled={disabled}
              className="h-8 w-8 text-muted-foreground hover:text-destructive"
            >
              <Trash2 size={14} strokeWidth={1.5} />
            </Button>
          </div>
          <Textarea
            value={criterion.description || ""}
            onChange={(event) => onChange(value.map((item, itemIndex) => itemIndex === index ? { ...item, description: event.target.value } : item))}
            placeholder="What should a high score mean?"
            aria-label={`Criterion ${index + 1} description`}
            disabled={disabled}
            rows={2}
            className="text-xs"
          />
        </div>
      ))}
      <Button
        type="button"
        variant="outline"
        size="sm"
        onClick={() => onChange([...value, { name: "", description: "", weight: 1 }])}
        disabled={disabled}
        className="h-8 gap-1.5 text-xs"
      >
        <Plus size={14} strokeWidth={1.5} />
        Add criterion
      </Button>
    </div>
  );
}

function WebhookRuntimePanel({ workflowId, nodeId }: { workflowId?: string; nodeId: string }) {
  const enabled = Boolean(workflowId && workflowId !== "new");
  const [confirmRotate, setConfirmRotate] = useState(false);
  const [rotating, setRotating] = useState(false);
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ["workflow-webhooks", workflowId],
    queryFn: () => workflowsAPI.getWebhooks(workflowId as string),
    enabled,
    retry: false,
  });
  const runtime = query.data?.triggers.find((trigger) => trigger.trigger_node_id === nodeId) ?? null;

  const copy = (value: string, label: string) => {
    void navigator.clipboard.writeText(value);
    toast.success(`${label} copied`);
  };

  const rotate = async () => {
    if (!workflowId) return;
    setRotating(true);
    try {
      const next = await workflowsAPI.rotateWebhook(workflowId, nodeId);
      queryClient.setQueryData<WorkflowWebhooksResponse>(["workflow-webhooks", workflowId], (current) => current ? {
        triggers: current.triggers.map((trigger) => trigger.trigger_node_id === nodeId
          ? { ...trigger, url: next.url, signing_secret: next.signing_secret }
          : trigger),
      } : current);
      setConfirmRotate(false);
      toast.success("Webhook rotated");
    } catch (error) {
      toast.error("Failed to rotate webhook", { description: error instanceof Error ? error.message : undefined });
    } finally {
      setRotating(false);
    }
  };

  return (
    <>
      <SectionWrapper title="Deployed webhook" defaultOpen>
        {!enabled || (!query.isLoading && !runtime) ? (
          <p className="text-xs leading-relaxed text-muted-foreground">
            The webhook URL and signing secret are issued on deploy.
          </p>
        ) : query.isLoading ? (
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" />
            Loading webhook…
          </div>
        ) : runtime ? (
          <div className="space-y-3">
            {[
              ["URL", runtime.url],
              ["Signing secret", runtime.signing_secret],
            ].map(([label, value]) => (
              <div key={label} className="space-y-1.5">
                <Label className="text-xs text-muted-foreground">{label}</Label>
                <div className="flex gap-1.5">
                  <Input readOnly value={value} className="h-8 min-w-0 flex-1 text-xs font-mono" />
                  <Button type="button" variant="outline" size="icon" aria-label={`Copy ${label.toLowerCase()}`} onClick={() => copy(value, label)} className="h-8 w-8">
                    <Copy size={14} strokeWidth={1.5} />
                  </Button>
                </div>
              </div>
            ))}
            <div className="grid grid-cols-2 gap-2 rounded-lg border border-(--field-border) bg-(--field-section-bg) p-2.5 text-xs">
              <div><span className="text-muted-foreground">Calls</span><p className="font-mono text-foreground">{runtime.call_count}</p></div>
              <div><span className="text-muted-foreground">Rejected</span><p className="font-mono text-foreground">{runtime.rejected_count}</p></div>
            </div>
            <Button type="button" variant="outline" size="sm" onClick={() => setConfirmRotate(true)} className="h-8 gap-1.5 text-xs">
              <RotateCcw size={14} strokeWidth={1.5} />
              Rotate URL and secret
            </Button>
          </div>
        ) : null}
      </SectionWrapper>
      <AlertDialog open={confirmRotate} onOpenChange={setConfirmRotate}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Rotate webhook URL and secret?</AlertDialogTitle>
            <AlertDialogDescription>
              This immediately breaks every existing sender. They will receive a 404 until they use the new URL and signing secret.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={rotating}>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={(event) => { event.preventDefault(); void rotate(); }} disabled={rotating}>
              {rotating && <Loader2 size={14} strokeWidth={1.5} className="mr-1.5 motion-safe:animate-spin" />}
              Rotate webhook
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}

function ScheduleRuntimePanel({ workflowId, nodeId }: { workflowId?: string; nodeId: string }) {
  const query = useQuery({
    queryKey: ["workflow-trigger-schedules", workflowId],
    queryFn: () => schedulesAPI.list({ workflow_id: workflowId as string, limit: 100 }),
    enabled: Boolean(workflowId && workflowId !== "new"),
  });
  const registration = useMemo(() => {
    const schedules = query.data?.schedules || [];
    return schedules.find((schedule) => schedule.trigger_node_id === nodeId) ?? (schedules.length === 1 ? schedules[0] : null);
  }, [query.data, nodeId]);

  return (
    <SectionWrapper title="Schedule registration" defaultOpen={false} variant="card">
      {query.isLoading ? (
        <div className="flex items-center gap-2 text-xs text-muted-foreground"><Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" />Loading runtime state…</div>
      ) : registration ? (
        <dl className="grid grid-cols-2 gap-x-3 gap-y-2 text-xs">
          <div><dt className="text-muted-foreground">Next run</dt><dd className="font-mono text-foreground">{registration.next_run_at ? new Date(registration.next_run_at).toLocaleString() : "—"}</dd></div>
          <div><dt className="text-muted-foreground">Last status</dt><dd className="capitalize text-foreground">{registration.last_run_status || "—"}</dd></div>
          <div><dt className="text-muted-foreground">Runs</dt><dd className="font-mono text-foreground">{registration.total_runs}</dd></div>
          <div><dt className="text-muted-foreground">Failed</dt><dd className="font-mono text-foreground">{registration.failed_runs}</dd></div>
        </dl>
      ) : (
        <p className="text-xs leading-relaxed text-muted-foreground">Runtime state appears here after this trigger is deployed.</p>
      )}
    </SectionWrapper>
  );
}

export function MetadataDrivenInspector({
  node,
  onUpdate,
  disabled,
  availableOutputs,
  definition,
  workflowId,
  providers,
  inactiveProviders,
}: MetadataDrivenInspectorProps) {
  const nodeType = String(node.data.nodeType || node.type || "");
  const configKey = Object.keys(definition?.default_schema || {}).find((key) => key.endsWith("_config")) || `${nodeType}_config`;
  const config = useMemo(
    () => (node.data[configKey] || {}) as Record<string, unknown>,
    [configKey, node.data],
  );
  // `config_fields` belongs to the bespoke routing/container inspectors. This
  // renderer intentionally consumes only the newer metadata convention.
  const fieldSpecs = definition?.field_specs || {};
  const workflows = useOrgWorkflows(nodeType === "workflow");
  const socketWorkflows = useWorkflowSyncStore((state) => state.workflowList);

  const updateField = useCallback((field: string, value: unknown) => {
    onUpdate({ [configKey]: { ...config, [field]: value } });
  }, [configKey, config, onUpdate]);

  const optionsFor = (field: string, spec: NodeFieldSpec): NodeTypeOptionDefinition[] => {
    if (field === "operation" && definition?.operations) return definition.operations;
    if (field === "scope" && definition?.scopes) return definition.scopes;
    if (field === "schedule_type" && definition?.schedule_types) return definition.schedule_types;
    if (spec.options) return spec.options.map((option) => ({ value: option, label: option }));
    const current = config[field] ?? spec.default;
    return current === null || current === undefined || current === "" ? [] : [{ value: String(current), label: fieldLabel(String(current)) }];
  };

  const selectedHelper = (field: string, spec: NodeFieldSpec) =>
    optionsFor(field, spec).find((option) => option.value === String(config[field] ?? spec.default ?? ""));

  const isFieldVisible = (field: string) => {
    const dependentGroups: Array<{ selector: string; options?: NodeTypeOptionDefinition[] }> = [
      { selector: "operation", options: definition?.operations },
      { selector: "schedule_type", options: definition?.schedule_types },
    ];
    for (const group of dependentGroups) {
      if (!group.options?.length || field === group.selector) continue;
      const conditionalFields = new Set(group.options.flatMap((option) => [
        ...(option.required_fields || []),
        ...(option.optional_fields || []),
      ]));
      if (!conditionalFields.has(field)) continue;
      const selected = group.options.find((option) => option.value === config[group.selector]);
      const selectedFields = new Set([...(selected?.required_fields || []), ...(selected?.optional_fields || [])]);
      if (!selectedFields.has(field)) return false;
    }
    return true;
  };

  const renderField = (field: string, spec: NodeFieldSpec) => {
    const value = config[field] ?? spec.default;
    const label = fieldLabel(field);
    if (spec.input === "llm") {
      const llm = value && typeof value === "object" && !Array.isArray(value)
        ? value as Record<string, unknown>
        : {};
      const selected = typeof llm.integration_name === "string" &&
        typeof llm.provider_id === "string" &&
        typeof llm.model_id === "string" &&
        llm.integration_name && llm.provider_id && llm.model_id
        ? {
            integration_name: llm.integration_name,
            provider_id: llm.provider_id,
            model_id: llm.model_id,
          }
        : undefined;
      return (
        <NodeModelSelector
          key={node.id}
          withProvider
          providers={definition?.providers?.length ? definition.providers : providers}
          inactiveProviders={inactiveProviders}
          value={selected}
          onChange={(next) => updateField(field, next)}
          disabled={disabled}
          required={spec.required}
        />
      );
    }
    if (spec.input === "criteria_list") {
      return <CriteriaEditor value={Array.isArray(value) ? value as Criterion[] : []} onChange={(next) => updateField(field, next)} disabled={disabled} />;
    }
    if (spec.input === "key_value") {
      return <KeyValueEditor value={value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {}} onChange={(next) => updateField(field, next)} outputs={availableOutputs} disabled={disabled} label={label} />;
    }
    if (spec.input === "workflow_picker") {
      const workflowOptions = new Map([
        ...(workflows.data?.workflows || []).map((item) => [item.id, item] as const),
        ...socketWorkflows.map((item) => [item.id, item] as const),
      ]);
      const deployed = Array.from(workflowOptions.values()).filter((item) => item.live_deployment_id && item.id !== workflowId);
      return (
        <Select value={typeof value === "string" && value ? value : undefined} onValueChange={(next) => updateField(field, next)} disabled={disabled || workflows.isLoading}>
          <SelectTrigger id={`${node.id}-${field}`} className="h-9 text-xs"><SelectValue placeholder={workflows.isLoading ? "Loading workflows…" : "Select deployed workflow"} /></SelectTrigger>
          <SelectContent>{deployed.map((item) => <SelectItem key={item.id} value={item.id}>{item.name}</SelectItem>)}</SelectContent>
        </Select>
      );
    }
    if (spec.input === "timezone") {
      return <TimezoneSelector value={typeof value === "string" ? value : "UTC"} onChange={(next) => updateField(field, next)} disabled={disabled} />;
    }
    if (spec.input === "toggle") {
      return (
        <div className="flex min-h-8 items-center justify-between gap-3 rounded-lg border border-(--field-border) bg-(--field-section-bg) px-3 py-2">
          <span className="text-xs text-foreground">{label}</span>
          <Switch id={`${node.id}-${field}`} checked={value === true} onCheckedChange={(next) => updateField(field, next)} disabled={disabled} />
        </div>
      );
    }
    if (spec.input === "multi_select") {
      const selected = Array.isArray(value) ? value.map(String) : [];
      return (
        <div className="space-y-2 rounded-lg border border-(--field-border) bg-(--field-section-bg) p-2.5">
          {(spec.options || []).map((option) => (
            <label key={option} className="flex items-center gap-2 text-xs text-foreground">
              <Checkbox checked={selected.includes(option)} onCheckedChange={(checked) => updateField(field, checked ? [...selected, option] : selected.filter((item) => item !== option))} disabled={disabled} />
              {option}
            </label>
          ))}
        </div>
      );
    }
    if (spec.input === "select") {
      const options = optionsFor(field, spec);
      const helper = selectedHelper(field, spec);
      return (
        <div className="space-y-1.5">
          <Select value={value === null || value === undefined ? undefined : String(value)} onValueChange={(next) => updateField(field, next)} disabled={disabled}>
            <SelectTrigger id={`${node.id}-${field}`} className="h-9 text-xs"><SelectValue placeholder={`Select ${label.toLowerCase()}`} /></SelectTrigger>
            <SelectContent>{options.map((option) => <SelectItem key={option.value} value={option.value}>{option.label}</SelectItem>)}</SelectContent>
          </Select>
          {helper?.description && <p className="text-xs leading-relaxed text-muted-foreground">{helper.description}</p>}
        </div>
      );
    }
    if (spec.input === "color") {
      return (
        <div className="flex gap-2">
          <Input id={`${node.id}-${field}`} type="color" value={typeof value === "string" && /^#[0-9a-f]{6}$/i.test(value) ? value : "#fef3c7"} onChange={(event) => updateField(field, event.target.value)} disabled={disabled} className="h-8 w-12 p-1" />
          <Button type="button" variant="outline" size="sm" onClick={() => updateField(field, null)} disabled={disabled || value == null} className="h-8 text-xs">Use default</Button>
        </div>
      );
    }

    const isNumber = spec.value_type === "integer" || spec.value_type === "number";
    if (spec.templatable) {
      return <ReferenceField id={`${node.id}-${field}`} value={asString(value)} onChange={(next) => updateField(field, next)} outputs={availableOutputs} multiline={spec.input === "textarea"} rows={3} disabled={disabled} required={spec.required} />;
    }
    if (spec.input === "textarea") {
      return <Textarea id={`${node.id}-${field}`} value={asString(value)} onChange={(event) => updateField(field, event.target.value)} maxLength={spec.max_length} rows={3} disabled={disabled} required={spec.required} className="text-xs" />;
    }
    return (
      <Input
        id={`${node.id}-${field}`}
        type={isNumber ? "number" : "text"}
        inputMode={spec.value_type === "integer" ? "numeric" : isNumber ? "decimal" : undefined}
        step={spec.value_type === "integer" ? 1 : isNumber ? "any" : undefined}
        min={spec.min}
        max={spec.max}
        maxLength={spec.max_length}
        value={value === null || value === undefined ? "" : String(value)}
        onChange={(event) => updateField(field, isNumber ? (event.target.value === "" ? null : Number(event.target.value)) : event.target.value)}
        disabled={disabled}
        required={spec.required}
        className={cn("h-8 text-xs", isNumber && "font-mono")}
      />
    );
  };

  if (!definition) {
    return <p className="text-sm text-muted-foreground">Configuration metadata is unavailable for this node type.</p>;
  }

  return (
    <div className="space-y-4">
      <SectionWrapper title="Configuration" defaultOpen>
        <div className="space-y-4">
          {Object.entries(fieldSpecs).filter(([field]) => isFieldVisible(field)).map(([field, spec]) => (
            <div key={field} className="space-y-2">
              {spec.input !== "toggle" && spec.input !== "llm" && (
                <Label htmlFor={`${node.id}-${field}`} className="text-xs text-muted-foreground">
                  {fieldLabel(field)}
                  {spec.required && <span className="text-destructive" aria-hidden="true">*</span>}
                </Label>
              )}
              {renderField(field, spec)}
            </div>
          ))}
        </div>
      </SectionWrapper>

      {definition.constraint_note && (
        <p className="flex items-start gap-2 rounded-lg border border-(--status-info-br) bg-(--status-info-0) p-2.5 text-xs leading-relaxed text-(--status-info-1)">
          <Info size={14} strokeWidth={1.5} className="mt-px shrink-0" />
          {definition.constraint_note}
        </p>
      )}
      {definition.runtime_state_note && (
        <p className="flex items-start gap-2 text-xs leading-relaxed text-muted-foreground"><Info size={14} strokeWidth={1.5} className="mt-px shrink-0" />{definition.runtime_state_note}</p>
      )}
      {definition.secrets_note && nodeType !== "webhook_trigger" && <p className="text-xs leading-relaxed text-muted-foreground">{definition.secrets_note}</p>}
      {definition.grants_callability === false && <p className="text-xs leading-relaxed text-muted-foreground">This trigger does not make a workflow callable by itself. Publish the workflow to issue its API endpoint.</p>}
      {nodeType === "webhook_trigger" && <WebhookRuntimePanel workflowId={workflowId} nodeId={node.id} />}
      {nodeType === "schedule_trigger" && <ScheduleRuntimePanel workflowId={workflowId} nodeId={node.id} />}
    </div>
  );
}
