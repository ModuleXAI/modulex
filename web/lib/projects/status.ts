// Modified for the self-hosted version of ModuleX.
import type { StatusKind } from '@/lib/status-styles'
import type {
  CustomDomainStatus,
  Project,
  ProjectEndpoint,
  ProjectHosting,
  RequestOutcome,
  StatusClass,
} from '@/types/projects'

/**
 * Domain-status → semantic status kind, per the *General status palette* rule:
 * consumers declare a one-line map and index into `lib/status-styles`, never a
 * per-file color map.
 *
 * `verifying` is `processing` rather than `pending`: the provisioning run is
 * in flight, and queued work must not read as dead work.
 */
export const domainStatusKind: Record<CustomDomainStatus, StatusKind> = {
  none: 'archived',
  pending: 'pending',
  verifying: 'processing',
  active: 'success',
  failed: 'error',
}

/** Prose labels — sentence case, not tokens, so they stay in Inter. */
export const domainStatusLabel: Record<CustomDomainStatus, string> = {
  none: 'No custom domain',
  pending: 'Pending',
  verifying: 'Verifying',
  active: 'Active',
  failed: 'Failed',
}

/**
 * Log-row colour comes from the server-computed `status_class`, not from the
 * outcome — `pending` is the fourth value the filter cannot ask for and means
 * the request is still in flight, so it reads as processing, never as dead work.
 */
export const statusClassKind: Record<StatusClass, StatusKind> = {
  '2xx': 'success',
  '4xx': 'warning',
  '5xx': 'error',
  pending: 'processing',
}

/** Outcome tokens rendered as prose — they are labels, not code tokens. */
export const requestOutcomeLabel: Record<RequestOutcome, string> = {
  succeeded: 'Succeeded',
  rejected: 'Rejected',
  failed: 'Failed',
  timed_out: 'Timed out',
  cancelled: 'Cancelled',
  indeterminate: 'Indeterminate',
  running: 'Running',
}

// Configuration describes where the operator intends to serve requests.
// It does not check DNS, certificates or network reachability.
export const hostingHints: Record<ProjectHosting, string> = {
  local: 'Test on this computer using a .localhost address and a local public key. No domain purchase or external sign-in service is required.',
  subdomain: 'Each project gets its own address. Your administrator manages DNS and HTTPS for project subdomains.',
  custom: 'You can prepare endpoints now. To accept requests, connect a custom domain in Settings & Domain and configure HTTPS on your server.',
  unconfigured: 'You can prepare endpoints now. To accept requests, ask your administrator to set PROJECTS_BASE_DOMAIN and configure DNS and HTTPS for its subdomains.',
}

export function projectAddressLabel(project: Pick<Project, 'base_url' | 'custom_domain_status'>) {
  return projectBaseUrl(project) ?? (project.custom_domain_status === 'none'
    ? 'Project address not configured'
    : 'Custom domain not active')
}

export function projectBaseUrl(project: Pick<Project, 'base_url'>): string | null {
  return project.base_url?.trim() || null
}

export function endpointUrl(
  project: Pick<Project, 'base_url'>,
  endpoint: Pick<ProjectEndpoint, 'path'>
): string | null {
  const base = projectBaseUrl(project)
  if (!base) return null
  const normalizedBase = base.replace(/\/+$/, '')
  const path = endpoint.path.startsWith('/') ? endpoint.path : `/${endpoint.path}`
  return `${normalizedBase}${path}`
}

/**
 * The copyable call example from the brief §3 — the contract an external caller
 * must satisfy. The Authorization header carries the END-USER's JWT from the
 * project's own IdP, never a ModuleX token.
 */
export function callExample(
  project: Pick<Project, 'base_url'>,
  endpoint: Pick<ProjectEndpoint, 'path' | 'kind'>,
  bodyPreview?: string
): string {
  const url = endpointUrl(project, endpoint) ?? `https://<your project base URL>${endpoint.path}`
  const body =
    endpoint.kind === 'assistant'
      ? '{ "message": "..." }'
      : (bodyPreview ?? '{ ...fields matching the endpoint schema... }')

  return [
    `POST ${url}`,
    'Authorization: Bearer <user token issued by your app or identity provider>',
    'Content-Type: application/json',
    'Idempotency-Key: <optional>',
    '',
    body,
  ].join('\n')
}
