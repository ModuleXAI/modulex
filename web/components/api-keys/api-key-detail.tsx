'use client'

import { useState } from 'react'
import { Building2, Calendar, Clock, ShieldOff, Zap } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { DeleteApiKeyDialog } from './delete-api-key-dialog'
import type { ApiKey } from '@/types/api-keys'
import { statusDotClass, statusTextClass } from '@/lib/status-styles'
import { cn } from '@/lib/utils'

interface ApiKeyDetailProps {
  apiKey: ApiKey
  onRevoked: () => void
  onRequestRevoke?: (apiKey: ApiKey) => void
}

const getStatusInfo = (apiKey: ApiKey) => {
  if (apiKey.revoked_at) {
    return { dot: statusDotClass.error, label: 'Revoked', text: statusTextClass.error }
  }
  if (apiKey.is_expired) {
    return { dot: statusDotClass.warning, label: 'Expired', text: statusTextClass.warning }
  }
  if (apiKey.is_active) {
    return { dot: statusDotClass.success, label: 'Active', text: statusTextClass.success }
  }
  return { dot: 'bg-muted-foreground/50', label: 'Inactive', text: 'text-muted-foreground' }
}

const formatDate = (value: string | null) => {
  if (!value) return '—'
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(value))
}

export function ApiKeyDetail({ apiKey, onRevoked, onRequestRevoke }: ApiKeyDetailProps) {
  const [deleteOpen, setDeleteOpen] = useState(false)
  const status = getStatusInfo(apiKey)

  const rows: {
    icon: React.ReactNode
    label: string
    value: string
    technical?: boolean
  }[] = [
    {
      icon: <Zap size={14} strokeWidth={1.5} />,
      label: 'Rate limit',
      value: `${apiKey.rate_limit_per_minute} req/min`,
      technical: true,
    },
    {
      icon: <Calendar size={14} strokeWidth={1.5} />,
      label: 'Expires',
      value: apiKey.expires_at ? formatDate(apiKey.expires_at) : 'Never',
      technical: Boolean(apiKey.expires_at),
    },
    {
      icon: <Clock size={14} strokeWidth={1.5} />,
      label: 'Last used',
      value: apiKey.last_used_at ? formatDate(apiKey.last_used_at) : 'Never',
      technical: Boolean(apiKey.last_used_at),
    },
    {
      icon: <Calendar size={14} strokeWidth={1.5} />,
      label: 'Created',
      value: formatDate(apiKey.created_at),
      technical: true,
    },
    {
      icon: <Building2 size={14} strokeWidth={1.5} />,
      label: 'Organization',
      value: apiKey.organization_id ? 'Organization scoped' : 'Personal key',
    },
  ]

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div
        data-api-keys-region="body"
        className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto overscroll-contain py-3"
      >
        {/* Status */}
        <div className="flex items-center gap-2">
          <span className={cn('h-2 w-2 rounded-full', status.dot)} />
          <span className={cn('text-xs font-medium', status.text)}>{status.label}</span>
        </div>

        {/* Masked key */}
        <div className="rounded-lg border border-fill-2 bg-card px-3 py-2.5">
          <div className="text-2xs font-medium uppercase tracking-wide text-muted-foreground">
            Key
          </div>
          <code className="mt-1 block text-xs font-mono text-foreground/90 break-all">
            {apiKey.masked_key}
          </code>
        </div>

        {/* Metadata */}
        <div className="divide-y divide-fill-2 rounded-lg border border-fill-2 bg-card">
          {rows.map((row) => (
            <div key={row.label} className="flex items-center gap-3 px-3 py-2.5">
              <span className="text-muted-foreground/50" aria-hidden="true">{row.icon}</span>
              <span className="text-xs text-muted-foreground">{row.label}</span>
              <span
                className={cn(
                  'ml-auto text-right text-xs text-foreground/80',
                  row.technical && 'font-mono tabular-nums'
                )}
              >
                {row.value}
              </span>
            </div>
          ))}
        </div>
      </div>

      <div
        data-api-keys-region="footer"
        className="flex shrink-0 justify-end border-t border-fill-2 pt-3"
      >
        <Button
          variant="outline"
          onClick={() => {
            if (onRequestRevoke) {
              onRequestRevoke(apiKey)
              return
            }
            setDeleteOpen(true)
          }}
          disabled={!!apiKey.revoked_at}
          className="h-8 border-(--status-danger-br) px-3 text-xs text-(--status-danger-1) hover:bg-(--status-danger-0) hover:text-(--status-danger-1)"
        >
          <ShieldOff size={14} strokeWidth={1.5} className="mr-1.5" aria-hidden="true" />
          Revoke key
        </Button>
      </div>

      {onRequestRevoke ? null : (
        <DeleteApiKeyDialog
          open={deleteOpen}
          onOpenChange={setDeleteOpen}
          apiKey={apiKey}
          onSuccess={onRevoked}
        />
      )}
    </div>
  )
}
