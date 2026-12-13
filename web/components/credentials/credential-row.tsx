// Modified for the self-hosted version of ModuleX.
'use client'

import { useState } from 'react'
import { formatDistanceToNow } from 'date-fns'
import { Credential } from '@/types/credentials'
import { credentialsAPI } from '@/lib/api/credentials'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ToolLogo } from '@/components/ui/tool-logo'
import { statusTextClass } from '@/lib/status-styles'
import { cn } from '@/lib/utils'
import { toast } from 'sonner'
import { Loader2, RefreshCw, Star } from 'lucide-react'

interface CredentialRowProps {
  credential: Credential
  /** Iconify logo name for the parent integration (shared across its credentials). */
  integrationLogo?: string | null
  onView?: (credential: Credential) => void
  onRefresh?: () => void
}

function formatAuthType(authType: string): string {
  switch (authType) {
    case 'oauth2':
      return 'OAuth2'
    case 'api_key':
      return 'API Key'
    case 'bearer_token':
      return 'Bearer'
    default:
      return authType
        .split('_')
        .map(word => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
        .join(' ')
  }
}

/**
 * Dense list row for a credential inside the integration detail, sized for
 * the narrow credentials pane. Click opens the detail drawer; MCP rows keep
 * the refresh-discovery action inline.
 */
export function CredentialRow({ credential, integrationLogo, onView, onRefresh }: CredentialRowProps) {
  const [refreshing, setRefreshing] = useState(false)

  const isExpired = credential.expires_at
    ? new Date(credential.expires_at) < new Date()
    : false

  const expiresIn = credential.expires_at
    ? formatDistanceToNow(new Date(credential.expires_at), { addSuffix: true })
    : null

  const isMCPServer = credential.integration_name === 'mcp_server'

  const handleRefreshTools = async (e: React.MouseEvent) => {
    e.stopPropagation()
    setRefreshing(true)
    try {
      await credentialsAPI.refreshDiscovery(credential.credential_id)
      toast.success('Tools refreshed')
      onRefresh?.()
    } catch (error: any) {
      toast.error('Failed to refresh tools', {
        description: error?.message || 'An error occurred',
      })
    } finally {
      setRefreshing(false)
    }
  }

  return (
    <div
      role="button"
      tabIndex={0}
      onClick={() => onView?.(credential)}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          onView?.(credential)
        }
      }}
      aria-label={`View credential ${credential.display_name}`}
      className="group flex items-center gap-2.5 px-3 py-2 cursor-pointer hover:bg-fill-2 focus-visible:bg-fill-2 transition-colors duration-150"
    >
      <ToolLogo
        toolName={credential.integration_name}
        logo={integrationLogo}
        alt=""
        size="md"
        rounded
        className="shrink-0"
      />
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-1.5 min-w-0">
          <span className="text-xs font-medium text-foreground truncate">
            {credential.display_name}
          </span>
          {credential.is_default && (
            <Badge
              variant="warning"
              className="flex-shrink-0 gap-0.5 px-1.5 py-0 text-2xs font-medium"
            >
              <Star size={10} strokeWidth={2} className="fill-current" aria-hidden="true" />
              Default
            </Badge>
          )}
        </div>
        <p className="text-xs text-muted-foreground truncate">
          {formatAuthType(credential.auth_type)}
          {' · '}
          {credential.last_used_at
            ? `Used ${formatDistanceToNow(new Date(credential.last_used_at), { addSuffix: true })}`
            : 'Never used'}
          {expiresIn && (
            <span className={cn(isExpired && statusTextClass.error)}>
              {' · '}
              {isExpired ? 'Expired' : `Expires ${expiresIn}`}
            </span>
          )}
        </p>
      </div>
      {isMCPServer && (
        <Button
          variant="ghost"
          size="sm"
          onClick={handleRefreshTools}
          disabled={refreshing}
          aria-label="Refresh tools"
          className="h-6 px-1.5 shrink-0 text-xs gap-1"
        >
          {refreshing ? (
            <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden="true" />
          ) : (
            <RefreshCw size={14} strokeWidth={1.5} aria-hidden="true" />
          )}
        </Button>
      )}
    </div>
  )
}
