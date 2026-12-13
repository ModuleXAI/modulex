// Modified for the self-hosted version of ModuleX.
'use client'

import { isPublicTool } from '@/lib/public-tools'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { BackButton } from '@/components/ui/back-button'
import { EmptyState } from '@/components/ui/empty-state'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { ToolLogo } from '@/components/ui/tool-logo'
import { AddCredentialDialog } from '@/components/credentials/add-credential-dialog'
import { CredentialRow } from '@/components/credentials/credential-row'
import { CredentialDetailDrawer } from '@/components/credentials/credential-detail-drawer'
import { invalidateCredentials, useCredentials } from '@/hooks/use-credentials'
import { useIntegrationToolDetail, type IntegrationType } from '@/hooks/use-integrations'
import { track } from '@/lib/analytics'
import { cn } from '@/lib/utils'
import type { Credential } from '@/types/credentials'
import { ExternalLink, KeyRound, Plus, Search } from 'lucide-react'
import * as React from 'react'

export type AvailableTool = {
  name: string
  display_name: string
  description: string
  logo?: string
  app_url?: string
  docs_url?: string
  categories?: string[]
  integration_type?: string
  version?: string
  status?: string
  recommended?: boolean
  actions?: {
    name: string
    display_name?: string
    description: string
    parameters?: Record<string, any>
  }[]
  models?: {
    id: string
    name?: string
    description?: string
    context_length?: number
  }[]
  auth_schemas?: {
    auth_type: string
    display_name?: string
    description?: string
    setup_environment_variables?: any[]
    setup_instructions?: string[]
    oauth_config?: any
    required_scopes?: string[]
    important_notes?: string[]
  }[]
}

// Format integration name for display (my_tool -> My Tool)
function formatDisplayName(name: string): string {
  return name
    .split('_')
    .map(word => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
    .join(' ')
}

// Format auth type for display (api_key -> API Key, etc.)
function formatAuthType(authType: string): string {
  switch (authType) {
    case 'oauth2':
      return 'OAuth2'
    case 'api_key':
      return 'API Key'
    case 'bearer_token':
      return 'Bearer'
    default:
      return formatDisplayName(authType)
  }
}

const authBadgeClass = 'bg-muted text-muted-foreground border border-fill-2'

interface IntegrationDetailProps {
  integrationName: string
  /** From the browse row or credential group; steers the detail endpoint and pane layout. */
  integrationType?: string
  /** Browse-list row for instant paint while the detail query resolves. */
  fallbackTool?: AvailableTool | null
  onBack: () => void
  /** The [tool] route hosts its back affordance in the HeadBar instead. */
  showBackButton?: boolean
}

/**
 * The unified integration detail: compact actions/models on the left,
 * that integration's credentials on the right (stacked below lg, credentials
 * first so they stay reachable above the internally-scrolled actions list).
 * Shared by the inline browse detail, the browse/[tool] route, and the
 * credentials-view drill-in. Non-browsable integrations (knowledge_provider,
 * retired tools that only survive as credential groups) render the
 * credentials pane full-width.
 */
export function IntegrationDetail({
  integrationName,
  integrationType,
  fallbackTool,
  onBack,
  showBackButton = true,
}: IntegrationDetailProps) {
  const browsable = integrationType !== 'knowledge_provider'
  const detailQuery = useIntegrationToolDetail(
    browsable ? integrationName : null,
    integrationType === 'llm_provider' ? ('llm_provider' as IntegrationType) : undefined
  )
  const detailedTool = (detailQuery.data as AvailableTool | undefined) ?? null
  const tool = detailedTool ?? fallbackTool ?? null
  const loadingDetail = browsable && detailQuery.isLoading

  const {
    credentials: credentialsGrouped,
    isLoading: credentialsLoading,
    refetch: refetchCredentials,
  } = useCredentials()
  const group = credentialsGrouped?.integrations?.[integrationName]

  const [searchAction, setSearchAction] = React.useState('')
  const [showAddCredentialDialog, setShowAddCredentialDialog] = React.useState(false)
  const [selectedCredential, setSelectedCredential] = React.useState<Credential | null>(null)
  const [showDetailDrawer, setShowDetailDrawer] = React.useState(false)

  // A credentials-only integration whose last credential was deleted has no
  // surface left to show — fall back to the overview.
  React.useEffect(() => {
    if (!browsable && !credentialsLoading && !group) onBack()
  }, [browsable, credentialsLoading, group, onBack])

  const isLLM = (tool?.integration_type ?? integrationType) === 'llm_provider'
  const publicTool = isPublicTool(integrationName)
  const isMCPServer = integrationName === 'mcp_server'
  const displayName =
    tool?.display_name || group?.display_name || formatDisplayName(integrationName)
  const logo = tool?.logo ?? group?.logo

  const sortedCredentials = React.useMemo(() => {
    const list = group?.credentials ?? []
    return [...list].sort((a, b) => {
      if (a.is_default && !b.is_default) return -1
      if (!a.is_default && b.is_default) return 1
      return new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
    })
  }, [group?.credentials])

  const filteredActions = React.useMemo(() => {
    const actions = tool?.actions ?? []
    if (!searchAction) return actions
    const q = searchAction.toLowerCase()
    return actions.filter(
      a => a.name.toLowerCase().includes(q) || a.description?.toLowerCase().includes(q)
    )
  }, [tool?.actions, searchAction])

  const filteredModels = React.useMemo(() => {
    const models = (tool?.models ?? []) as any[]
    if (!searchAction) return models
    const q = searchAction.toLowerCase()
    return models.filter(
      m =>
        m.id?.toLowerCase().includes(q) ||
        m.display_name?.toLowerCase().includes(q) ||
        m.description?.toLowerCase().includes(q)
    )
  }, [tool?.models, searchAction])

  const handleView = (credential: Credential) => {
    track('credential_item_clicked', { integration_name: credential.integration_name ?? '' })
    setSelectedCredential(credential)
    setShowDetailDrawer(true)
  }

  const handleRefresh = () => {
    void refetchCredentials()
  }

  const handleAddCredential = () => {
    track('browse_integration_credential_add_clicked', { integration_name: integrationName })
    setShowAddCredentialDialog(true)
  }

  const detailError =
    browsable && !tool && !loadingDetail && detailQuery.error
      ? 'Failed to load integration details'
      : null
  const showActionsPane = browsable && !(detailError && !tool)

  const addCredentialLabel = isMCPServer ? 'Add MCP server' : 'Add credential'
  const credentialsTitle = isMCPServer ? 'MCP Servers' : 'Credentials'

  return (
    <div className="tool-detail-container rounded-lg bg-card text-card-foreground border border-fill-2 flex flex-col h-full">
      <div className="tool-detail-header p-3 sm:p-4">
        <div className="flex items-center justify-between gap-2 sm:gap-4 w-full">
          <div className="flex items-center gap-1.5 sm:gap-2 lg:gap-2.5 min-w-0 flex-1">
            {showBackButton && <BackButton onBack={onBack} />}
            <ToolLogo
              toolName={integrationName}
              logo={logo}
              alt={displayName}
              size="2xl"
              className="rounded-lg shrink-0 w-8! h-8! sm:w-10! sm:h-10! lg:w-12! lg:h-12!"
            />
            <div className="min-w-0">
              <div className="text-xs sm:text-sm lg:text-base xl:text-lg font-medium text-foreground truncate">
                {displayName}
              </div>
              <div className="tool-card-subtitle text-xs truncate">{integrationName}</div>
            </div>
          </div>

          <div className="flex items-center gap-1.5 sm:gap-2 lg:gap-3 shrink-0">
            {tool?.app_url && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => window.open(tool.app_url!, '_blank')}
                className="text-xs h-7 sm:h-8 lg:h-9 px-1.5 sm:px-2 lg:px-3"
              >
                <ExternalLink className="sm:mr-1" size={14} strokeWidth={1.5} aria-hidden="true" />
                <span className="hidden sm:inline">Docs</span>
              </Button>
            )}
            {!publicTool && <Button
              variant="outline"
              size="sm"
              onClick={handleAddCredential}
              disabled={loadingDetail}
              className="text-xs h-7 sm:h-8 lg:h-9 px-1.5 sm:px-2 lg:px-3"
            >
              <Plus className="sm:mr-1" size={14} strokeWidth={2} aria-hidden="true" />
              <span className="hidden sm:inline">{addCredentialLabel}</span>
              <span className="sm:hidden">Add</span>
            </Button>}
          </div>
        </div>
      </div>

      <div className="space-y-2 sm:space-y-3 mb-3 sm:mb-4 flex-shrink-0 px-3 sm:px-4">
        {tool?.description ? (
          <div className="text-xs sm:text-sm text-muted-foreground">{tool.description}</div>
        ) : null}
        <div className="flex flex-wrap items-center gap-1.5 sm:gap-2">
          {tool
            ? (tool.auth_schemas || []).map((schema, index) => (
                <Badge key={index} variant="outline" className={authBadgeClass}>
                  {schema.auth_type.toUpperCase()}
                </Badge>
              ))
            : (group?.auth_types || []).map((authType, index) => (
                <Badge key={index} variant="outline" className={authBadgeClass}>
                  {formatAuthType(authType)}
                </Badge>
              ))}
          {showActionsPane &&
            (isLLM ? (
              <Badge variant="count">{tool?.models?.length || 0} Models</Badge>
            ) : (
              <Badge variant="count">{tool?.actions?.length || 0} Actions</Badge>
            ))}
          {group ? (
            <Badge variant="count">
              {group.total_count} {isMCPServer ? 'Servers' : 'Credentials'}
            </Badge>
          ) : null}
          {tool?.version ? (
            <Badge variant="count" className="font-mono">
              v{tool.version}
            </Badge>
          ) : null}
        </div>
        {tool ? (
          <div className="text-xs text-muted-foreground">
            {`Categories: ${(tool.categories || []).join(', ') || '—'}`}
          </div>
        ) : null}
      </div>

      <div
        className={cn(
          'flex-1 min-h-0 px-3 sm:px-4 pb-3 sm:pb-4 flex flex-col gap-4',
          showActionsPane && 'lg:grid lg:grid-cols-[minmax(0,1fr)_320px]'
        )}
      >
        {showActionsPane && (
          <section className="order-2 lg:order-1 flex flex-col flex-1 min-h-0" aria-label={isLLM ? 'Models' : 'Actions'}>
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 sm:gap-3 mb-2 sm:mb-3 flex-shrink-0">
              <div className="flex items-center gap-2">
                <div className="w-1.5 h-1.5 rounded-full bg-primary" />
                <div className="text-xs sm:text-sm font-medium text-foreground">
                  {isLLM ? 'Models' : 'Actions'}
                </div>
              </div>
              <div className="w-full sm:w-56 relative">
                <Search
                  className="absolute left-2.5 top-1/2 -translate-y-1/2 text-(--field-placeholder)"
                  size={14}
                  strokeWidth={1.5}
                  aria-hidden="true"
                />
                <Input
                  type="search"
                  name="actionSearch"
                  autoComplete="off"
                  spellCheck={false}
                  aria-label={isLLM ? 'Search models' : 'Search actions'}
                  placeholder={isLLM ? 'Search models…' : 'Search actions…'}
                  value={searchAction}
                  onChange={e => setSearchAction(e.target.value)}
                  className="border border-(--field-border) hover:border-(--field-border) focus-visible:border-(--border-strong) bg-(--field-bg) text-foreground placeholder:text-(--field-placeholder) px-2.5 py-1.5 pl-8 rounded-md h-8 text-xs"
                />
              </div>
            </div>
            <div className="tool-detail-actions rounded-lg border border-fill-2 divide-y bg-card text-card-foreground overflow-y-auto flex-1 min-h-0">
              {loadingDetail && !tool ? (
                <div className="space-y-2 p-3">
                  {Array.from({ length: 6 }).map((_, i) => (
                    <Skeleton key={i} className="h-9 w-full" />
                  ))}
                </div>
              ) : detailError ? (
                <div className="p-3 text-xs sm:text-sm font-mono text-(--status-danger-1)">
                  {detailError}
                </div>
              ) : isLLM ? (
                filteredModels.length === 0 ? (
                  <div className="p-3 text-xs sm:text-sm text-muted-foreground">
                    {searchAction ? `No models match “${searchAction}”` : 'No models available.'}
                  </div>
                ) : (
                  filteredModels.map((model: any) => (
                    <div key={model.id} className="px-3 py-2">
                      <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-2 sm:gap-4">
                        <div className="flex-1 min-w-0 space-y-1.5">
                          <div className="font-medium font-mono text-xs sm:text-sm">
                            {model.display_name || model.id}
                          </div>
                          {model.description && (
                            <div className="text-xs text-muted-foreground line-clamp-2">
                              {model.description}
                            </div>
                          )}
                          <div className="flex items-center gap-1.5 sm:gap-2 flex-wrap">
                            {model.intelligence && (
                              <Badge
                                variant="outline"
                                className="font-mono bg-primary/10 text-primary border-primary/20"
                              >
                                Int: {model.intelligence}
                              </Badge>
                            )}
                            {model.speed && (
                              <Badge variant="success" className="font-mono">
                                Spd: {model.speed}
                              </Badge>
                            )}
                            {model.data_freshness && (
                              <Badge variant="warning" className="font-mono">
                                Fresh: {model.data_freshness}
                              </Badge>
                            )}
                            {model.supports_vision && (
                              <Badge variant="info" className="font-mono">
                                Vision
                              </Badge>
                            )}
                          </div>
                        </div>
                        <div className="flex sm:flex-col items-center sm:items-end gap-2 sm:gap-1 flex-shrink-0 text-xs text-muted-foreground">
                          {model.max_input_tokens && (
                            <div className="whitespace-nowrap">
                              {(model.max_input_tokens / 1000).toFixed(0)}K in
                            </div>
                          )}
                          {model.max_output_tokens && (
                            <div className="whitespace-nowrap">
                              {(model.max_output_tokens / 1000).toFixed(0)}K out
                            </div>
                          )}
                          {(model.input_usd_per_1m_tokens !== undefined ||
                            model.output_usd_per_1m_tokens !== undefined) && (
                            <>
                              <div className="hidden sm:block w-full h-px bg-border my-0.5" />
                              <div className="whitespace-nowrap">
                                ${model.input_usd_per_1m_tokens || 0}
                                <span className="hidden sm:inline"> in</span>
                              </div>
                              <div className="whitespace-nowrap">
                                ${model.output_usd_per_1m_tokens || 0}
                                <span className="hidden sm:inline"> out</span>
                              </div>
                            </>
                          )}
                        </div>
                      </div>
                    </div>
                  ))
                )
              ) : filteredActions.length === 0 ? (
                <div className="p-3 text-xs sm:text-sm text-muted-foreground">
                  {searchAction ? `No actions match “${searchAction}”` : 'No actions available.'}
                </div>
              ) : (
                filteredActions.map(action => (
                  <div key={action.name} className="tool-detail-action-item px-3 py-2">
                    <div className="font-medium font-mono text-xs truncate">{action.name}</div>
                    <div className="tool-card-description text-xs line-clamp-2">
                      {action.description}
                    </div>
                  </div>
                ))
              )}
            </div>
          </section>
        )}

        <section
          className={cn('flex flex-col min-h-0', showActionsPane && 'order-1 lg:order-2')}
          aria-label={credentialsTitle}
        >
          <div className="flex items-center gap-2 mb-2 sm:mb-3 flex-shrink-0">
            <div className="w-1.5 h-1.5 rounded-full bg-primary" />
            <div className="text-xs sm:text-sm font-medium text-foreground">{credentialsTitle}</div>
            {group ? (
              <span className="text-xs text-muted-foreground">({group.total_count})</span>
            ) : null}
          </div>

          <div
            className={cn(
              'overflow-y-auto min-h-0 pr-0.5',
              showActionsPane ? 'max-h-64 lg:max-h-none lg:flex-1' : 'flex-1'
            )}
          >
            {publicTool ? (
              <p className="p-4 text-sm text-muted-foreground">This tool uses a public API. No credential is required.</p>
            ) : credentialsLoading && !group ? (
              <div className="space-y-2">
                {Array.from({ length: 3 }).map((_, i) => (
                  <Skeleton key={i} className="h-11 w-full rounded-lg" />
                ))}
              </div>
            ) : sortedCredentials.length === 0 ? (
              <EmptyState
                icon={KeyRound}
                title={isMCPServer ? 'No MCP servers found' : 'No credentials found for this tool'}
                className="p-4 sm:p-6"
                action={
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={handleAddCredential}
                    disabled={loadingDetail}
                    className="text-xs px-3 h-8"
                  >
                    <Plus size={14} strokeWidth={2} className="mr-0.5 sm:mr-1" aria-hidden="true" />
                    {addCredentialLabel}
                  </Button>
                }
              />
            ) : (
              <div className="rounded-lg border border-fill-2 divide-y bg-card text-card-foreground overflow-hidden">
                {sortedCredentials.map((credential, index) => (
                  <div
                    key={credential.credential_id}
                    className="opacity-0 animate-fade-in"
                    style={{ animationDelay: `${index * 30}ms`, animationFillMode: 'forwards' }}
                  >
                    <CredentialRow
                      credential={credential}
                      integrationLogo={group?.logo}
                      onView={handleView}
                      onRefresh={handleRefresh}
                    />
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      </div>

      <AddCredentialDialog
        open={showAddCredentialDialog}
        onOpenChange={setShowAddCredentialDialog}
        preSelectedTool={integrationName}
        preSelectedToolData={(detailedTool ?? fallbackTool ?? undefined) as any}
        onSuccess={() => {
          invalidateCredentials()
          setShowAddCredentialDialog(false)
        }}
      />

      <CredentialDetailDrawer
        credential={selectedCredential}
        open={showDetailDrawer}
        onOpenChange={setShowDetailDrawer}
        onUpdate={handleRefresh}
      />
    </div>
  )
}
