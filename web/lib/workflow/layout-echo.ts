const pendingLayoutEchoes = new Map<string, number>();
const LAYOUT_ECHO_WINDOW_MS = 30_000;

export function markPendingLayoutEcho(workflowId: string): void {
  pendingLayoutEchoes.set(workflowId, Date.now() + LAYOUT_ECHO_WINDOW_MS);
}

export function clearPendingLayoutEcho(workflowId: string): void {
  pendingLayoutEchoes.delete(workflowId);
}

export function consumePendingLayoutEcho(workflowId: string, source: string): boolean {
  if (source !== "layout") return false;
  const expiresAt = pendingLayoutEchoes.get(workflowId);
  if (!expiresAt || expiresAt < Date.now()) {
    pendingLayoutEchoes.delete(workflowId);
    return false;
  }
  pendingLayoutEchoes.delete(workflowId);
  return true;
}
