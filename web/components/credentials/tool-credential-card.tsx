// Modified for the self-hosted version of ModuleX.
'use client'

import { IntegrationGroup } from '@/types/credentials'
import { ToolLogo } from '@/components/ui/tool-logo'
import { useResolvedTheme } from '@/components/ui/icons'
import { cn } from '@/lib/utils'

interface ToolCredentialCardProps {
  toolGroup: IntegrationGroup
  onClick: () => void
}

const getAuthTypeColor = (authType: string) => {
  switch (authType) {
    case 'oauth2':
      return 'bg-muted text-muted-foreground border border-border'
    case 'bearer_token':
      return 'bg-muted text-muted-foreground border border-border'
    case 'api_key':
      return 'bg-muted text-muted-foreground border border-border'
    default:
      return 'bg-muted text-muted-foreground border border-border'
  }
}

// Format auth type for display (api_key -> API Key, etc.)
const formatAuthType = (authType: string): string => {
  switch (authType) {
    case 'oauth2':
      return 'OAuth2'
    case 'api_key':
      return 'API Key'
    case 'bearer_token':
      return 'Bearer'
    default:
      // For custom auth types: replace _ with space and capitalize each word
      return authType
        .split('_')
        .map(word => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
        .join(' ')
  }
}

// Format integration name for display (my_tool -> My Tool)
const formatDisplayName = (name: string): string => {
  return name
    .split('_')
    .map(word => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
    .join(' ')
}

export function ToolCredentialCard({ toolGroup, onClick }: ToolCredentialCardProps) {
  const theme = useResolvedTheme()

  const label = toolGroup.display_name || formatDisplayName(toolGroup.integration_name)
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={`View credentials for ${label}`}
      className="bg-card border border-fill-2 rounded-xl tool-card tool-card-padding group cursor-pointer h-full w-full text-left hover:bg-fill-2 focus-visible:shadow-focus transition-colors duration-150"
    >
      <div className="flex items-start space-x-2.5 mb-2.5">
        <ToolLogo
          toolName={toolGroup.integration_name}
          logo={toolGroup.logo}
          alt=""
          size="xl"
          rounded={true}
          className="tool-card-logo w-8! h-8!"
        />
        <div className="flex-1 min-w-0">
          <h3 className="tool-card-title -mt-1 truncate ml-1">
            {toolGroup.display_name || formatDisplayName(toolGroup.integration_name)}
          </h3>
          <p className="tool-card-subtitle truncate ml-1">
            {toolGroup.integration_name}
          </p>
        </div>
      </div>

      <p className="tool-card-description mb-2 sm:mb-2.5">
        {toolGroup.total_count} {toolGroup.total_count === 1 ? 'credential' : 'credentials'} configured
      </p>

      <div className="flex items-center mt-auto gap-1">
        <div className="flex flex-nowrap gap-0.5 overflow-hidden flex-1 min-w-0">
          {toolGroup.auth_types.map((authType, index) => (
            <span
              key={index}
              className={cn('tool-card-badge flex-shrink-0', getAuthTypeColor(authType))}
            >
              {formatAuthType(authType)}
            </span>
          ))}
        </div>
      </div>
    </button>
  )
}
