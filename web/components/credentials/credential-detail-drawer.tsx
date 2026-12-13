// Modified for the self-hosted version of ModuleX.
'use client'

import { useState, useEffect } from 'react'
import { formatDistanceToNow, format } from 'date-fns'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Credential, CredentialDetail } from '@/types/credentials'
import { credentialsAPI } from '@/lib/api/credentials'
import { invalidateCredentials } from '@/hooks/use-credentials'
import { cn } from '@/lib/utils'
import { toast } from 'sonner'
import {
  Key,
  Shield,
  AlertTriangle,
  Loader2,
  Star,
  Trash2,
} from 'lucide-react'

// date-fns format() throws "RangeError: Invalid time value" on an unparseable
// date. Backend timestamps are trusted ISO strings, but a malformed/empty value
// would crash the drawer's render — parse once and degrade to an em-dash.
function fmtDate(value: string | null | undefined, pattern: string): string | null {
  if (!value) return null
  const d = new Date(value)
  return isNaN(d.getTime()) ? null : format(d, pattern)
}

function fmtRelative(value: string | null | undefined): string | null {
  if (!value) return null
  const d = new Date(value)
  return isNaN(d.getTime()) ? null : formatDistanceToNow(d, { addSuffix: true })
}

interface CredentialDetailDrawerProps {
  credential: Credential | null
  open: boolean
  onOpenChange: (open: boolean) => void
  onUpdate?: () => void
}

function authTypeLabel(authType: Credential['auth_type']): string {
  switch (authType) {
    case 'oauth2':
      return 'OAuth2'
    case 'api_key':
      return 'API Key'
    case 'bearer_token':
      return 'Bearer Token'
    case 'custom':
      return 'Custom'
    case 'internal':
      return 'Internal'
    default:
      return 'Unknown'
  }
}

export function CredentialDetailDrawer({
  credential,
  open,
  onOpenChange,
  onUpdate,
}: CredentialDetailDrawerProps) {
  const [detail, setDetail] = useState<CredentialDetail | null>(null)
  const [loading, setLoading] = useState(false)
  const [settingDefault, setSettingDefault] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false)

  useEffect(() => {
    if (open && credential) {
      fetchDetails()
    } else {
      setDetail(null)
      setShowDeleteConfirm(false)
    }
  }, [open, credential])

  const fetchDetails = async () => {
    if (!credential) return

    setLoading(true)
    try {
      const detailData = await credentialsAPI.get(credential.credential_id, false)
      setDetail(detailData)
    } catch (error: any) {
      toast.error('Failed to load credential details', {
        description: error?.message || 'An error occurred',
      })
    } finally {
      setLoading(false)
    }
  }

  const handleSetDefault = async () => {
    if (!credential) return

    setSettingDefault(true)
    try {
      await credentialsAPI.setDefault(credential.credential_id)
      toast.success('Credential set as default')
      onUpdate?.()
      fetchDetails()
      // The default change must reach the workflow-side store too (drives the
      // "Use default" credential shown on nodes).
      invalidateCredentials()
    } catch (error: any) {
      toast.error('Failed to set credential as default', {
        description: error?.message || 'An error occurred',
      })
    } finally {
      setSettingDefault(false)
    }
  }

  const handleDelete = async () => {
    if (!credential) return

    setDeleting(true)
    try {
      await credentialsAPI.delete(credential.credential_id, true)
      toast.success('Credential deleted')
      onOpenChange(false)
      onUpdate?.()
      // Keep the global store (read by the workflow builder/inspector) in sync so a
      // deleted credential doesn't linger on nodes until a hard reload.
      invalidateCredentials()
    } catch (error: any) {
      toast.error('Failed to delete credential', {
        description: error?.message || 'An error occurred',
      })
    } finally {
      setDeleting(false)
      setShowDeleteConfirm(false)
    }
  }

  if (!credential) return null

  const isExpired = credential.expires_at ? new Date(credential.expires_at) < new Date() : false
  const showAuthData =
    credential.auth_type !== 'oauth2' &&
    detail?.auth_data_masked

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle className="text-sm font-medium">{credential.display_name}</DialogTitle>
          <DialogDescription className="text-xs">{credential.integration_name}</DialogDescription>
        </DialogHeader>

        <div className="rounded-xl border border-fill-2 bg-card p-4">
          <h3 className="text-sm font-medium mb-3">General Information</h3>
          <div className="space-y-3 text-xs">
            <div className="grid grid-cols-3 gap-2">
              <span className="text-muted-foreground font-mono">Auth Type</span>
              <span className="col-span-2 flex items-center gap-2">
                {credential.auth_type === 'api_key' ? (
                  <Key size={14} strokeWidth={1.5} aria-hidden="true" />
                ) : (
                  <Shield size={14} strokeWidth={1.5} aria-hidden="true" />
                )}
                {authTypeLabel(credential.auth_type)}
              </span>
            </div>

            {showAuthData && (
              <div className="grid grid-cols-3 gap-2">
                <span className="text-muted-foreground font-mono">
                  {credential.auth_type === 'api_key' ? 'API Key' : 'Bearer Token'}
                </span>
                <span className="col-span-2 font-mono break-all">
                  {typeof detail!.auth_data_masked === 'string'
                    ? detail!.auth_data_masked
                    : Object.values(detail!.auth_data_masked!)[0] || '***'}
                </span>
              </div>
            )}

            {loading && !detail && (
              <div className="grid grid-cols-3 gap-2">
                <span className="text-muted-foreground font-mono">Created By</span>
                <Skeleton className="col-span-2 h-4 w-32" />
              </div>
            )}

            {detail?.created_by_email && (
              <div className="grid grid-cols-3 gap-2">
                <span className="text-muted-foreground font-mono">Created By</span>
                <span className="col-span-2 break-all">{detail.created_by_email}</span>
              </div>
            )}

            <div className="grid grid-cols-3 gap-2">
              <span className="text-muted-foreground font-mono">Created</span>
              <span className="col-span-2">
                {fmtDate(credential.created_at, 'PPpp') ?? '—'}
                {fmtRelative(credential.created_at) && (
                  <span className="text-muted-foreground ml-1">
                    ({fmtRelative(credential.created_at)})
                  </span>
                )}
              </span>
            </div>

            {credential.last_used_at && (
              <div className="grid grid-cols-3 gap-2">
                <span className="text-muted-foreground font-mono">Last Used</span>
                <span className="col-span-2">
                  {fmtDate(credential.last_used_at, 'PPpp') ?? '—'}
                  {fmtRelative(credential.last_used_at) && (
                    <span className="text-muted-foreground ml-1">
                      ({fmtRelative(credential.last_used_at)})
                    </span>
                  )}
                </span>
              </div>
            )}

            {credential.expires_at && (
              <div className="grid grid-cols-3 gap-2">
                <span className="text-muted-foreground font-mono">Expires</span>
                <span className={cn('col-span-2', isExpired && 'text-(--status-danger-1)')}>
                  {fmtDate(credential.expires_at, 'PPpp') ?? '—'}
                  <span className="ml-1">
                    ({isExpired ? 'Expired' : (fmtRelative(credential.expires_at) ?? '—')})
                  </span>
                </span>
              </div>
            )}
          </div>
        </div>

        <DialogFooter>
          {showDeleteConfirm ? (
            <div className="flex w-full flex-col gap-3 motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-1 motion-safe:duration-200">
              <div className="flex items-start gap-2">
                <AlertTriangle size={16} strokeWidth={1.5} className="mt-0.5 shrink-0 text-destructive" aria-hidden="true" />
                <p className="text-xs text-muted-foreground">
                  Delete <span className="font-medium text-foreground">{credential.display_name}</span>? This permanently removes it and can&apos;t be undone.
                </p>
              </div>
              <div className="flex justify-end gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => setShowDeleteConfirm(false)}
                  disabled={deleting}
                  className="text-xs"
                >
                  Cancel
                </Button>
                <Button
                  size="sm"
                  variant="destructive"
                  onClick={handleDelete}
                  disabled={deleting}
                  className="text-xs"
                >
                  {deleting ? (
                    <Loader2 size={14} strokeWidth={1.5} className="mr-1.5 motion-safe:animate-spin" aria-hidden="true" />
                  ) : (
                    <Trash2 size={14} strokeWidth={1.5} className="mr-1.5" aria-hidden="true" />
                  )}
                  {deleting ? 'Deleting…' : 'Delete'}
                </Button>
              </div>
            </div>
          ) : (
            <>
              {!credential.is_default && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={handleSetDefault}
                  disabled={settingDefault}
                  className="text-xs sm:mr-auto"
                >
                  {settingDefault ? (
                    <Loader2 size={14} strokeWidth={1.5} className="mr-1.5 motion-safe:animate-spin" aria-hidden="true" />
                  ) : (
                    <Star size={14} strokeWidth={1.5} className="mr-1.5" aria-hidden="true" />
                  )}
                  Make default
                </Button>
              )}
              <Button
                size="sm"
                variant="outline"
                onClick={() => setShowDeleteConfirm(true)}
                className="text-xs border-(--status-danger-br) text-(--status-danger-1) hover:bg-(--status-danger-0)"
              >
                <Trash2 size={14} strokeWidth={1.5} className="mr-1.5" aria-hidden="true" />
                Delete
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
