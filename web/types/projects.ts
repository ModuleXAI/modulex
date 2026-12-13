// Modified for the self-hosted version of ModuleX.
// Project APIs run on this installation. Callers use their own app's identity.

export type ProjectHosting = 'local' | 'subdomain' | 'custom' | 'unconfigured'

export interface ProjectList {
  items: Project[]
  hosting?: ProjectHosting
}

export type VerifierProvider = 'local' | 'clerk' | 'firebase' | 'auth0' | 'supabase'

export type AudPolicy = 'required' | 'enforce_if_present'

export type VerifierAlgorithm = 'RS256' | 'ES256' | 'HS256'

export type CustomDomainStatus = 'none' | 'pending' | 'verifying' | 'active' | 'failed'

export type EndpointKind = 'workflow' | 'assistant'

export type BindingMode = 'live' | 'pinned'

export interface ProjectVerifier {
  provider: VerifierProvider
  issuer: string
  jwks_uri: string
  audience: string | null
  aud_policy: AudPolicy
  algorithms: VerifierAlgorithm[]
  leeway_seconds: number
}

/** Per-project settings blob. Only `allowed_origins` is UI-owned today. */
export interface ProjectSettings {
  allowed_origins?: string[]
  [key: string]: unknown
}

/**
 * DNS records the customer adds to point their own domain at the project.
 * Server-minted — `txt_value` is the Container App's verification id and cannot
 * be derived client-side.
 */
export interface CustomDomainVerification {
  cname_target: string
  /** "asuid.api" for a subdomain, plain "asuid" at an apex. */
  txt_name: string
  txt_value: string
}

export interface Project {
  id: string
  organization_id: string
  slug: string
  name: string
  description: string | null
  logo_file_id: string | null
  /**
   * Minted unconditionally and tombstoned on delete — non-null even when the
   * environment has no projects apex. `base_url` is the nullable one; do not
   * conflate them.
   */
  subdomain_label: string
  /** No default project domain or active custom hostname is configured. */
  base_url: string | null
  custom_domain: string | null
  custom_domain_status: CustomDomainStatus
  /** null = no domain configured yet. Distinct from `custom_domains_supported`. */
  custom_domain_verification: CustomDomainVerification | null
  /** false = this environment offers no custom domains; hide the section entirely. */
  custom_domains_supported: boolean
  verifier_provider: VerifierProvider
  auth_epoch: number
  version: number
  /** Live endpoints on this project; soft-deleted ones are excluded server-side. */
  endpoint_count: number
  settings: ProjectSettings | null
  created_at: string
  updated_at: string
}

/** The detail route embeds the verifier; the list route does not. */
export interface ProjectDetail extends Project {
  verifier?: ProjectVerifier
}

/**
 * Any JSON value. The resolver substitutes placeholders inside strings at ANY
 * depth, so an object or array is a legitimate pin — `{"filter": {"user":
 * "{external_subject}"}}` resolves. Non-strings pass through untouched.
 */
export type PinnedArgumentValue =
  | string
  | number
  | boolean
  | null
  | PinnedArgumentValue[]
  | { [key: string]: PinnedArgumentValue }

/**
 * Integration name → argument name → pinned value.
 *
 * Keyed by integration, not by credential: the runtime applies a pin to every
 * call into that integration, so two credentials of the same integration share
 * one map.
 */
export type PinnedArguments = Record<string, Record<string, PinnedArgumentValue>>

/**
 * Served by `GET /projects/pinned-argument-placeholders`. The runtime resolver
 * derives its accepted tokens from this same list, so the picker cannot offer
 * something that fails — which is why the copy is read from here rather than
 * written in the form.
 */
export interface PinnedArgumentPlaceholder {
  token: string
  label: string
  description: string
}

/**
 * The assistant's capability envelope.
 *
 * PATCH merges this object key by key (backend `96f7297`): an omitted key is
 * left untouched and a key is removed by sending it as null. The merge is
 * TOP-LEVEL only, so `pinned_arguments` is replaced wholesale whenever it is
 * sent — which is what lets un-ticking a credential drop its pins.
 */
export interface AssistantConfig {
  system_prompt?: string
  knowledge_base_ids?: string[]
  pinned_arguments?: PinnedArguments
  [key: string]: unknown
}

/** One DNS record the customer was asked to publish, and what was actually seen. */
export interface CustomDomainRecordCheck {
  record_type: string
  name: string
  expected: string
  found: string[]
  ok: boolean
  /**
   * The admin's next action, written differently for each way of failing —
   * apex, proxied, CNAME elsewhere, nothing published. Present exactly when `ok`
   * is false, and rendered verbatim: in every failing case the admin is looking
   * at a DNS panel that already looks correct to them, so a generic
   * "verification failed" is the one message that cannot help.
   */
  detail: string | null
}

/**
 * The result of pressing Verify.
 *
 * `ok: false` is NOT a failure state. An admin presses this repeatedly while DNS
 * propagates, and a check that does not pass reports what is missing and leaves
 * the project exactly where it was. `ok: true` moves it to `verifying`, never
 * straight to `active` — binding the hostname and issuing the certificate takes
 * minutes and happens out of band.
 */
export interface CustomDomainCheck {
  domain: string
  is_apex: boolean
  ok: boolean
  custom_domain_status: CustomDomainStatus
  /**
   * `"CNAME"` or null, never anything else. A certificate can only be issued for
   * a name that is a direct CNAME to us, so there is no `"A"` branch to write.
   */
  matched_via: string | null
  records: CustomDomainRecordCheck[]
}

export interface ProjectEndpoint {
  id: string
  project_id: string
  name: string
  kind: EndpointKind
  path: string
  workflow_id: string | null
  binding_mode: BindingMode
  pinned_deployment_id: string | null
  sync_status: string | null
  assistant_config: AssistantConfig | null
  hitl_policy: string | null
  timeout_seconds: number
  is_enabled: boolean
  created_at: string
  updated_at: string
}

export interface JsonSchemaProperty {
  type?: string | string[]
  description?: string
  /**
   * Present exactly when the property is omitted from `required` — either the
   * field declares a default, or a value was captured into the deployment's
   * stored input while testing the workflow. `null`/`false`/`0`/`""` are all
   * valid, so test for the key, not the value.
   */
  default?: unknown
  [key: string]: unknown
}

/** The published request contract: JSON Schema draft 2020-12. */
export interface EndpointRequestSchema {
  type?: string
  properties?: Record<string, JsonSchemaProperty>
  required?: string[]
  additionalProperties?: boolean
}

/**
 * The endpoint's live request contract, from
 * `GET /projects/{id}/endpoints/{eid}/schema`.
 *
 * A route rather than a field on the endpoint row, because the contract is
 * time-varying: a `live`-bound endpoint follows whichever deployment is active,
 * so a redeploy changes it with no edit to the endpoint. It resolves through the
 * runtime's own snapshot, so the preview and the enforced contract cannot drift.
 */
export interface EndpointSchemaResponse {
  /** null on the dry-run route — the binding is a draft, with no endpoint row yet. */
  endpoint_id: string | null
  workflow_id: string
  deployment_id: string
  deployment_name: string
  deployment_version: string
  binding_mode: BindingMode
  /** JSON Schema draft 2020-12, additionalProperties:false. Already narrowed. */
  schema: EndpointRequestSchema
}

export interface ProjectExternalUser {
  id: string
  project_id: string
  subject: string
  /** Empty for Firebase phone and anonymous auth — render a dash, not a blank cell. */
  email: string | null
  display_name: string | null
  first_seen_at: string
  last_seen_at: string
}

export interface ProjectExternalUsersResponse {
  items: ProjectExternalUser[]
  total: number
  limit: number
  offset: number
}

/** Request outcome — NOT an HTTP code. The HTTP mapping is `status_class`. */
export type RequestOutcome =
  | 'succeeded'
  | 'rejected'
  | 'failed'
  | 'timed_out'
  | 'cancelled'
  | 'indeterminate'
  | 'running'

/** `pending` = still in flight (maps to the `running` outcome); it has no HTTP class yet. */
export type StatusClass = '2xx' | '4xx' | '5xx' | 'pending'

/**
 * Request-log row. The backend deliberately stores a body HASH and a byte count,
 * never the bodies themselves (size + PII) — there is nothing to build a body
 * viewer against. Rows are keyed by `request_id`; there is no separate row id.
 */
export interface ProjectRequestLog {
  request_id: string
  created_at: string
  endpoint_id: string | null
  endpoint_name: string | null
  external_user_id: string | null
  external_user_subject: string | null
  status: RequestOutcome
  status_class: StatusClass
  error_code: string | null
  retryable: boolean | null
  duration_ms: number | null
  request_bytes: number | null
  output_bytes: number | null
  request_sha256: string | null
  correlation_id: string | null
}

export interface ProjectLogsResponse {
  items: ProjectRequestLog[]
  total: number
  limit: number
  offset: number
}

export interface ProjectLogsQuery {
  endpoint_id?: string
  /** Coarse class rather than an exact code; `pending` isolates in-flight requests. */
  status_class?: StatusClass
  external_user_id?: string
  /** ISO-8601 instants. */
  since?: string
  until?: string
  /** 1–200, default 50. */
  limit?: number
  offset?: number
}

// ==================== Request payloads ====================

export interface CreateVerifierInput {
  provider: VerifierProvider
  issuer: string
  jwks_uri: string
  audience?: string | null
  aud_policy?: AudPolicy
  algorithms?: VerifierAlgorithm[]
  leeway_seconds?: number
}

export interface CreateProjectInput {
  slug: string
  name: string
  description?: string | null
  logo_file_id?: string | null
  verifier: CreateVerifierInput
  settings?: ProjectSettings
}

export interface UpdateProjectInput {
  name?: string
  description?: string | null
  logo_file_id?: string | null
  /**
   * DELIBERATELY not nullable, unlike the fields above it. The service
   * distinguishes "absent" from "explicitly cleared", and `custom_domain: null`
   * reads as absent — the request returns 200 and changes nothing. Clearing goes
   * through `clear_custom_domain` instead. Widening this to `string | null`
   * would make a silent no-op expressible in one keystroke.
   */
  custom_domain?: string
  /** The only way to remove a domain. See the note on `custom_domain`. */
  clear_custom_domain?: boolean
  settings?: ProjectSettings
}

export type UpdateVerifierInput = Partial<Omit<CreateVerifierInput, 'provider'>>

export interface CreateEndpointInput {
  name: string
  kind: EndpointKind
  workflow_id?: string
  binding_mode?: BindingMode
  pinned_deployment_id?: string | null
  assistant_config?: AssistantConfig
  timeout_seconds?: number
}

export interface UpdateEndpointInput {
  binding_mode?: BindingMode
  pinned_deployment_id?: string | null
  assistant_config?: AssistantConfig
  timeout_seconds?: number
  is_enabled?: boolean
}

export interface EndpointCredential {
  credential_id: string
  integration_name?: string
  display_name?: string
  granted_at?: string
}

/**
 * Service errors arrive as `{"detail": {"code", "message"}}`. handleResponse
 * flattens that to `Error.message`, so call sites that need to branch on the
 * code read it off the parsed detail — see `projectErrorCode`.
 */
export type ProjectErrorCode =
  | 'slug_conflict'
  | 'endpoint_name_conflict'
  | 'credential_not_found'
  | 'credential_already_granted'
  | 'custom_domain_conflict'
  | 'workflow_not_found'
  | 'deployment_not_found'
  | 'invalid_slug'
  | 'invalid_issuer'
  | 'invalid_jwks_uri'
  /** Save-time rejection from the runtime resolver, run with stand-in identities. */
  | 'invalid_pinned_arguments'
