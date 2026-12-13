'use client'

import { McpInlineConfirmation } from '@/components/mcp/mcp-inline-confirmation'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { QueryErrorState } from '@/components/ui/query-error-state'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import {
  invalidateServerCollections,
  useMcpKeysQuery,
  useRevokeMcpKeyMutation,
} from '@/hooks/use-mcp-publishing-query'
import { createMcpKey, rotateMcpKey } from '@/lib/api/mcp-publishing'
import { getMcpKeyViewStatus } from '@/lib/mcp/status'
import { statusBadgeClass } from '@/lib/status-styles'
import { cn } from '@/lib/utils'
import { toOptionalExpiryIso, validateKeyName, validateRateLimit } from '@/lib/mcp/validation'
import type { McpKey, McpServerStatus, OneTimeMcpKey } from '@/types/mcp-publishing'
import { McpApiError } from '@/types/mcp-publishing'
import { useQueryClient } from '@tanstack/react-query'
import { AlertCircle, KeyRound, Plus, RefreshCw, ShieldOff } from 'lucide-react'
import { useState } from 'react'

interface McpServerKeysProps {
  organizationId: string
  serverId: string
  serverStatus: McpServerStatus
  enabled: boolean
  canManage: boolean
  onOneTimeKey: (key: OneTimeMcpKey) => void
  onSecretOperationStart: (organizationId: string) => string
  onSecretOperationEnd: (operationId: string) => void
}

interface KeyFormState {
  name: string
  expiresOn: string
  rateLimit: number
  graceHours: number
}

function defaultKeyExpiryDate() {
  const date = new Date()
  date.setUTCDate(date.getUTCDate() + 90)
  return date.toISOString().slice(0, 10)
}

function maximumKeyExpiryDate() {
  const date = new Date()
  date.setUTCDate(date.getUTCDate() + 364)
  return date.toISOString().slice(0, 10)
}

function emptyKeyForm(): KeyFormState {
  return { name: '', expiresOn: defaultKeyExpiryDate(), rateLimit: 60, graceHours: 24 }
}

function displayDate(value: string | null) {
  if (!value) return '—'
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(value))
}

function displayDateTime(value: string) {
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(new Date(value))
}

function maskedMcpKey(key: McpKey) {
  const format = 'mx_mcp_{key.key_hint}…'
  return format.replace('{key.key_hint}', key.key_hint)
}

export function McpServerKeys({
  organizationId,
  serverId,
  serverStatus,
  enabled,
  canManage,
  onOneTimeKey,
  onSecretOperationStart,
  onSecretOperationEnd,
}: McpServerKeysProps) {
  const query = useMcpKeysQuery({ organizationId, serverId, enabled, canManage })
  const revoke = useRevokeMcpKeyMutation(organizationId, serverId)
  const queryClient = useQueryClient()
  const [mode, setMode] = useState<'closed' | 'create' | 'rotate'>('closed')
  const [selectedKey, setSelectedKey] = useState<McpKey | null>(null)
  const [revokeKey, setRevokeKey] = useState<McpKey | null>(null)
  const [form, setForm] = useState<KeyFormState>(emptyKeyForm)
  const [formError, setFormError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [revokeError, setRevokeError] = useState<string | null>(null)

  if (query.isLoading) return <div role="status" aria-label="Loading MCP keys" className="space-y-2">{[0, 1, 2].map(index => <Skeleton key={index} className="h-24 w-full" />)}</div>
  if (query.error) return <QueryErrorState title="Could not load MCP keys" description={query.error instanceof Error ? query.error.message : null} onRetry={() => query.refetch()} />

  const keys = query.data?.keys ?? []
  const activeCount = keys.filter(key => getMcpKeyViewStatus(key).active).length
  const disabled = serverStatus !== 'active'

  const openCreate = () => {
    setSelectedKey(null)
    setForm(emptyKeyForm())
    setFormError(null)
    setMode('create')
  }

  const openRotate = (key: McpKey) => {
    setSelectedKey(key)
    setForm({ name: `${key.name} rotated`, expiresOn: defaultKeyExpiryDate(), rateLimit: key.rate_limit_per_minute, graceHours: 24 })
    setFormError(null)
    setMode('rotate')
  }

  const submit = async () => {
    const name = validateKeyName(form.name)
    const rateError = validateRateLimit(form.rateLimit)
    const expiry = toOptionalExpiryIso(form.expiresOn)
    if (name.error || rateError || expiry.error) {
      setFormError(name.error ?? rateError ?? expiry.error ?? 'Check the key settings.')
      return
    }
    if (mode === 'rotate' && ![0, 1, 6, 12, 24].includes(form.graceHours)) {
      setFormError('Choose a supported grace period.')
      return
    }

    setFormError(null)
    setIsSubmitting(true)
    const operationId = onSecretOperationStart(organizationId)
    try {
      const key = mode === 'rotate' && selectedKey
        ? await rotateMcpKey(organizationId, serverId, selectedKey.id, {
            name: name.value,
            expires_at: expiry.value,
            rate_limit_per_minute: form.rateLimit,
            grace_hours: form.graceHours,
          })
        : await createMcpKey(organizationId, serverId, {
            name: name.value!,
            expires_at: expiry.value,
            rate_limit_per_minute: form.rateLimit,
          })
      await invalidateServerCollections(queryClient, organizationId, serverId)
      setMode('closed')
      onOneTimeKey(key)
    } catch (error) {
      setFormError(error instanceof McpApiError ? error.message : 'The key could not be created.')
    } finally {
      onSecretOperationEnd(operationId)
      setIsSubmitting(false)
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div><h3 className="text-sm font-medium">Server keys</h3><p className="mt-1 text-xs text-(--text-secondary)">{activeCount} active · {keys.length} total. Plaintext is shown only once.</p></div>
        <Button onClick={openCreate} disabled={disabled}><Plus size={14} strokeWidth={2} aria-hidden />Create key</Button>
      </div>

      {disabled ? <div className="rounded-lg border border-(--status-warning-br) bg-(--status-warning-0) p-3 text-xs text-(--text-secondary)">Reactivate the server before creating or rotating keys.</div> : null}
      {!disabled && activeCount === 0 ? <div className="rounded-lg border border-(--status-info-br) bg-(--status-info-0) p-3 text-xs text-(--text-secondary)">Create a new key before connecting clients. Reactivation does not restore previously revoked keys.</div> : null}
      {revokeError ? <div role="alert" className="rounded-lg border border-(--status-danger-br) bg-(--status-danger-0) p-3 text-xs text-(--status-danger-1)">{revokeError}</div> : null}

      {mode !== 'closed' ? (
        <section className="rounded-lg border border-fill-2 bg-card p-4" aria-labelledby="mcp-key-form-title">
          <h4 id="mcp-key-form-title" className="text-sm font-medium">{mode === 'rotate' ? `Rotate ${selectedKey?.name}` : 'Create server key'}</h4>
          <p className="mt-1 text-[11px] text-(--text-secondary)">{mode === 'rotate' ? 'The old key remains active through the configured grace period.' : 'This key can use every enabled tool on this server.'}</p>
          <div className="mt-4 grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5 sm:col-span-2"><Label htmlFor="mcp-new-key-name">Key name</Label><Input id="mcp-new-key-name" name="mcp-new-key-name" autoComplete="off" value={form.name} onChange={event => setForm(current => ({ ...current, name: event.target.value }))} /></div>
            <div className="space-y-1.5"><Label htmlFor="mcp-new-key-expiry">Expires on <span className="text-(--text-tier-3)">(optional)</span></Label><Input id="mcp-new-key-expiry" name="mcp-new-key-expiry" autoComplete="off" type="date" value={form.expiresOn} max={maximumKeyExpiryDate()} onChange={event => setForm(current => ({ ...current, expiresOn: event.target.value }))} /></div>
            <div className="space-y-1.5"><Label htmlFor="mcp-new-key-rate">Requests per minute</Label><Input id="mcp-new-key-rate" name="mcp-new-key-rate" autoComplete="off" inputMode="numeric" type="number" min={1} max={1000} value={form.rateLimit} onChange={event => setForm(current => ({ ...current, rateLimit: Number(event.target.value) }))} /></div>
            {mode === 'rotate' ? <div className="space-y-1.5 sm:col-span-2"><Label htmlFor="mcp-key-grace">Old key grace period</Label><Select value={String(form.graceHours)} onValueChange={value => setForm(current => ({ ...current, graceHours: Number(value) }))}><SelectTrigger id="mcp-key-grace"><SelectValue /></SelectTrigger><SelectContent>{[0, 1, 6, 12, 24].map(hours => <SelectItem key={hours} value={String(hours)}>{hours === 0 ? 'Immediately' : `${hours} ${hours === 1 ? 'hour' : 'hours'}`}</SelectItem>)}</SelectContent></Select><p className="text-[11px] text-(--text-tier-3)">During a grace period both keys work and consume active-key slots.</p></div> : null}
          </div>
          {formError ? <p role="alert" className="mt-3 flex items-start gap-2 text-xs text-destructive"><AlertCircle size={14} strokeWidth={1.5} className="mt-0.5 shrink-0" aria-hidden />{formError}</p> : null}
          <div className="mt-4 flex justify-end gap-2"><Button variant="outline" onClick={() => setMode('closed')} disabled={isSubmitting}>Cancel</Button><Button onClick={submit} disabled={isSubmitting}>{isSubmitting ? 'Creating…' : mode === 'rotate' ? 'Rotate key' : 'Create key'}</Button></div>
        </section>
      ) : null}

      {keys.length === 0 ? (
        <div className="rounded-lg border border-dashed border-fill-2 p-6 text-center"><KeyRound size={20} strokeWidth={1.5} className="mx-auto text-(--text-tier-3)" aria-hidden /><p className="mt-2 text-xs font-medium">No server keys</p><p className="mt-1 text-[11px] text-(--text-secondary)">Create a key to authenticate an MCP client.</p></div>
      ) : (
        <div className="space-y-2">
          {keys.map(key => {
            const status = getMcpKeyViewStatus(key)
            return (
              <article key={key.id} className="rounded-lg border border-fill-2 bg-card p-3">
                <div className="flex flex-wrap items-start gap-3">
                  <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-fill-2"><KeyRound size={14} strokeWidth={1.5} aria-hidden /></span>
                  <span className="min-w-0 flex-1"><span className="flex flex-wrap items-center gap-2"><span className="text-xs font-medium">{key.name}</span><span className={cn('rounded-full px-1.5 py-0.5 text-2xs font-medium', statusBadgeClass[status.kind])}>{status.label}</span></span><code className="mt-1 block text-[11px] text-(--text-tier-3)">{maskedMcpKey(key)}</code><span className="mt-1 block text-[11px] text-(--text-secondary)">{key.rate_limit_per_minute} requests/minute · Created {displayDate(key.created_at)} · Expires {displayDate(key.expires_at)}</span>{key.scheduled_revocation_at ? <span className="mt-0.5 block text-[11px] text-(--status-warning-1)">Old key scheduled to revoke {displayDateTime(key.scheduled_revocation_at)}</span> : null}</span>
                </div>
                {status.active ? <div className="mt-3 flex flex-wrap gap-2"><Button variant="outline" size="sm" onClick={() => openRotate(key)} disabled={disabled}><RefreshCw size={14} strokeWidth={1.5} aria-hidden />Rotate</Button><Button variant="ghost" size="sm" className="text-destructive" onClick={() => setRevokeKey(key)}><ShieldOff size={14} strokeWidth={1.5} aria-hidden />Revoke</Button></div> : null}
              </article>
            )
          })}
        </div>
      )}

      {revokeKey ? <McpInlineConfirmation title={`Revoke ${revokeKey.name}?`} description={`Clients using ${maskedMcpKey(revokeKey)} will stop working immediately. This cannot be undone.`} confirmLabel="Revoke key" destructive pending={revoke.isPending} onCancel={() => { setRevokeKey(null); setRevokeError(null) }} onConfirm={async () => { setRevokeError(null); try { await revoke.mutateAsync(revokeKey.id); setRevokeKey(null) } catch (error) { setRevokeError(error instanceof McpApiError ? error.message : 'The key could not be revoked.') } }} /> : null}
    </div>
  )
}
