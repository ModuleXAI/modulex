import type { BindingMode, EndpointRequestSchema } from '@/types/projects'

/**
 * Query for the dry-run schema route.
 *
 * `pinned_deployment_id` is dropped unless the mode is `pinned`. Sending both is
 * a 400 (`pinned_deployment_not_allowed`) — and before that guard existed it was
 * worse than an error: the server answered 200 with the LIVE deployment's
 * contract while the admin believed they were previewing the pinned one,
 * detectable only by reading the echoed `deployment_id`.
 */
export function buildSchemaPreviewParams(binding: {
  workflow_id: string
  binding_mode: BindingMode
  pinned_deployment_id?: string | null
}): URLSearchParams {
  const params = new URLSearchParams({
    workflow_id: binding.workflow_id,
    binding_mode: binding.binding_mode,
  })
  if (binding.binding_mode === 'pinned' && binding.pinned_deployment_id) {
    params.set('pinned_deployment_id', binding.pinned_deployment_id)
  }
  return params
}

export interface RequestSchemaField {
  name: string
  type: string
  description?: string
  required: boolean
  /**
   * Whether the property carries a `default`. Separate from `defaultValue`
   * because `null`, `false`, `0` and `""` are all legitimate defaults — a
   * truthiness check on the value would hide four of them.
   */
  hasDefault: boolean
  defaultValue: unknown
}

/**
 * Render the served schema verbatim.
 *
 * No client-side filtering of any kind. The schema route resolves through the
 * runtime's own snapshot with node-output channels already stripped, so the
 * preview and the enforced contract cannot drift — and a filter here would be a
 * security control living in a browser the external caller never loads.
 *
 * `required` is a JSON Schema array; an absent name means the parameter is
 * optional, never that it should be hidden. A property is omitted from
 * `required` precisely when it has a `default` — either declared on the field or
 * captured into the deployment's stored input while testing — so the default is
 * what the caller gets by omitting it, and is worth surfacing alongside.
 */
export function readRequestSchema(schema: EndpointRequestSchema): RequestSchemaField[] {
  const required = new Set(schema.required ?? [])
  return Object.entries(schema.properties ?? {}).map(([name, spec]) => ({
    name,
    type: formatType(spec?.type),
    description: typeof spec?.description === 'string' ? spec.description : undefined,
    required: required.has(name),
    // `'default' in spec` rather than `!== undefined`: JSON cannot express an
    // explicit undefined, so presence of the key is the exact signal.
    hasDefault: !!spec && 'default' in spec,
    defaultValue: spec?.default,
  }))
}

/**
 * Human-readable form of a default value.
 *
 * A plain string renders bare ("defaults to Turkish") because that is how it
 * reads in prose. It gets quoted whenever bare would be ambiguous, which happens
 * two ways:
 *
 *   - Emptiness. "" or " " bare makes "defaults to" trail off into nothing, and
 *     an empty default becomes indistinguishable from a missing one.
 *   - Impersonation. The strings "null", "0", "true", "[]" and '{"a":1}' would
 *     each render identically to the non-string value they look like, so the
 *     admin could not tell which one the endpoint actually substitutes.
 *
 * Impersonation is caught by round-tripping through JSON.parse: anything that
 * parses is a value some other type could also produce, and anything that throws
 * — "Turkish", "en-US", "NULL" — is unambiguously a string and stays bare.
 */
export function formatDefault(value: unknown): string {
  if (typeof value === 'string') {
    const ambiguous =
      value.length === 0 || value.trim() !== value || parsesAsJson(value)
    return ambiguous ? JSON.stringify(value) : value
  }
  return JSON.stringify(value) ?? String(value)
}

function parsesAsJson(value: string): boolean {
  try {
    JSON.parse(value)
    return true
  } catch {
    return false
  }
}

/**
 * JSON body preview for the copyable call example. A property's own default is
 * a better placeholder than a synthetic one — it is what the endpoint actually
 * uses when the field is omitted, so the example stays runnable.
 */
export function requestSchemaExample(schema: RequestSchemaField[]): string {
  if (schema.length === 0) return '{}'
  const body = schema.reduce<Record<string, unknown>>((acc, field) => {
    acc[field.name] = field.hasDefault ? field.defaultValue : placeholderFor(field.type)
    return acc
  }, {})
  return JSON.stringify(body, null, 2)
}

function formatType(type: string | string[] | undefined): string {
  if (Array.isArray(type)) return type.join(' | ')
  return type ?? 'string'
}

function placeholderFor(type: string): unknown {
  switch (type) {
    case 'integer':
    case 'number':
      return 0
    case 'boolean':
      return false
    case 'array':
      return []
    case 'object':
      return {}
    default:
      return '...'
  }
}
