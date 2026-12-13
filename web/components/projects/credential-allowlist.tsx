'use client'

import * as React from 'react'
import { ShieldCheck } from 'lucide-react'

import { Checkbox } from '@/components/ui/checkbox'
import { Label } from '@/components/ui/label'
import { useCredentials } from '@/hooks/use-credentials'
import { cn } from '@/lib/utils'
import type { Credential } from '@/types/credentials'

/**
 * Flatten the grouped credentials response into one selectable list.
 *
 * Every organization credential is offered, not a curated "assistant-safe"
 * subset: the backend places no restriction here, and a client-side filter would
 * read as a security boundary while enforcing nothing. The real boundary is this
 * allowlist itself — nothing is granted by default.
 */
export function useOrgCredentialOptions() {
  const { credentials, isLoading } = useCredentials()

  const options = React.useMemo<Credential[]>(() => {
    if (!credentials) return []
    return Object.values(credentials.integrations)
      .flatMap(group => group.credentials ?? [])
      .sort(
        (a, b) =>
          a.integration_name.localeCompare(b.integration_name) ||
          a.display_name.localeCompare(b.display_name)
      )
  }, [credentials])

  return { options, isLoading }
}

export function CredentialAllowlist({
  selectedIds,
  onChange,
  disabled,
}: {
  selectedIds: string[]
  onChange: (next: string[]) => void
  disabled?: boolean
}) {
  const { options, isLoading } = useOrgCredentialOptions()
  const selected = new Set(selectedIds)

  const toggle = (credentialId: string, checked: boolean) => {
    onChange(
      checked ? [...selectedIds, credentialId] : selectedIds.filter(id => id !== credentialId)
    )
  }

  return (
    <div className="space-y-2">
      <div className="flex items-start gap-2 rounded-lg bg-fill-3 p-3">
        <ShieldCheck
          size={14}
          strokeWidth={1.5}
          aria-hidden="true"
          className="mt-0.5 shrink-0 text-(--text-secondary)"
        />
        <p className="text-xs text-(--text-secondary)">
          External users cannot add credentials. This endpoint can use only what you grant here.
          Nothing is available by default.
        </p>
      </div>

      {isLoading ? (
        <p className="px-1 text-xs text-(--text-tier-3)">Loading credentials…</p>
      ) : options.length === 0 ? (
        <p className="px-1 text-xs text-(--text-tier-3)">
          This organization has no credentials yet. Add one under Tools to grant it here.
        </p>
      ) : (
        <div
          className={cn(
            'max-h-56 divide-y divide-fill-2 overflow-y-auto rounded-lg bg-fill-3',
            disabled && 'pointer-events-none'
          )}
        >
          {options.map(credential => {
            const checkboxId = `cred-${credential.credential_id}`
            return (
              <div key={credential.credential_id} className="flex items-center gap-2 px-3 py-2">
                <Checkbox
                  id={checkboxId}
                  checked={selected.has(credential.credential_id)}
                  disabled={disabled}
                  onCheckedChange={checked =>
                    toggle(credential.credential_id, checked === true)
                  }
                />
                <Label htmlFor={checkboxId} className="min-w-0 flex-1 truncate px-0">
                  {credential.display_name}
                </Label>
                <span className="shrink-0 font-mono text-2xs text-(--text-tier-3)">
                  {credential.integration_name}
                </span>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
