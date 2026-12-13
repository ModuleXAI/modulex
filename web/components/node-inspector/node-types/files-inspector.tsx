"use client";

import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Braces, Check, Copy } from "lucide-react";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ReferenceField } from "@/components/workflow/reference-field";
import {
  NodeFileSelector,
  NodeFolderSelector,
} from "@/components/workflow/node-file-selector";
import { useBuilderDetails } from "@/hooks/use-builder-details";
import {
  filesFieldLabel,
  filesFieldPlaceholder,
  filesFieldPlan,
  filesOperationDef,
  filesOperations,
  filesReferenceHints,
  filesStaleUrlPeers,
  missingFilesFields,
  nodeDisplayName,
} from "@/lib/workflow/files-node";
import {
  classifyReference,
  scanReferenceMentions,
} from "@/lib/workflow/reference-mentions";
import { statusTextClass } from "@/lib/status-styles";
import { cn } from "@/lib/utils";
import type { FilesConfig } from "@/lib/drafts/types";
import type { NodeInspectorWithGraphProps } from "../inspector-shell";

export interface FilesInspectorProps extends NodeInspectorWithGraphProps {}

const labelClass = "text-sm font-medium text-foreground";

function Hint({ id, children }: { id?: string; children: React.ReactNode }) {
  return (
    <p id={id} role="status" className={cn("flex items-start gap-1.5 text-xs", statusTextClass.warning)}>
      <AlertTriangle size={13} strokeWidth={1.5} className="mt-px shrink-0" aria-hidden="true" />
      <span>{children}</span>
    </p>
  );
}

function FilesInspectorComponent({
  node,
  onUpdate,
  disabled,
  availableOutputs,
  nodes,
}: FilesInspectorProps) {
  const { builderDetails } = useBuilderDetails();
  const nodeData = node.data as Record<string, any>;
  const config = useMemo(
    () => (nodeData?.files_config || {}) as FilesConfig,
    [nodeData?.files_config]
  );

  // Advanced mode on file_id: bind the id to an upstream node's output so a
  // file created earlier in the same run can be read or appended to later.
  const [fileIdBound, setFileIdBound] = useState(
    () => typeof config.file_id === "string" && config.file_id.includes("{{")
  );
  const [copied, setCopied] = useState<string | null>(null);

  const operations = filesOperations(builderDetails);
  const operationDef = filesOperationDef(builderDetails, config.operation);
  const plan = filesFieldPlan(operationDef);

  const updateConfig = useCallback(
    (updates: Partial<FilesConfig>) => {
      onUpdate({ files_config: { ...config, ...updates } });
    },
    [config, onUpdate]
  );

  const missing = useMemo(
    () => missingFilesFields(config, operationDef),
    [config, operationDef]
  );

  const hints = useMemo(
    () => filesReferenceHints(builderDetails, node.id, config.operation),
    [builderDetails, node.id, config.operation]
  );

  const stalePeers = useMemo(
    () => filesStaleUrlPeers(nodes, node.id),
    [nodes, node.id]
  );

  // Engine-wide convention: an unresolved `{{…}}` in a text field is written
  // verbatim rather than erroring. file_id is the one guarded exception.
  // Resolution uses the same classifier the mention overlay tints tokens with,
  // so root (`{{node}}`), spread (`{{...node.path}}`), start-input and
  // loop-state references are recognized exactly as the picker offers them.
  const unresolvedTextFields = useMemo(() => {
    const bag = config as unknown as Record<string, unknown>;
    return plan.fields
      .filter(field => field.name !== "file_id" && field.name !== "folder_id")
      .filter(field => {
        const value = bag[field.name];
        if (typeof value !== "string") return false;
        return scanReferenceMentions(value).some(
          mention => classifyReference(mention.value, availableOutputs) === "unknown"
        );
      })
      .map(field => field.name);
  }, [config, plan.fields, availableOutputs]);

  const missingHintId = `${node.id}-files-missing`;

  // One shared timer: a second copy supersedes the first rather than having the
  // earlier timeout clear the newer confirmation.
  const copiedTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(
    () => () => {
      if (copiedTimerRef.current) clearTimeout(copiedTimerRef.current);
    },
    []
  );

  const copyHint = (hint: string) => {
    navigator.clipboard?.writeText(hint).then(() => {
      setCopied(hint);
      if (copiedTimerRef.current) clearTimeout(copiedTimerRef.current);
      copiedTimerRef.current = setTimeout(() => setCopied(null), 1600);
    }, () => {
      // Clipboard unavailable (permission or insecure context) — no confirmation.
    });
  };

  if (operations.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        File operations are unavailable — this workspace&apos;s builder catalog does not
        list them yet.
      </p>
    );
  }

  const renderField = (name: string, required: boolean) => {
    const label = filesFieldLabel(name);
    const fieldId = `${node.id}-files-${name}`;

    const labelRow = (trailing?: React.ReactNode) => (
      <div className="flex items-center gap-1.5">
        <Label htmlFor={fieldId} className={labelClass}>
          {label}
          {required && (
            <span className="ml-0.5 text-destructive" aria-hidden="true">
              *
            </span>
          )}
          {!required && <span className="ml-1 text-(--peek-muted) font-normal">(optional)</span>}
        </Label>
        <div className="flex-1" />
        {trailing}
      </div>
    );

    if (name === "file_id") {
      const value = typeof config.file_id === "string" ? config.file_id : "";
      return (
        <div key={name} className="space-y-2">
          {labelRow(
            <button
              type="button"
              aria-pressed={fileIdBound}
              aria-label="Bind file to an upstream reference"
              title={
                fileIdBound
                  ? "Pick a file from storage instead"
                  : "Use a file created earlier in this run"
              }
              disabled={disabled}
              onClick={() => setFileIdBound(bound => !bound)}
              className={cn(
                "flex h-5 w-5 shrink-0 items-center justify-center rounded transition-colors duration-fast",
                "disabled:pointer-events-none disabled:opacity-50",
                fileIdBound
                  ? "bg-primary/10 text-primary"
                  : "text-muted-foreground hover:bg-[var(--bg-overlay)] hover:text-foreground focus-visible:bg-[var(--bg-overlay)] focus-visible:text-foreground"
              )}
            >
              <Braces size={14} strokeWidth={1.5} aria-hidden="true" />
            </button>
          )}
          {fileIdBound ? (
            <ReferenceField
              id={fieldId}
              value={value}
              onChange={next => updateConfig({ file_id: next })}
              outputs={availableOutputs}
              disabled={disabled}
              // The backend resolves file_id through reference resolution, not
              // string templating — anything but one pure reference errors.
              singleReference
              required={required}
              placeholder="{{writeNode.id}}"
              aria-label="File reference"
              description="Points at a file created earlier in this run. Unlike the text fields, an unresolved reference here stops the run."
            />
          ) : (
            <NodeFileSelector
              id={fieldId}
              value={config.file_id ?? null}
              onChange={next => updateConfig({ file_id: next })}
              disabled={disabled}
              required={required}
              invalid={missing.includes(name)}
              aria-describedby={missing.length > 0 ? missingHintId : undefined}
            />
          )}
        </div>
      );
    }

    if (name === "folder_id") {
      return (
        <div key={name} className="space-y-2">
          {labelRow()}
          <NodeFolderSelector
            id={fieldId}
            value={config.folder_id ?? null}
            onChange={next => updateConfig({ folder_id: next })}
            disabled={disabled}
          />
        </div>
      );
    }

    // The label is rendered here rather than through ReferenceField's string
    // `label` so the required marker keeps its destructive span.
    const multiline = name === "content";
    const value = (config as unknown as Record<string, unknown>)[name];
    return (
      <div key={name} className="space-y-2">
        {labelRow()}
        <ReferenceField
          id={fieldId}
          value={typeof value === "string" ? value : ""}
          onChange={next => updateConfig({ [name]: next } as Partial<FilesConfig>)}
          outputs={availableOutputs}
          disabled={disabled}
          required={required}
          multiline={multiline}
          rows={multiline ? 6 : undefined}
          variant={multiline ? "composite" : "default"}
          placeholder={filesFieldPlaceholder(name)}
        />
      </div>
    );
  };

  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <Label htmlFor={`${node.id}-files-operation`} className={labelClass}>
          Operation
        </Label>
        <Select
          value={config.operation || undefined}
          onValueChange={next => updateConfig({ operation: next })}
          disabled={disabled}
        >
          <SelectTrigger id={`${node.id}-files-operation`} className="h-9">
            <SelectValue placeholder="Select operation" />
          </SelectTrigger>
          <SelectContent align="start">
            {operations.map(operation => (
              <SelectItem key={operation.value} value={operation.value} className="py-1.5">
                {operation.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {operationDef?.description && (
          <p className="text-xs text-muted-foreground">{operationDef.description}</p>
        )}
      </div>

      {/* Fields are whatever the selected operation declares — this panel never
          decides which ones an operation needs. */}
      {plan.fields.map(field => renderField(field.name, field.required))}

      {missing.length > 0 && (
        <Hint id={missingHintId}>
          {missing.map(filesFieldLabel).join(" and ")}{" "}
          {missing.length === 1 ? "still needs" : "still need"} a value before this node
          can run.
        </Hint>
      )}

      {unresolvedTextFields.length > 0 && (
        <Hint>
          {unresolvedTextFields.map(filesFieldLabel).join(" and ")}{" "}
          {unresolvedTextFields.length === 1 ? "contains" : "contain"} a reference to a
          node that is not connected upstream — it will be written literally.
        </Hint>
      )}

      {stalePeers.length > 0 && (
        <Hint>
          Appending rewrites this file&apos;s storage key, so a URL captured by{" "}
          {stalePeers.map(nodeDisplayName).join(", ")} earlier in the same run stops
          working. Pass the text instead of the URL.
        </Hint>
      )}

      {config.operation === "append" && (
        <p className="text-xs text-muted-foreground">
          Appending reads the whole file first, so a file that grows past 5 MiB can no
          longer be appended to.
        </p>
      )}

      {hints.length > 0 && (
        <div className="space-y-2">
          <Label className={labelClass}>Outputs</Label>
          <div className="space-y-1">
            {hints.map(hint => (
              <button
                key={hint}
                type="button"
                onClick={() => copyHint(hint)}
                title="Copy reference"
                className="surface-trigger flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left"
              >
                <span className="min-w-0 truncate font-mono text-[11px] text-foreground">{hint}</span>
                {copied === hint ? (
                  <Check size={12} strokeWidth={1.5} className="shrink-0 text-primary" aria-hidden="true" />
                ) : (
                  <Copy size={12} strokeWidth={1.5} className="shrink-0 text-muted-foreground" aria-hidden="true" />
                )}
              </button>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">
            A file URL is relative to the API origin — pass it between nodes rather than
            rendering it directly.
          </p>
        </div>
      )}
    </div>
  );
}

export const FilesInspector = memo(FilesInspectorComponent);
