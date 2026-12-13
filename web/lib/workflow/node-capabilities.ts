import type { NodeTypeBase } from "@/lib/drafts/types";

export const TRIGGER_NODE_TYPES = new Set([
  "manual_trigger",
  "schedule_trigger",
  "webhook_trigger",
  "api_trigger",
]);

export function isTriggerNodeType(type: unknown): boolean {
  return typeof type === "string" && (TRIGGER_NODE_TYPES.has(type) || type.endsWith("_trigger"));
}

export function isNoteNodeType(type: unknown): boolean {
  return type === "note";
}

export function isResponseNodeType(type: unknown): boolean {
  return type === "response";
}

export function nodeHandles(
  type: unknown,
  definition?: Pick<NodeTypeBase, "category" | "connectable" | "is_entry_point" | "terminal">,
): { target: boolean; source: boolean } {
  if (definition?.connectable === false || isNoteNodeType(type)) {
    return { target: false, source: false };
  }
  if (definition?.is_entry_point || definition?.category === "trigger" || isTriggerNodeType(type)) {
    return { target: false, source: true };
  }
  if (definition?.terminal || isResponseNodeType(type)) {
    return { target: true, source: false };
  }
  return { target: true, source: true };
}

export function executesInWorkflow(type: unknown, definition?: Pick<NodeTypeBase, "executes">): boolean {
  return definition?.executes !== false && !isNoteNodeType(type) && !isTriggerNodeType(type);
}

export function isConnectableNodeType(type: unknown): boolean {
  return !isNoteNodeType(type);
}
