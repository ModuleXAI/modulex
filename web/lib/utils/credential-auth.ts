import type { AuthFieldDefinition } from '@/types/credentials'

/**
 * Credential `auth_data` construction — the single source of truth for turning an
 * integration's auth schema + user input into the `auth_data` object sent to
 * /api/credentials/test-temporary and the credential create endpoints.
 *
 * Contract (see brief-from-modulex/2026-06-01-credential-api-key-auth-data-contract.md):
 * the backend substitutes each value into the integration's test_endpoint using the
 * EXACT field name from `auth_schemas[].setup_environment_variables[].name` (sometimes
 * `api_key`, sometimes prefixed like `ELEVENLABS_API_KEY`). So auth_data MUST be keyed
 * by that name verbatim — never a hardcoded generic `api_key` — and must not contain
 * empty or duplicate keys, or the upstream call 401s.
 */

/**
 * Whether a schema field's value should come from the dedicated secret input
 * (the single "API Key" / "Bearer Token" field) rather than a generic extra-field
 * input. Matches the field by sensitivity or by name (prefixed or not), e.g.
 * `api_key`, `ELEVENLABS_API_KEY`, `bearer_token`.
 */
export function isSecretField(field: AuthFieldDefinition, kind: 'api_key' | 'bearer_token'): boolean {
  if (field.sensitive) return true
  const name = field.name.toLowerCase()
  if (kind === 'api_key') {
    return field.name === 'api_key' || name.includes('api_key') || name.includes('apikey')
  }
  return field.name === 'bearer_token' || name.includes('bearer_token')
}

/**
 * Build `auth_data` STRICTLY from the schema's field names.
 * - key each value by `field.name` VERBATIM (prefixed or not),
 * - never inject a hardcoded/generic key,
 * - include a field only if it resolves to a non-empty (trimmed) value — no empty/duplicate keys,
 * - `headers` is excluded here (it is JSON-encoded separately by the caller).
 *
 * `getValue(field)` returns the user-entered value for that field's `name`.
 */
export function buildAuthDataFromSchema(
  fields: AuthFieldDefinition[],
  getValue: (field: AuthFieldDefinition) => string | undefined
): Record<string, string> {
  const authData: Record<string, string> = {}
  for (const field of fields) {
    if (field.name === 'headers') continue
    const value = (getValue(field) ?? '').trim()
    if (value !== '') authData[field.name] = value
  }
  return authData
}

/**
 * Required fields (`required !== false`) that are still empty, plus any field whose
 * non-empty value fails its `validation_regex`. Used to gate Test/Save. `headers` is
 * not gated here (managed by its own key/value editor).
 */
export function getInvalidAuthFields(
  fields: AuthFieldDefinition[],
  getValue: (field: AuthFieldDefinition) => string | undefined
): AuthFieldDefinition[] {
  return fields.filter((field) => {
    if (field.name === 'headers') return false
    const value = (getValue(field) ?? '').trim()
    const required = field.required !== false
    if (required && value === '') return true
    if (value !== '' && field.validation_regex) {
      try {
        if (!new RegExp(field.validation_regex).test(value)) return true
      } catch {
        // Malformed regex from the schema — don't block the user on it.
      }
    }
    return false
  })
}
