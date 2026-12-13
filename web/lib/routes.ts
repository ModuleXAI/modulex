/**
 * Canonical top-level product routes (2026-07 URL flatten: the /settings/*
 * sections and /workflow-builder became top-level segments; old paths 308 via
 * next.config.mjs redirects). A future rename should only touch this file,
 * next.config.mjs, and rail-config labels.
 */
export const ROUTES = {
  CANVAS: '/canvas',
  KNOWLEDGE: '/knowledge',
  FILES: '/files',
  PROJECTS: '/projects',
  INTEGRATIONS: '/integrations',
  INTEGRATIONS_CREDENTIALS: '/integrations?view=credentials',
  ANALYTICS: '/analytics',
  LOGS: '/logs',
} as const

export function canvasWorkflowPath(workflowId: string): string {
  return `${ROUTES.CANVAS}/${workflowId}`
}

export function projectPath(projectId: string, tab?: string): string {
  const path = `${ROUTES.PROJECTS}/${projectId}`
  return tab ? `${path}?tab=${tab}` : path
}
