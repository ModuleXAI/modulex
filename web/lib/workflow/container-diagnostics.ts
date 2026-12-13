import type { ValidationError } from "@/hooks/use-workflow-validation";

export const CONTAINER_DIAGNOSTIC_CODES = {
  empty: "container.empty",
  multipleEntries: "container.multiple_entries",
  unknownParent: "container.unknown_parent",
  selfParent: "container.self_parent",
  parentNotContainer: "container.parent_not_container",
  exitInsideBody: "container.exit_inside_body",
  nestingCycle: "container.nesting_cycle",
  breakEdge: "container.break_edge",
  legacyBody: "container.legacy_body",
} as const;

export const TRIGGER_DIAGNOSTIC_CODES = {
  ambiguousEntry: "trigger.ambiguous_entry",
} as const;

export interface WorkflowDiagnostic {
  severity: "error" | "warning";
  code: string;
  message: string;
  node_id?: string | null;
  field?: string | null;
}

function isWorkflowDiagnostic(value: unknown): value is WorkflowDiagnostic {
  if (!value || typeof value !== "object") return false;
  const diagnostic = value as Record<string, unknown>;
  return (
    (diagnostic.severity === "error" || diagnostic.severity === "warning") &&
    typeof diagnostic.code === "string" &&
    typeof diagnostic.message === "string"
  );
}

export function diagnosticsFromPayload(payload: unknown): WorkflowDiagnostic[] {
  if (!payload || typeof payload !== "object") return [];
  const record = payload as Record<string, unknown>;
  const candidates = [record.diagnostics, record.problems, record.warnings]
    .flatMap((value) => Array.isArray(value) ? value : []);
  const seen = new Set<string>();
  return candidates.filter(isWorkflowDiagnostic).filter((diagnostic) => {
    const key = `${diagnostic.code}:${diagnostic.node_id || ""}:${diagnostic.message}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

export function toValidationErrors(diagnostics: WorkflowDiagnostic[]): ValidationError[] {
  return diagnostics.map((diagnostic) => ({
    nodeId: diagnostic.node_id || "__start__",
    nodeName: diagnostic.node_id || "Workflow",
    type: "config",
    message: diagnostic.message,
    action: diagnostic.node_id ? "open_peek" : "focus_node",
    field: diagnostic.field || undefined,
    code: diagnostic.code,
    severity:
      diagnostic.code === CONTAINER_DIAGNOSTIC_CODES.breakEdge ||
      diagnostic.code === CONTAINER_DIAGNOSTIC_CODES.legacyBody
        ? "advice"
        : diagnostic.severity,
  }));
}
