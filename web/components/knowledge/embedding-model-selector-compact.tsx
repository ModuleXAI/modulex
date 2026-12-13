// Modified for the self-hosted version of ModuleX.
'use client'

import { AlertCircle, ExternalLink, Loader2, Lock } from 'lucide-react'
import Link from 'next/link'
import { useCallback, useEffect, useMemo, useState } from 'react'

import { ROUTES } from '@/lib/routes'

import { Label } from '@/components/ui/label'
import { ModelStatusBadge } from '@/components/model-status-badge'
import { IntegrationLogo, ProviderLogo } from '@/components/ui/provider-logo'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue
} from '@/components/ui/select'
import { useEmbeddingModels } from '@/hooks/use-models'
import { credentialsAPI } from '@/lib/api/credentials'
import {
  normalizeModel,
  useModelPicker,
  type NormalizedModel
} from '@/lib/hooks/use-model-picker'
import { cn } from '@/lib/utils/index'
import { isGroupedResponse, type Credential } from '@/types/credentials'
import type { EmbeddingConfig } from '@/types/knowledge-bases'

const DEFAULT_CREDENTIAL_VALUE = '__use_default__'

export interface EmbeddingModelSelectorCompactProps {
  value?: EmbeddingConfig | null
  onChange: (config: EmbeddingConfig | null) => void
  disabled?: boolean
  error?: string | null
}

export function EmbeddingModelSelectorCompact({
  value,
  onChange,
  disabled = false,
  error
}: EmbeddingModelSelectorCompactProps) {
  const { groupedModels, loading: modelsLoading } = useEmbeddingModels()

  const [credentials, setCredentials] = useState<Credential[]>([])
  const [loadingCredentials, setLoadingCredentials] = useState(false)

  const normalized = useMemo<NormalizedModel[]>(
    () =>
      groupedModels.flatMap(group =>
        group.models.map(m => ({
          ...normalizeModel(m),
          integrationDisplayName: group.integrationDisplayName
        }))
      ),
    [groupedModels]
  )

  const activeIds = useMemo<ReadonlySet<string>>(() => {
    const ids = new Set<string>()
    for (const group of groupedModels) {
      const groupHasCredential = group.models.some(
        m => !!m.default_credential_display_name
      )
      if (!groupHasCredential) continue
      for (const m of group.models) {
        ids.add(`${m.integration_name}:${m.provider_id}:${m.id}`)
      }
    }
    return ids
  }, [groupedModels])

  const selectedId = useMemo<string | null>(() => {
    if (!value?.integration_name || !value?.model_id) return null
    const group = groupedModels.find(
      g =>
        g.integrationName.toLowerCase() === value.integration_name.toLowerCase()
    )
    if (!group) return null
    const model = group.models.find(
      m => m.id === value.model_id || m.name === value.model_id
    )
    if (!model) return null
    return `${model.integration_name}:${model.provider_id}:${model.id}`
  }, [value, groupedModels])

  const { groups, selectedModel } = useModelPicker({
    models: normalized,
    variant: 'embedding',
    activeIds,
    selectedId
  })

  const hasAvailableIntegrations = useMemo(
    () => groups.some(g => !g.inactive),
    [groups]
  )

  const selectedGroup = useMemo(() => {
    if (!value?.integration_name) return null
    return (
      groups.find(
        g =>
          g.integrationName.toLowerCase() ===
          value.integration_name.toLowerCase()
      ) ?? null
    )
  }, [groups, value?.integration_name])

  const fetchCredentialsForIntegration = useCallback(
    async (integrationName: string) => {
      if (!integrationName) {
        setCredentials([])
        return
      }
      setLoadingCredentials(true)
      try {
        const response = await credentialsAPI.list({
          integration_name: integrationName
        })
        if (isGroupedResponse(response)) {
          const integrationGroup = response.integrations[integrationName]
          setCredentials(integrationGroup?.credentials || [])
        } else {
          setCredentials(response.credentials || [])
        }
      } catch (e) {
        console.error('Failed to fetch credentials:', e)
        setCredentials([])
      } finally {
        setLoadingCredentials(false)
      }
    },
    []
  )

  useEffect(() => {
    if (selectedGroup) {
      fetchCredentialsForIntegration(selectedGroup.integrationName)
    } else {
      setCredentials([])
    }
  }, [selectedGroup, fetchCredentialsForIntegration])

  // ── Handlers ───────────────────────────────────────────────────────────────

  const handleProviderChange = useCallback(
    (providerName: string) => {
      if (providerName === 'local') {
        onChange(null)
        return
      }
      const group = groups.find(g => g.integrationName === providerName)
      if (!group || group.inactive) return
      const firstModel = group.models[0]
      if (!firstModel) return
      onChange({
        integration_name: providerName.toLowerCase(),
        provider_id: firstModel.providerId,
        model_id: firstModel.modelId || firstModel.modelName,
        dimension: firstModel.maxOutputTokens || 1536,
        credential_id: undefined
      })
    },
    [groups, onChange]
  )

  const handleModelChange = useCallback(
    (modelId: string) => {
      if (!value || !selectedGroup) return
      const model = selectedGroup.models.find(
        m => m.modelId === modelId || m.modelName === modelId
      )
      onChange({
        ...value,
        model_id: modelId,
        provider_id: model?.providerId,
        dimension: model?.maxOutputTokens || value.dimension
      })
    },
    [value, selectedGroup, onChange]
  )

  const handleCredentialChange = useCallback(
    (credentialId: string) => {
      if (!value) return
      onChange({
        ...value,
        credential_id:
          credentialId === DEFAULT_CREDENTIAL_VALUE ? undefined : credentialId
      })
    },
    [value, onChange]
  )

  // ── Early returns ──────────────────────────────────────────────────────────

  if (modelsLoading) {
    return (
      <div className="flex items-center justify-center h-[200px]">
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2
            size={16}
            strokeWidth={1.5}
            className="motion-safe:animate-spin"
            aria-hidden="true"
          />
          <span className="text-xs">Loading models…</span>
        </div>
      </div>
    )
  }

  const local = !value || value.provider_id === "local"

  return (
    <div className="space-y-3">
      {/* Provider */}
      <div className="space-y-1.5">
        <Label className="text-xs font-medium">Provider</Label>
        <Select
          value={local ? 'local' : (selectedGroup?.integrationName ?? '')}
          onValueChange={handleProviderChange}
          disabled={disabled}
        >
          <SelectTrigger className="h-9 text-xs">
            <SelectValue placeholder="Select provider">
              {local ? 'Local · Multilingual MiniLM' : selectedGroup && (
                <div className="flex items-center gap-2">
                  <IntegrationLogo
                    name={selectedGroup.integrationName}
                    displayName={selectedGroup.integrationDisplayName}
                    logo={selectedGroup.logo}
                    size="sm"
                  />
                  <span className="capitalize">
                    {selectedGroup.integrationDisplayName}
                  </span>
                </div>
              )}
            </SelectValue>
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="local" className="text-xs">Local · Multilingual MiniLM</SelectItem>
            {groups.map(group => (
              <SelectItem
                key={group.integrationName}
                value={group.integrationName}
                disabled={group.inactive}
                className={cn('text-xs', group.inactive && 'opacity-50')}
              >
                <div className="flex items-center gap-2">
                  <IntegrationLogo
                    name={group.integrationName}
                    displayName={group.integrationDisplayName}
                    logo={group.logo}
                    size="sm"
                  />
                  <span>{group.integrationDisplayName}</span>
                  {group.inactive && (
                    <Lock
                      size={14}
                      strokeWidth={1.5}
                      className="text-muted-foreground"
                    />
                  )}
                </div>
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {local ? (
        <p className="text-xs leading-5 text-muted-foreground">
          Documents and searches are processed on this installation. No API key is needed.
        </p>
      ) : <>
      {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
      <div className="space-y-1.5">
        <Label className="text-xs font-medium">Model</Label>
        <Select
          value={value?.model_id || ''}
          onValueChange={handleModelChange}
          disabled={disabled || !selectedGroup}
        >
          <SelectTrigger
            className={cn(
              'h-9 text-xs',
              !selectedGroup && 'text-muted-foreground'
            )}
          >
            <SelectValue
              placeholder={
                selectedGroup ? 'Select model' : 'Select provider first'
              }
            />
          </SelectTrigger>
          <SelectContent>
            {selectedGroup?.models.map(model => (
              <SelectItem
                key={model.id}
                value={model.modelId || model.modelName}
                className="text-xs"
              >
                <span className="flex items-center gap-1.5">
                  {model.modelDisplayName || model.modelName}
                  {model.status !== 'healthy' && (
                    <ModelStatusBadge
                      status={model.status}
                      replacementName={
                        model.replacementDisplayName ?? model.replacementId
                      }
                    />
                  )}
                </span>
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {/* Credential — always visible */}
      <div className="space-y-1.5">
        <Label className="text-xs font-medium">
          Credential{' '}
          <span className="text-muted-foreground text-xs">
            (optional)
          </span>
        </Label>
        {loadingCredentials ? (
          <div
            className="flex items-center gap-2 h-9 px-3 text-xs text-muted-foreground border border-(--border-subtle) bg-(--bg-surface) rounded-md"
            role="status"
            aria-live="polite"
          >
            <Loader2
              size={14}
              strokeWidth={1.5}
              className="motion-safe:animate-spin"
              aria-hidden="true"
            />
            <span>Loading…</span>
          </div>
        ) : (
          <Select
            value={value?.credential_id || DEFAULT_CREDENTIAL_VALUE}
            onValueChange={handleCredentialChange}
            disabled={disabled || !selectedGroup}
          >
            <SelectTrigger
              className={cn(
                'h-9 text-xs',
                !selectedGroup && 'text-muted-foreground'
              )}
            >
              <SelectValue
                placeholder={
                  selectedGroup ? 'Use default' : 'Select provider first'
                }
              />
            </SelectTrigger>
            <SelectContent>
              <SelectItem
                value={DEFAULT_CREDENTIAL_VALUE}
                className="text-xs"
              >
                Use default credential
              </SelectItem>
              {credentials.map(cred => (
                <SelectItem
                  key={cred.credential_id}
                  value={cred.credential_id}
                  className="text-xs"
                >
                  <div className="flex items-center gap-2">
                    <span>{cred.display_name}</span>
                    {cred.is_default && (
                      <span className="text-xs text-muted-foreground">
                        (default)
                      </span>
                    )}
                  </div>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
      </div>

      {/* Selected Config Summary */}
      {selectedModel && (
        <div className="flex items-center gap-2 p-2.5 rounded-md bg-muted border border-border">
          <ProviderLogo
            model={selectedModel}
            size="md"
            className="w-[18px]! h-[18px]!"
          />
          <div className="flex-1 min-w-0">
            <div className="text-xs font-mono font-medium truncate">
              {selectedModel.modelDisplayName || selectedModel.modelName}
            </div>
            {selectedModel.status !== 'healthy' && (
              <div className="mt-1">
                <ModelStatusBadge
                  status={selectedModel.status}
                  replacementName={
                    selectedModel.replacementDisplayName ??
                    selectedModel.replacementId
                  }
                />
              </div>
            )}
          </div>
          {value?.dimension && (
            <div className="px-1.5 py-0.5 rounded bg-background border border-border">
              <span className="text-2xs font-mono text-muted-foreground">
                {value.dimension}d
              </span>
            </div>
          )}
        </div>
      )}

      {!value?.integration_name && (
        <p className="text-xs text-muted-foreground">
          Optional: Select a specific embedding provider
        </p>
      )}
      </>}
    </div>
  )
}
