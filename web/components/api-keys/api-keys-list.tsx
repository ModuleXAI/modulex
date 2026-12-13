'use client'

import { useState } from 'react'
import { motion, useReducedMotion } from 'motion/react'
import { Trash2, Clock, Zap, Building2, MoreHorizontal } from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui/tooltip'
import { DeleteApiKeyDialog } from './delete-api-key-dialog'
import type { ApiKey } from '@/types/api-keys'
import { statusDotClass, statusTextClass } from '@/lib/status-styles'
import { cn } from '@/lib/utils'

interface ApiKeysListProps {
  keys: ApiKey[]
  onRefresh: () => void
  onSelectKey?: (apiKey: ApiKey) => void
  onRequestRevoke?: (apiKey: ApiKey) => void
}

export function ApiKeysList({
  keys,
  onRefresh,
  onSelectKey,
  onRequestRevoke,
}: ApiKeysListProps) {
  const reduceMotion = useReducedMotion()
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false)
  const [selectedKey, setSelectedKey] = useState<ApiKey | null>(null)

  const handleDeleteClick = (apiKey: ApiKey) => {
    if (onRequestRevoke) {
      onRequestRevoke(apiKey)
      return
    }
    setSelectedKey(apiKey)
    setDeleteDialogOpen(true)
  }

  const dateFormatter = new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
  })

  const formatDate = (dateString: string) => {
    return dateFormatter.format(new Date(dateString))
  }

  const formatRelativeTime = (dateString: string | null) => {
    if (!dateString) return null
    const date = new Date(dateString)
    const now = new Date()
    const diffMs = now.getTime() - date.getTime()
    const diffMins = Math.floor(diffMs / 60000)
    const diffHours = Math.floor(diffMs / 3600000)
    const diffDays = Math.floor(diffMs / 86400000)

    if (diffMins < 1) return 'Just now'
    if (diffMins < 60) return `${diffMins}m ago`
    if (diffHours < 24) return `${diffHours}h ago`
    if (diffDays < 30) return `${diffDays}d ago`
    return formatDate(dateString)
  }

  const getStatusInfo = (apiKey: ApiKey) => {
    if (apiKey.revoked_at) {
      return { color: statusDotClass.error, label: 'Revoked', textColor: statusTextClass.error }
    }
    if (apiKey.is_expired) {
      return { color: statusDotClass.warning, label: 'Expired', textColor: statusTextClass.warning }
    }
    if (apiKey.is_active) {
      return { color: statusDotClass.success, label: 'Active', textColor: statusTextClass.success }
    }
    return { color: 'bg-muted-foreground/50', label: 'Inactive', textColor: 'text-muted-foreground' }
  }

  return (
    <TooltipProvider delayDuration={300}>
      <div className="flex flex-col gap-2">
        {keys.map((apiKey, index) => {
          const status = getStatusInfo(apiKey)

          return (
            <motion.div
              key={apiKey.id}
              initial={reduceMotion ? false : { opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={
                reduceMotion
                  ? { duration: 0 }
                  : { duration: 0.2, delay: index * 0.03 }
              }
              role={onSelectKey ? 'button' : undefined}
              tabIndex={onSelectKey ? 0 : undefined}
              onClick={onSelectKey ? () => onSelectKey(apiKey) : undefined}
              onKeyDown={
                onSelectKey
                  ? (e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault()
                        onSelectKey(apiKey)
                      }
                    }
                  : undefined
              }
              className={cn(
                'group relative rounded-lg border border-fill-2 bg-card transition-colors duration-150',
                'hover:bg-fill-2',
                onSelectKey &&
                  'cursor-pointer focus-visible:shadow-focus',
                apiKey.revoked_at && 'opacity-60'
              )}
            >
              <div className="px-3 py-2.5 flex items-center gap-3">
                {/* Status dot */}
                <Tooltip>
                  <TooltipTrigger asChild>
                    <div className={cn('w-2 h-2 rounded-full shrink-0', status.color)} />
                  </TooltipTrigger>
                  <TooltipContent side="right" className="text-xs">
                    {status.label}
                  </TooltipContent>
                </Tooltip>

                {/* Main content */}
                <div className="flex-1 min-w-0 flex items-center gap-3">
                  {/* Name and key */}
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-medium truncate">
                        {apiKey.name}
                      </span>
                      <span className="sr-only">Status: {status.label}</span>
                      {apiKey.organization_id && (
                        <Tooltip>
                          <TooltipTrigger asChild>
                            <Building2 size={14} strokeWidth={1.5} className="text-muted-foreground/50 shrink-0" />
                          </TooltipTrigger>
                          <TooltipContent side="top" className="text-xs">
                            Organization scoped
                          </TooltipContent>
                        </Tooltip>
                      )}
                    </div>
                    <div className="flex items-center gap-2 mt-0.5">
                      <code className="text-2xs font-mono text-muted-foreground">
                        {apiKey.masked_key}
                      </code>
                    </div>
                  </div>

                  {/* Metadata */}
                  <div className="hidden sm:flex items-center gap-3 text-xs font-mono text-muted-foreground shrink-0">
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <div className="flex items-center gap-1">
                          <Zap size={14} strokeWidth={1.5} />
                          <span>{apiKey.rate_limit_per_minute}/m</span>
                        </div>
                      </TooltipTrigger>
                      <TooltipContent side="top" className="text-xs">
                        Rate limit: {apiKey.rate_limit_per_minute} requests/min
                      </TooltipContent>
                    </Tooltip>

                    {apiKey.expires_at && (
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <div className="flex items-center gap-1">
                            <Clock size={14} strokeWidth={1.5} />
                            <span>{formatDate(apiKey.expires_at)}</span>
                          </div>
                        </TooltipTrigger>
                        <TooltipContent side="top" className="text-xs font-mono">
                          Expires: {new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(apiKey.expires_at))}
                        </TooltipContent>
                      </Tooltip>
                    )}

                    {apiKey.last_used_at && (
                      <span className="text-muted-foreground/40">
                        Used {formatRelativeTime(apiKey.last_used_at)}
                      </span>
                    )}
                  </div>
                </div>

                {/* Actions */}
                <div className="flex items-center gap-1 shrink-0">
                  {/* Delete button - visible on hover */}
                  {/* More actions dropdown */}
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        aria-label="API key actions"
                        onClick={(e) => e.stopPropagation()}
                        className="h-7 w-7 p-0 text-muted-foreground/50 hover:text-foreground"
                      >
                        <MoreHorizontal size={14} strokeWidth={1.5} aria-hidden="true" />
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end" className="z-[1100] min-w-[120px]">
                      <DropdownMenuItem
                        onClick={(e) => {
                          e.stopPropagation()
                          handleDeleteClick(apiKey)
                        }}
                        disabled={!!apiKey.revoked_at}
                        className="text-xs text-destructive focus:text-destructive"
                      >
                        <Trash2 size={14} strokeWidth={1.5} className="mr-2" aria-hidden />
                        Revoke
                      </DropdownMenuItem>
                    </DropdownMenuContent>
                  </DropdownMenu>
                </div>
              </div>

              {/* Mobile metadata row */}
              <div className="sm:hidden px-3 pb-2 flex items-center gap-3 text-2xs font-mono text-muted-foreground">
                <div className="flex items-center gap-1">
                  <Zap size={14} strokeWidth={1.5} />
                  <span>{apiKey.rate_limit_per_minute}/m</span>
                </div>
                {apiKey.expires_at && (
                  <div className="flex items-center gap-1">
                    <Clock size={14} strokeWidth={1.5} />
                    <span>{formatDate(apiKey.expires_at)}</span>
                  </div>
                )}
                <span className={cn('ml-auto text-xs', status.textColor)}>
                  {status.label}
                </span>
              </div>
            </motion.div>
          )
        })}
      </div>

      {onRequestRevoke ? null : (
        <DeleteApiKeyDialog
          open={deleteDialogOpen}
          onOpenChange={setDeleteDialogOpen}
          apiKey={selectedKey}
          onSuccess={onRefresh}
        />
      )}
    </TooltipProvider>
  )
}
