'use client'

import * as React from 'react'
import { Plus, X } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
} from '@/components/ui/select'
import {
  createPinnedArgumentRow,
  isCustomValue,
  isStructuredPin,
  siblingNamesOf,
  validatePinnedName,
  validatePinnedValue,
  type GrantedIntegration,
  type PinnedArgumentDraft,
  type PinnedArgumentRow,
  type PinnedArgumentRowError,
} from '@/lib/projects/pinned-arguments'
import type { PinnedArgumentPlaceholder } from '@/types/projects'

/** Sentinel for the free-text escape hatch; no real token can collide with it. */
const CUSTOM_VALUE = '__custom__'

export type PlaceholderStatus = 'loading' | 'error' | 'ready'

/**
 * Pinned arguments, one block per granted integration.
 *
 * Blocked by integration rather than by credential row because that is how the
 * data is keyed: two credentials of the same integration share one map, so a
 * per-row editor would render the same pins twice and have to mirror edits
 * between them.
 *
 * The placeholder vocabulary is served, not built in. Until it arrives the
 * editor shows existing pins but refuses edits — offering a picker built on a
 * guess is what reading the list from the server exists to avoid.
 */
export function PinnedArgumentsEditor({
  integrations,
  placeholders,
  placeholderStatus,
  draft,
  onChange,
  errors,
  onErrorsChange,
  disabled,
}: {
  integrations: GrantedIntegration[]
  placeholders: PinnedArgumentPlaceholder[]
  placeholderStatus: PlaceholderStatus
  draft: PinnedArgumentDraft
  onChange: (next: PinnedArgumentDraft) => void
  errors: Record<string, PinnedArgumentRowError>
  onErrorsChange: (next: Record<string, PinnedArgumentRowError>) => void
  disabled?: boolean
}) {
  const tokens = React.useMemo(
    () => placeholders.map(placeholder => placeholder.token),
    [placeholders]
  )
  const locked = disabled || placeholderStatus !== 'ready'

  const setRows = (integration: string, rows: PinnedArgumentRow[]) => {
    onChange({ ...draft, [integration]: rows })
  }

  const clearError = (rowId: string) => {
    if (!errors[rowId]) return
    const next = { ...errors }
    delete next[rowId]
    onErrorsChange(next)
  }

  const patchRow = (
    integration: string,
    rowId: string,
    patch: Partial<PinnedArgumentRow>
  ) => {
    setRows(
      integration,
      (draft[integration] ?? []).map(row => (row.id === rowId ? { ...row, ...patch } : row))
    )
    clearError(rowId)
  }

  /**
   * Blur reports only the field that was left, so tabbing out of a freshly
   * typed name does not immediately accuse the still-empty value beside it.
   */
  const validateField = (integration: string, rowId: string, field: 'name' | 'value') => {
    const rows = draft[integration] ?? []
    const row = rows.find(item => item.id === rowId)
    if (!row || (!row.name.trim() && !row.value.trim())) return

    const message =
      field === 'name'
        ? validatePinnedName(row.name, siblingNamesOf(rows))
        : validatePinnedValue(row.value, tokens)
    if (message) onErrorsChange({ ...errors, [rowId]: { ...errors[rowId], [field]: message } })
  }

  if (integrations.length === 0) {
    return (
      <p className="px-1 text-xs text-(--text-tier-3)">
        Grant a credential above to scope it to the caller.
      </p>
    )
  }

  return (
    <div className="space-y-2">
      {placeholderStatus !== 'ready' && (
        <p className="px-1 text-xs text-(--text-tier-3)">
          {placeholderStatus === 'loading'
            ? 'Loading the available placeholders…'
            : 'The available placeholders could not be loaded, so pins cannot be edited right now. Existing pins are kept as they are.'}
        </p>
      )}

      {integrations.map(integration => {
        const rows = draft[integration.name] ?? []
        return (
          <div key={integration.name} className="space-y-2 rounded-lg border border-fill-2 p-3">
            <div className="flex items-baseline gap-2">
              <span className="min-w-0 flex-1 truncate text-xs text-(--text-secondary)">
                {integration.credentials.join(', ')}
              </span>
              <span className="shrink-0 font-mono text-2xs text-(--text-tier-3)">
                {integration.name}
              </span>
            </div>

            {rows.length > 0 && (
              <ul className="space-y-2">
                {rows.map(row => {
                  const error = errors[row.id]
                  const nameErrorId = error?.name ? `${row.id}-name-error` : undefined
                  const valueErrorId = error?.value ? `${row.id}-value-error` : undefined
                  const structured = isStructuredPin(row)
                  return (
                    // The remove button sits in its own column so the custom
                    // value input below can align to the picker above it
                    // rather than running under the button.
                    <li key={row.id} className="flex items-start gap-2">
                      <div className="min-w-0 flex-1 space-y-1.5">
                        <div className="flex items-center gap-2">
                          <Input
                            value={row.name}
                            onChange={event =>
                              patchRow(integration.name, row.id, { name: event.target.value })
                            }
                            onBlur={() => validateField(integration.name, row.id, 'name')}
                            placeholder="customer_ref"
                            aria-label={`Argument name on ${integration.name}`}
                            aria-invalid={error?.name ? true : undefined}
                            aria-describedby={nameErrorId}
                            className="min-w-0 flex-1 font-mono"
                            autoComplete="off"
                            spellCheck={false}
                            readOnly={structured}
                            disabled={locked || structured}
                          />

                          {structured ? (
                            <div
                              className="flex h-8 min-w-0 flex-1 items-center rounded-lg border border-fill-3 bg-fill-3 px-2"
                              title={row.value}
                            >
                              <span className="truncate font-mono text-xs text-(--text-tier-3)">
                                {row.value}
                              </span>
                            </div>
                          ) : (
                            <Select
                              value={isCustomValue(row, tokens) ? CUSTOM_VALUE : row.value}
                              onValueChange={next =>
                                patchRow(
                                  integration.name,
                                  row.id,
                                  // Switching to custom keeps whatever is there,
                                  // so a picked token can be extended into
                                  // "idp:{token}".
                                  next === CUSTOM_VALUE
                                    ? { custom: true }
                                    : { custom: false, value: next }
                                )
                              }
                              disabled={locked}
                            >
                              <SelectTrigger
                                aria-label={`Pinned value on ${integration.name}`}
                                aria-invalid={error?.value ? true : undefined}
                                aria-describedby={valueErrorId}
                                className="min-w-0 flex-1"
                              >
                                <PinnedValueLabel
                                  row={row}
                                  placeholders={placeholders}
                                  tokens={tokens}
                                />
                              </SelectTrigger>
                              <SelectContent className="max-w-[min(20rem,calc(100vw-3rem))]">
                                {placeholders.map(placeholder => (
                                  <SelectItem
                                    key={placeholder.token}
                                    value={placeholder.token}
                                    className="items-start"
                                  >
                                    <span className="block">{placeholder.label}</span>
                                    <span className="mt-0.5 block text-xs text-(--text-tier-3)">
                                      {placeholder.description}
                                    </span>
                                  </SelectItem>
                                ))}
                                <SelectItem value={CUSTOM_VALUE}>Custom value</SelectItem>
                              </SelectContent>
                            </Select>
                          )}
                        </div>

                        {!structured && isCustomValue(row, tokens) && (
                          <Input
                            value={row.value}
                            onChange={event =>
                              patchRow(integration.name, row.id, { value: event.target.value })
                            }
                            onBlur={() => validateField(integration.name, row.id, 'value')}
                            placeholder="eu"
                            aria-label={`Custom value for ${row.name.trim() || 'argument'}`}
                            aria-invalid={error?.value ? true : undefined}
                            aria-describedby={valueErrorId}
                            className="font-mono"
                            autoComplete="off"
                            spellCheck={false}
                            disabled={locked}
                          />
                        )}

                        {error?.name && (
                          <p id={nameErrorId} className="px-1 text-xs text-destructive">
                            {error.name}
                          </p>
                        )}
                        {error?.value && (
                          <p id={valueErrorId} className="px-1 text-xs text-destructive">
                            {error.value}
                          </p>
                        )}
                      </div>

                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        className="shrink-0"
                        aria-label={`Remove ${row.name.trim() || 'argument'} from ${integration.name}`}
                        disabled={locked}
                        onClick={() => {
                          setRows(
                            integration.name,
                            rows.filter(item => item.id !== row.id)
                          )
                          clearError(row.id)
                        }}
                      >
                        <X size={14} strokeWidth={1.5} aria-hidden="true" />
                      </Button>
                    </li>
                  )
                })}
              </ul>
            )}

            {rows.some(isStructuredPin) && (
              <p className="px-1 text-xs text-(--text-tier-3)">
                A pin holding an object or a list is set through the API and shown here as stored.
                Remove it here, or change it where it was set.
              </p>
            )}

            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={locked}
              onClick={() => setRows(integration.name, [...rows, createPinnedArgumentRow()])}
            >
              <Plus size={14} strokeWidth={2} aria-hidden="true" />
              Add argument
            </Button>
          </div>
        )
      })}
    </div>
  )
}

/**
 * Trigger content is rendered directly rather than through `SelectValue`, which
 * would echo the two-line item body into a one-line trigger.
 *
 * A picked placeholder shows its TOKEN, not its label: the served labels are
 * sentence-length ("The end-user's ID from your identity provider") and truncate
 * to nothing useful at this width, while the token is short, exact, and is what
 * the endpoint actually stores. The plain-language naming still does its work in
 * the dropdown, where the choice is made; the full label rides the tooltip.
 */
function PinnedValueLabel({
  row,
  placeholders,
  tokens,
}: {
  row: PinnedArgumentRow
  placeholders: PinnedArgumentPlaceholder[]
  tokens: string[]
}) {
  if (isCustomValue(row, tokens)) return <span>Custom value</span>
  const picked = placeholders.find(placeholder => placeholder.token === row.value)
  if (picked) {
    return (
      <span className="font-mono text-xs" title={picked.label}>
        {picked.token}
      </span>
    )
  }
  return <span className="text-(--text-tier-3)">Select a value</span>
}
