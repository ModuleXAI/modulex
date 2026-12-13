import type { AssistantConfig, PinnedArgumentValue, PinnedArguments } from '@/types/projects'

/**
 * Pinned arguments scope an assistant endpoint to whoever is calling it.
 *
 * The endpoint runs on the organization's credential, so by default the
 * assistant reaches every row that credential reaches — "cancel my appointment"
 * and "cancel every appointment" are the same tool call with different
 * arguments, chosen by a model reading a stranger's sentence. A pin binds one
 * argument to the caller's verified identity on every call, and the model
 * cannot override it.
 *
 * The accepted placeholder tokens are NOT defined here: they come from
 * `GET /projects/pinned-argument-placeholders`, which is the same list the
 * runtime resolver derives its own vocabulary from. Every function that needs
 * to judge a token takes it as an argument, so a token added server-side works
 * without a frontend change.
 */

/**
 * One editable pin. The draft is a row list rather than the wire object because
 * a half-typed argument has no name yet, and an object cannot hold two rows
 * keyed the same while the admin is mid-rename.
 */
export interface PinnedArgumentRow {
  id: string
  name: string
  /** Text form. For a structured pin this is a JSON preview and is not edited here. */
  value: string
  /** The admin explicitly chose "Custom value"; otherwise the mode is derived. */
  custom: boolean
  /**
   * The stored value when it was not a plain string, re-emitted verbatim unless
   * the text was edited. Keeps a numeric pin numeric, and keeps an object or
   * array pin intact through an edit of the rows beside it.
   */
  original?: PinnedArgumentValue
}

/** Integration name → its rows. */
export type PinnedArgumentDraft = Record<string, PinnedArgumentRow[]>

export interface PinnedArgumentRowError {
  name?: string
  value?: string
}

export interface GrantedIntegration {
  /** The `pinned_arguments` key, and the slug shown on the credential row. */
  name: string
  /** Display names of the granted credentials this integration covers. */
  credentials: string[]
}

let rowSequence = 0

export function createPinnedArgumentRow(
  fields: Partial<Omit<PinnedArgumentRow, 'id'>> = {}
): PinnedArgumentRow {
  rowSequence += 1
  return { id: `pin-${rowSequence}`, name: '', value: '', custom: false, ...fields }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

/**
 * The stored value is an object, an array or null — shapes no single text input
 * can express, since a placeholder inside one resolves at any depth. Preserved
 * verbatim and rendered read-only: dropping it would silently destroy a pin set
 * through the API, which is the same class of bug as rebuilding a config from
 * only the fields on screen.
 */
export function isStructuredPin(row: PinnedArgumentRow): boolean {
  return typeof row.original === 'object'
}

/** Text shown for a stored value. JSON so an object round-trips byte-identically. */
export function displayPinnedValue(value: PinnedArgumentValue): string {
  return typeof value === 'string' ? value : JSON.stringify(value)
}

/**
 * Whether the row is in free-text mode.
 *
 * Derived rather than stored, because the token list arrives asynchronously: a
 * row read before it loads would be stuck in custom mode forever. `custom` is
 * only ever set to force the mode when the admin picks "Custom value" against a
 * value that would otherwise read as a token.
 */
export function isCustomValue(row: PinnedArgumentRow, tokens: readonly string[]): boolean {
  if (row.custom) return true
  if (isStructuredPin(row)) return false
  return row.value !== '' && !tokens.includes(row.value)
}

/** Seed the form from a stored `assistant_config`. */
export function readPinnedArguments(
  config: AssistantConfig | null | undefined
): PinnedArgumentDraft {
  const stored = config?.pinned_arguments
  if (!isRecord(stored)) return {}

  const draft: PinnedArgumentDraft = {}
  for (const [integration, args] of Object.entries(stored)) {
    if (!isRecord(args)) continue
    const rows = Object.entries(args).map(([name, value]) => {
      const stored = value as PinnedArgumentValue
      return createPinnedArgumentRow({
        name,
        value: displayPinnedValue(stored),
        ...(typeof stored === 'string' ? {} : { original: stored }),
      })
    })
    if (rows.length > 0) draft[integration] = rows
  }
  return draft
}

/**
 * Returns null when the value is a legal pin, otherwise a message naming the fix.
 *
 * Anything brace-shaped that is not one of the served tokens is refused. The
 * backend refuses it too — at save time now, and again at request time — but a
 * typo that got through would travel to the third-party API as the literal text
 * `{external_id}`, where an unrecognised filter value is very often ignored
 * rather than rejected. That turns a scoped query into an unscoped one while
 * still looking like success.
 */
export function validatePinnedValue(value: string, tokens: readonly string[]): string | null {
  const trimmed = value.trim()
  if (!trimmed) return 'Enter a value, or remove this argument'

  // No vocabulary means no judgment to make. Guessing against a stale hardcoded
  // list is exactly what reading the list from the server replaced.
  if (tokens.length === 0) return null

  let remainder = trimmed
  for (const token of tokens) remainder = remainder.split(token).join('')
  if (!remainder.includes('{') && !remainder.includes('}')) return null

  const tokenList = tokens.join(' or ')
  const unknown = remainder.match(/\{[^{}]*\}/)?.[0]
  return unknown
    ? `${unknown} is not a placeholder. Use ${tokenList}, or remove the braces`
    : `Unmatched brace. Use ${tokenList}, or remove the braces`
}

/**
 * `siblingNames` is every trimmed name in the same integration. A duplicate is
 * checked here rather than left to the object build, where the second entry
 * would silently win and the admin would see one of their two pins vanish.
 *
 * Surrounding whitespace is trimmed, not rejected: the backend trims too, and an
 * error about a space the admin cannot see is the worse failure.
 */
export function validatePinnedName(name: string, siblingNames: readonly string[]): string | null {
  const trimmed = name.trim()
  if (!trimmed) return 'Enter an argument name'
  if (siblingNames.filter(sibling => sibling === trimmed).length > 1) {
    return 'This argument is already pinned on this integration'
  }
  return null
}

/**
 * A row with neither a name nor a value is one the admin added and left alone;
 * it is dropped on save, not reported. Half-filled is an error — that one is
 * ambiguous, and guessing either way loses their intent.
 *
 * A structured row is not judged here. It cannot be edited on this surface, so
 * an error on it would be unfixable in the form; the backend validates the
 * merged config on save and reports it as `invalid_pinned_arguments`.
 */
export function validatePinnedArgumentRow(
  row: PinnedArgumentRow,
  siblingNames: readonly string[],
  tokens: readonly string[]
): PinnedArgumentRowError | null {
  if (isStructuredPin(row)) return null
  if (!row.name.trim() && !row.value.trim()) return null

  const name = validatePinnedName(row.name, siblingNames)
  const value = validatePinnedValue(row.value, tokens)
  if (!name && !value) return null
  return { ...(name ? { name } : {}), ...(value ? { value } : {}) }
}

export function siblingNamesOf(rows: readonly PinnedArgumentRow[]): string[] {
  return rows.map(row => row.name.trim()).filter(Boolean)
}

/**
 * Errors for every granted integration, keyed by row id. Rows under an
 * integration whose credential is not granted are skipped: they are dropped
 * from the payload anyway, so blocking Save on them would be unfixable without
 * re-ticking a credential the admin just decided against.
 */
export function validatePinnedArguments(
  draft: PinnedArgumentDraft,
  grantedIntegrations: readonly string[],
  tokens: readonly string[]
): Record<string, PinnedArgumentRowError> {
  const granted = new Set(grantedIntegrations)
  const errors: Record<string, PinnedArgumentRowError> = {}

  for (const [integration, rows] of Object.entries(draft)) {
    if (!granted.has(integration)) continue
    const siblings = siblingNamesOf(rows)
    for (const row of rows) {
      const error = validatePinnedArgumentRow(row, siblings, tokens)
      if (error) errors[row.id] = error
    }
  }
  return errors
}

/**
 * Build the wire object.
 *
 * `grantedIntegrations` MUST be the ticked checkboxes, never the persisted
 * grants. On create the endpoint is POSTed before any grant call lands, so
 * persisted grants would be empty and every pin the admin just typed would be
 * dropped — the feature would not work at all on a new endpoint. See
 * `resolveGrantedIntegrations`, which is the only intended source.
 *
 * Integrations outside that set are dropped: a pin on an integration the
 * endpoint cannot reach is dead configuration, and leaving it behind would make
 * an un-tick look like it did nothing. The backend merges `assistant_config`
 * top-level keys only, so sending the complete map is what makes the drop stick.
 */
export function serializePinnedArguments(
  draft: PinnedArgumentDraft,
  grantedIntegrations: readonly string[]
): PinnedArguments {
  const granted = new Set(grantedIntegrations)
  const output: PinnedArguments = {}

  for (const [integration, rows] of Object.entries(draft)) {
    if (!granted.has(integration)) continue
    const args: Record<string, PinnedArgumentValue> = {}
    for (const row of rows) {
      const name = row.name.trim()
      if (!name) continue

      // An untouched non-string keeps its exact stored value: retyping a number
      // as "10" would change what the integration receives, and re-encoding an
      // object through a text field would not survive at all.
      if (row.original !== undefined && displayPinnedValue(row.original) === row.value) {
        args[name] = row.original
        continue
      }
      const value = row.value.trim()
      if (!value) continue
      args[name] = value
    }
    if (Object.keys(args).length > 0) output[integration] = args
  }
  return output
}

/** The fields of an org credential this module needs. */
export interface CredentialOption {
  credential_id: string
  integration_name: string
  display_name: string
}

/**
 * Collapse the ticked credential ids into the distinct integrations they cover.
 *
 * Pins are keyed by integration while credentials are ticked by id, and one
 * integration can own several credentials. Order follows `credentials`, which
 * the allowlist already sorts by integration name.
 */
export function resolveGrantedIntegrations(
  credentialIds: readonly string[],
  credentials: readonly CredentialOption[]
): GrantedIntegration[] {
  const selected = new Set(credentialIds)
  const byIntegration = new Map<string, string[]>()

  for (const credential of credentials) {
    if (!selected.has(credential.credential_id)) continue
    const names = byIntegration.get(credential.integration_name) ?? []
    names.push(credential.display_name)
    byIntegration.set(credential.integration_name, names)
  }
  return [...byIntegration].map(([name, names]) => ({ name, credentials: names }))
}

/**
 * The whole draft → wire-object composition, in one place the dialog and the
 * tests both call.
 *
 * Previously the dialog composed `resolveGrantedIntegrations` →
 * `.map(name)` → `serializePinnedArguments` itself, and the test restated that
 * composition rather than exercising it. Swapping the ticked ids for the
 * persisted grants — the create-path bug — then passed tsc and every test,
 * including the one written to catch it. Restating a system is not testing it.
 *
 * `tickedCredentialIds` is the CHECKBOX state. On create the endpoint is POSTed
 * before any grant call lands, so the persisted grant list is empty at that
 * moment and passing it here would drop every pin the admin just typed. The
 * call site is now covered by `endpoint-dialog.test.tsx`, which mounts the
 * dialog and fails on that swap rather than trusting this comment.
 */
export function buildPinnedArgumentsPayload({
  draft,
  tickedCredentialIds,
  credentials,
}: {
  draft: PinnedArgumentDraft
  tickedCredentialIds: readonly string[]
  credentials: readonly CredentialOption[]
}): PinnedArguments {
  const granted = resolveGrantedIntegrations(tickedCredentialIds, credentials)
  return serializePinnedArguments(
    draft,
    granted.map(integration => integration.name)
  )
}
