'use client'

import { ApiKeyDetail } from '@/components/api-keys/api-key-detail'
import { ApiKeysList } from '@/components/api-keys/api-keys-list'
import { CreateApiKeyForm } from '@/components/api-keys/create-api-key-form'
import { InlineSettingsSurface } from '@/components/settings/inline-settings-surface'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  standardDialogContentClassName,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { QueryErrorState } from '@/components/ui/query-error-state'
import { Skeleton } from '@/components/ui/skeleton'
import {
  useApiKeysQuery,
  useInvalidateApiKeys,
  useRevokeApiKey,
} from '@/hooks/use-api-keys-query'
import { cn } from '@/lib/utils'
import type { ApiKey, CreateApiKeyResponse } from '@/types/api-keys'
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  Copy,
  KeyRound,
  Loader2,
  Plus,
  Search,
} from 'lucide-react'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'

interface ApiKeysDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
}

interface ApiKeysContentProps {
  active: boolean
}

type View = 'list' | 'create' | 'detail' | 'created' | 'revoke'

const panelVariants = {
  enter: (direction: number) => ({ x: direction > 0 ? '100%' : '-100%', opacity: 0 }),
  center: { x: 0, opacity: 1 },
  exit: (direction: number) => ({ x: direction > 0 ? '-100%' : '100%', opacity: 0 }),
}

const panelTransition = { duration: 0.22, ease: [0.6, 0.6, 0, 1] as const }

export function ApiKeysContent({ active }: ApiKeysContentProps) {
  const reduceMotion = useReducedMotion()
  const { data, isLoading, isError, error, refetch } = useApiKeysQuery({ enabled: active })
  const invalidateApiKeys = useInvalidateApiKeys()
  const keys = useMemo(() => data?.keys ?? [], [data])
  const keyLimits = { total: data?.total ?? 0, max: data?.max_keys ?? 10 }
  const errorMessage = isError
    ? error instanceof Error
      ? error.message
      : 'Failed to load API keys'
    : null

  const [searchQuery, setSearchQuery] = useState('')
  const [view, setView] = useState<View>('list')
  const [direction, setDirection] = useState(1)
  const [detailKey, setDetailKey] = useState<ApiKey | null>(null)
  const [createdKey, setCreatedKey] = useState<CreateApiKeyResponse | null>(null)
  const [revokeKey, setRevokeKey] = useState<ApiKey | null>(null)
  const [returnView, setReturnView] = useState<'list' | 'detail'>('list')
  const [focusListOnMount, setFocusListOnMount] = useState(false)

  const goTo = (nextView: View, nextDirection = 1) => {
    setDirection(nextDirection)
    setView(nextView)
  }

  const goList = () => {
    setDetailKey(null)
    setRevokeKey(null)
    setFocusListOnMount(true)
    goTo('list', -1)
  }

  const goDetail = (apiKey: ApiKey) => {
    setDetailKey(apiKey)
    goTo('detail')
  }

  const requestRevoke = (apiKey: ApiKey) => {
    setReturnView(view === 'detail' ? 'detail' : 'list')
    setRevokeKey(apiKey)
    goTo('revoke')
  }

  const cancelRevoke = () => {
    setRevokeKey(null)
    if (returnView === 'list') setFocusListOnMount(true)
    goTo(returnView, -1)
  }

  const handleCreateSuccess = (response: CreateApiKeyResponse) => {
    setCreatedKey(response)
    invalidateApiKeys()
    goTo('created')
  }

  const handleRevoked = () => {
    goList()
  }

  const filteredKeys = useMemo(() => {
    if (!searchQuery.trim()) return keys
    const query = searchQuery.toLowerCase()
    return keys.filter(
      key =>
        key.name.toLowerCase().includes(query) ||
        key.masked_key.toLowerCase().includes(query)
    )
  }, [keys, searchQuery])

  const activeKeys = keys.filter(key => key.is_active && !key.revoked_at)
  const viewTransition = reduceMotion ? { duration: 0 } : panelTransition

  return (
    <div className="relative flex min-h-0 flex-1 overflow-hidden">
      <AnimatePresence initial={false} custom={direction}>
        {view === 'list' ? (
          <motion.div
            key="list"
            custom={direction}
            variants={panelVariants}
            initial="enter"
            animate="center"
            exit="exit"
            transition={viewTransition}
            className="absolute inset-0 flex flex-col"
          >
            <div
              data-api-keys-region="toolbar"
              className="flex shrink-0 flex-col gap-3 border-b border-fill-2 pb-3"
            >
              <div className="flex items-center justify-between gap-3">
                <p className="text-xs text-(--text-secondary)">
                  {isLoading
                    ? '— active · — of — total'
                    : `${activeKeys.length} active · ${keyLimits.total} of ${keyLimits.max} total`}
                </p>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => goTo('create')}
                  autoFocus={focusListOnMount}
                  disabled={keyLimits.total >= keyLimits.max}
                  className="h-8 shrink-0 px-3 text-xs [&_svg]:size-3.5"
                >
                  <Plus size={14} strokeWidth={2} aria-hidden />
                  New key
                </Button>
              </div>
              {!isLoading && !errorMessage && keys.length > 0 ? (
                <div className="relative">
                  <Search
                    size={14}
                    strokeWidth={1.5}
                    className="absolute left-3 top-1/2 -translate-y-1/2 text-(--text-tier-3)"
                    aria-hidden
                  />
                  <Input
                    type="search"
                    name="apiKeySearch"
                    autoComplete="off"
                    spellCheck={false}
                    aria-label="Search API keys"
                    placeholder="Search keys…"
                    value={searchQuery}
                    onChange={event => setSearchQuery(event.target.value)}
                    className="h-8 pl-9 text-xs"
                  />
                </div>
              ) : null}
            </div>

            <div
              data-api-keys-region="body"
              className="flex min-h-0 flex-1 flex-col overflow-y-auto overscroll-contain pt-3"
            >
              {isLoading ? (
                <div
                  role="status"
                  aria-label="Loading API keys"
                  className="flex flex-col gap-2"
                >
                  <span className="sr-only">Loading API keys…</span>
                  {Array.from({ length: 3 }, (_, index) => (
                    <div key={index} className="rounded-lg border border-fill-2 bg-card p-3">
                      <div className="flex items-center gap-3">
                        <Skeleton className="size-2 rounded-full" />
                        <div className="flex flex-1 flex-col gap-2">
                          <Skeleton className="h-3.5 w-32" />
                          <Skeleton className="h-3 w-48" />
                        </div>
                        <Skeleton className="size-7 rounded" />
                      </div>
                    </div>
                  ))}
                </div>
              ) : errorMessage ? (
                <QueryErrorState
                  title="Failed to load API keys"
                  description={errorMessage}
                  onRetry={() => refetch()}
                />
              ) : keys.length === 0 ? (
                <EmptyState
                  icon={KeyRound}
                  title="No API keys yet"
                  description="Create an API key to start making programmatic requests"
                  action={
                    <Button onClick={() => goTo('create')} className="h-8 text-xs [&_svg]:size-3.5">
                      <Plus size={14} strokeWidth={2} aria-hidden />
                      Create your first key
                    </Button>
                  }
                  className="min-h-0 flex-1 justify-center bg-card p-6"
                />
              ) : filteredKeys.length === 0 ? (
                <EmptyState
                  icon={Search}
                  title="No matching keys"
                  description={`No keys match “${searchQuery}”`}
                  className="bg-card p-6"
                />
              ) : (
                <ApiKeysList
                  keys={filteredKeys}
                  onRefresh={invalidateApiKeys}
                  onSelectKey={goDetail}
                  onRequestRevoke={requestRevoke}
                />
              )}
            </div>
          </motion.div>
        ) : null}

        {view === 'create' ? (
          <motion.div
            key="create"
            custom={direction}
            variants={panelVariants}
            initial="enter"
            animate="center"
            exit="exit"
            transition={viewTransition}
            className="absolute inset-0 flex flex-col"
          >
            <DetailHeader title="Create API key" onBack={goList} focusOnMount={false} />
            <CreateApiKeyForm onSuccess={handleCreateSuccess} onCancel={goList} cancelLabel="Back" />
          </motion.div>
        ) : null}

        {view === 'detail' && detailKey ? (
          <motion.div
            key="detail"
            custom={direction}
            variants={panelVariants}
            initial="enter"
            animate="center"
            exit="exit"
            transition={viewTransition}
            className="absolute inset-0 flex flex-col"
          >
            <DetailHeader title={detailKey.name} onBack={goList} />
            <ApiKeyDetail
              apiKey={detailKey}
              onRevoked={handleRevoked}
              onRequestRevoke={requestRevoke}
            />
          </motion.div>
        ) : null}

        {view === 'created' && createdKey ? (
          <motion.div
            key="created"
            custom={direction}
            variants={panelVariants}
            initial="enter"
            animate="center"
            exit="exit"
            transition={viewTransition}
            className="absolute inset-0 flex flex-col"
          >
            <DetailHeader title="API key created" onBack={goList} />
            <CreatedKeyPanel apiKey={createdKey} onDone={goList} />
          </motion.div>
        ) : null}

        {view === 'revoke' && revokeKey ? (
          <motion.div
            key="revoke"
            custom={direction}
            variants={panelVariants}
            initial="enter"
            animate="center"
            exit="exit"
            transition={viewTransition}
            className="absolute inset-0 flex flex-col"
          >
            <DetailHeader title="Revoke API key?" onBack={cancelRevoke} />
            <RevokeKeyPanel apiKey={revokeKey} onCancel={cancelRevoke} onRevoked={handleRevoked} />
          </motion.div>
        ) : null}
      </AnimatePresence>
    </div>
  )
}

export function ApiKeysDialog({ open, onOpenChange }: ApiKeysDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className={standardDialogContentClassName}>
        <DialogTitle className="sr-only">API keys</DialogTitle>
        <DialogDescription className="sr-only">
          Create and manage API keys for programmatic access.
        </DialogDescription>
        <div className="flex min-h-0 flex-1 p-5">
          {open ? <ApiKeysContent active /> : null}
        </div>
      </DialogContent>
    </Dialog>
  )
}

function DetailHeader({
  title,
  onBack,
  focusOnMount = true,
}: {
  title: string
  onBack: () => void
  focusOnMount?: boolean
}) {
  return (
    <div
      data-api-keys-region="toolbar"
      className="flex shrink-0 items-center gap-2 border-b border-fill-2 pb-3"
    >
      <Button
        type="button"
        variant="ghost"
        size="sm"
        onClick={onBack}
        autoFocus={focusOnMount}
        aria-label="Back"
        className="size-7 shrink-0 p-0 text-(--text-secondary) [&_svg]:size-4"
      >
        <ArrowLeft size={16} strokeWidth={1.5} aria-hidden />
      </Button>
      <h3 className="truncate text-sm font-medium">{title}</h3>
    </div>
  )
}

function CreatedKeyPanel({
  apiKey,
  onDone,
}: {
  apiKey: CreateApiKeyResponse
  onDone: () => void
}) {
  const [copied, setCopied] = useState(false)
  const copyTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    return () => {
      if (copyTimeoutRef.current) clearTimeout(copyTimeoutRef.current)
    }
  }, [])

  const copyKey = async () => {
    try {
      await navigator.clipboard.writeText(apiKey.key)
      setCopied(true)
      toast.success('Copied to clipboard')
      if (copyTimeoutRef.current) clearTimeout(copyTimeoutRef.current)
      copyTimeoutRef.current = setTimeout(() => setCopied(false), 2000)
    } catch {
      toast.error('Failed to copy')
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div
        data-api-keys-region="body"
        className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto overscroll-contain py-3"
      >
        <div className="flex items-start gap-2 rounded-md border border-(--status-warning-br) bg-(--status-warning-0) p-3">
          <AlertTriangle
            size={14}
            strokeWidth={1.5}
            className="mt-0.5 shrink-0 text-(--status-warning-1)"
            aria-hidden
          />
          <p className="text-xs text-(--status-warning-1)">
            Store this key securely. You won&apos;t be able to see it again.
          </p>
        </div>
        <div
          role="group"
          aria-label="API key"
          className={cn(
            'rounded-md border border-fill-2 bg-fill-3 p-3 transition-colors',
            copied && 'border-(--status-success-br) bg-(--status-success-0)'
          )}
        >
          <div className="flex items-start justify-between gap-2">
            <code className="ph-no-capture flex-1 select-all break-all font-mono text-xs leading-relaxed">
              {apiKey.key}
            </code>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={copyKey}
              aria-label={copied ? 'Copied' : 'Copy API key'}
              className="size-7 shrink-0 p-0 [&_svg]:size-3.5"
            >
              {copied ? (
                <Check size={14} strokeWidth={1.5} className="text-(--status-success-1)" aria-hidden />
              ) : (
                <Copy size={14} strokeWidth={1.5} aria-hidden />
              )}
            </Button>
          </div>
        </div>
        <dl className="grid gap-2 text-xs sm:grid-cols-3">
          <div>
            <dt className="text-(--text-secondary)">Name</dt>
            <dd className="mt-1 text-(--text-primary)">{apiKey.name}</dd>
          </div>
          <div>
            <dt className="text-(--text-secondary)">Rate limit</dt>
            <dd className="mt-1 font-mono text-(--text-primary)">
              {apiKey.rate_limit_per_minute}/min
            </dd>
          </div>
          {apiKey.expires_at ? (
            <div>
              <dt className="text-(--text-secondary)">Expires</dt>
              <dd className="mt-1 font-mono text-(--text-primary)">
                {new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(
                  new Date(apiKey.expires_at)
                )}
              </dd>
            </div>
          ) : null}
        </dl>
      </div>
      <div
        data-api-keys-region="footer"
        className="flex shrink-0 justify-end border-t border-fill-2 pt-3"
      >
        <Button onClick={onDone} className="h-8 px-4 text-xs">Done</Button>
      </div>
    </div>
  )
}

function RevokeKeyPanel({
  apiKey,
  onCancel,
  onRevoked,
}: {
  apiKey: ApiKey
  onCancel: () => void
  onRevoked: () => void
}) {
  const revokeMutation = useRevokeApiKey()

  const revoke = () => {
    revokeMutation.mutate(apiKey.id, { onSuccess: onRevoked })
  }

  return (
    <InlineSettingsSurface
      onDismiss={onCancel}
      role="alertdialog"
      aria-modal="true"
      aria-label={`Revoke ${apiKey.name}?`}
      className="flex min-h-0 flex-1 flex-col"
    >
      <div
        data-api-keys-region="body"
        className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto overscroll-contain py-3"
      >
        <div className="flex items-start gap-3 rounded-lg border border-(--status-danger-br) bg-(--status-danger-0) p-4">
          <AlertTriangle
            size={16}
            strokeWidth={1.5}
            className="mt-0.5 shrink-0 text-(--status-danger-1)"
            aria-hidden
          />
          <div className="flex flex-col gap-1">
            <p className="text-sm font-medium">Revoke {apiKey.name}?</p>
            <p className="text-xs text-(--text-secondary)">
              This cannot be undone. The key will immediately stop working.
            </p>
            <code className="mt-2 font-mono text-xs text-(--text-primary)">
              {apiKey.masked_key}
            </code>
          </div>
        </div>
      </div>
      <div
        data-api-keys-region="footer"
        className="flex shrink-0 justify-end gap-2 border-t border-fill-2 pt-3"
      >
        <Button
          variant="outline"
          onClick={onCancel}
          disabled={revokeMutation.isPending}
          data-inline-settings-focus
          className="h-8 text-xs"
        >
          Cancel
        </Button>
        <Button variant="destructive" onClick={revoke} disabled={revokeMutation.isPending} className="h-8 text-xs [&_svg]:size-3.5">
          {revokeMutation.isPending ? <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden /> : null}
          Revoke
        </Button>
      </div>
    </InlineSettingsSurface>
  )
}
