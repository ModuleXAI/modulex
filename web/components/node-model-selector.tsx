'use client'

import { Check, ChevronDown } from 'lucide-react'
import { useCallback, useId, useMemo, useRef, useState } from 'react'

import { Label } from './ui/label'
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover'
import { IntegrationLogo, ProviderLogo } from './ui/provider-logo'
import { Separator } from './ui/separator'
import { ModelStatusBadge } from './model-status-badge'
import type { Provider } from '@/lib/drafts/types'
import {
  normalizeProviders,
  useModelPicker,
  type ModelGroup,
  type NormalizedModel
} from '@/lib/hooks/use-model-picker'
import { useVisibleModels } from '@/lib/hooks/use-visible-models'
import { cn } from '@/lib/utils/index'

interface NodeModelSelectorValue {
  integration_name: string
  provider_id: string
  model_id: string
}

interface NodeModelSelectorProps {
  providers: Provider[]
  inactiveProviders?: Provider[]
  value?: NodeModelSelectorValue
  onChange: (value: NodeModelSelectorValue) => void
  disabled?: boolean
  required?: boolean
  /**
   * Renders a standalone labeled Provider select above the Model select
   * (Figma config-tab anatomy). Selecting a provider filters the model list;
   * the config commit still happens only on model selection.
   */
  withProvider?: boolean
}

// QA 2026-07-15: node-config dropdowns share ONE trigger standard — the
// SelectTrigger h-9 chrome (surface-trigger + ChevronDown 14). Supersedes the
// design-system.md "ChevronsUpDown at 16 on inspector selects" Figma note.
const fieldTriggerClass = cn(
  'surface-trigger flex h-9 w-full min-w-0 items-center justify-between gap-2 overflow-hidden',
  'rounded-[10px] px-3 text-left text-sm'
)

/** Context windows at or past this size earn the "Large Context" badge. */
const LARGE_CONTEXT_MIN_INPUT_TOKENS = 200_000

export function NodeModelSelector({
  providers,
  inactiveProviders = [],
  value,
  onChange,
  disabled = false,
  required = false,
  withProvider = false
}: NodeModelSelectorProps) {
  const [open, setOpen] = useState(false)
  const [providerOpen, setProviderOpen] = useState(false)
  const modelPopoverId = useId()
  const providerPopoverId = useId()
  // Transient provider filter chosen in the Provider select before a model is
  // picked. The committed integration always comes from `value`.
  const [providerOverride, setProviderOverride] = useState<string | null>(null)

  // Reset the transient filter whenever the committed integration changes
  // (model picked, or a different node's config arrives).
  const lastIntegrationRef = useRef(value?.integration_name)
  if (lastIntegrationRef.current !== value?.integration_name) {
    lastIntegrationRef.current = value?.integration_name
    if (providerOverride !== null) setProviderOverride(null)
  }

  // Flatten all providers into a single normalized list. The picker
  // distinguishes active vs inactive via the activeIds Set below.
  const normalized = useMemo<NormalizedModel[]>(
    () => normalizeProviders([...providers, ...inactiveProviders]),
    [providers, inactiveProviders]
  )

  // Active models = those from the `providers` array (inactiveProviders by
  // definition are not active).
  const baseActiveIds = useMemo<ReadonlySet<string>>(
    () => new Set(normalizeProviders(providers).map(m => m.id)),
    [providers]
  )

  const { models: visibleModels, activeIds } = useVisibleModels(normalized, baseActiveIds)

  const selectedId = value
    ? `${value.integration_name}:${value.provider_id}:${value.model_id}`
    : null

  const { groups, selectedModel } = useModelPicker({
    models: visibleModels,
    variant: 'chat',
    activeIds,
    selectedId
  })

  const selectedIntegration =
    providerOverride ?? selectedModel?.integrationName ?? null

  // The provider filter only exists in the split layout; the single-trigger
  // mode (canvas inline config) keeps the full grouped list.
  const filterIntegration = withProvider ? selectedIntegration : null

  const modelGroups = useMemo<ModelGroup[]>(
    () =>
      filterIntegration
        ? groups.filter(g => g.integrationName === filterIntegration)
        : groups,
    [groups, filterIntegration]
  )

  // Hide a committed model that no longer matches the provider filter so the
  // Model row prompts for a re-pick instead of showing a mismatched value.
  const displayModel =
    selectedModel &&
    (!filterIntegration || selectedModel.integrationName === filterIntegration)
      ? selectedModel
      : null

  const isLargeContext =
    displayModel != null &&
    (displayModel.maxInputTokens ?? 0) >= LARGE_CONTEXT_MIN_INPUT_TOKENS

  const handleSelect = useCallback(
    (model: NormalizedModel) => {
      if (!model.isActive) return
      setProviderOverride(null)
      onChange({
        integration_name: model.integrationName,
        provider_id: model.providerId,
        model_id: model.modelId
      })
      setOpen(false)
    },
    [onChange]
  )

  const handleProviderSelect = useCallback((integrationName: string) => {
    setProviderOverride(integrationName)
    setProviderOpen(false)
  }, [])

  const selectedGroup =
    selectedIntegration != null
      ? groups.find(g => g.integrationName === selectedIntegration) ?? null
      : null

  const modelSelect = (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild onPointerDown={e => e.stopPropagation()}>
        <button
          type="button"
          role="combobox"
          aria-expanded={open}
          aria-controls={modelPopoverId}
          aria-label="Model"
          aria-required={required || undefined}
          disabled={disabled}
          className={fieldTriggerClass}
          onPointerDown={e => e.stopPropagation()}
        >
          {displayModel ? (
            <div className="flex items-center gap-2 min-w-0 overflow-hidden flex-1">
              <ProviderLogo
                model={displayModel}
                size="md"
                className="shrink-0"
              />
              <span className="truncate" title={displayModel.shortModelName}>
                {displayModel.shortModelName}
              </span>
              {displayModel.status !== 'healthy' && (
                <ModelStatusBadge
                  status={displayModel.status}
                  replacementName={
                    displayModel.replacementDisplayName ??
                    displayModel.replacementId
                  }
                  showReplacement={false}
                  className="shrink-0"
                />
              )}
            </div>
          ) : (
            <span className="flex-1 truncate text-(--peek-muted)">
              Select model
            </span>
          )}
          {isLargeContext && (
            <span className="shrink-0 rounded-lg bg-(--badge-capability-bg) px-1.5 py-1 text-2xs font-medium leading-none text-(--badge-capability-fg)">
              Large Context
            </span>
          )}
          <ChevronDown
            size={14}
            strokeWidth={1.5}
            className="shrink-0 opacity-50"
            aria-hidden="true"
          />
        </button>
      </PopoverTrigger>
      <PopoverContent
        id={modelPopoverId}
        className="w-80 p-0"
        align="start"
        onOpenAutoFocus={e => e.preventDefault()}
      >
        <div className="px-3 py-2 border-b border-fill-2">
          <div className="text-sm font-medium">Select model</div>
          <div className="text-xs text-muted-foreground mt-0.5">
            Choose an AI model for this node
          </div>
        </div>
        <div
          className="h-[400px] overflow-y-auto pr-1"
          onWheel={e => e.stopPropagation()}
        >
          <div className="p-2">
            {modelGroups.map(group => (
              <div key={group.integrationName}>
                <div className="px-2 py-1.5 text-xs font-semibold text-muted-foreground">
                  {group.integrationDisplayName}
                </div>
                {group.models.map(model => (
                  <button
                    key={model.id}
                    type="button"
                    aria-pressed={model.isSelected}
                    onClick={() => handleSelect(model)}
                    data-selected={model.isSelected || undefined}
                    className={cn(
                      'menu-item w-full flex items-center justify-between px-2 py-2 text-sm rounded-md',
                      !model.isActive && 'opacity-50 cursor-not-allowed'
                    )}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <ProviderLogo model={model} size="md" />
                      <span className="text-xs font-medium truncate">
                        {model.shortModelName}
                      </span>
                      {model.status !== 'healthy' && (
                        <ModelStatusBadge
                          status={model.status}
                          replacementName={
                            model.replacementDisplayName ?? model.replacementId
                          }
                          className="shrink-0"
                        />
                      )}
                    </div>
                    {model.isSelected && (
                      <Check
                        size={14}
                        strokeWidth={1.5}
                        className="text-primary"
                        aria-hidden="true"
                      />
                    )}
                  </button>
                ))}
                <Separator className="my-2 opacity-30" />
              </div>
            ))}
          </div>
        </div>
      </PopoverContent>
    </Popover>
  )

  if (!withProvider) {
    return modelSelect
  }

  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <Label className="text-sm font-medium text-foreground">Provider</Label>
        <Popover open={providerOpen} onOpenChange={setProviderOpen}>
          <PopoverTrigger asChild onPointerDown={e => e.stopPropagation()}>
            <button
              type="button"
              role="combobox"
              aria-expanded={providerOpen}
              aria-controls={providerPopoverId}
              aria-label="Provider"
              disabled={disabled}
              className={fieldTriggerClass}
              onPointerDown={e => e.stopPropagation()}
            >
              {selectedGroup ? (
                <div className="flex items-center gap-2 min-w-0 overflow-hidden flex-1">
                  <IntegrationLogo
                    name={selectedGroup.integrationName}
                    displayName={selectedGroup.integrationDisplayName}
                    logo={selectedGroup.logo}
                    size="md"
                    className="shrink-0"
                  />
                  <span
                    className="truncate"
                    title={selectedGroup.integrationDisplayName}
                  >
                    {selectedGroup.integrationDisplayName}
                  </span>
                </div>
              ) : (
                <span className="flex-1 truncate text-(--peek-muted)">
                  Select provider
                </span>
              )}
              <ChevronDown
                size={14}
                strokeWidth={1.5}
                className="shrink-0 opacity-50"
                aria-hidden="true"
              />
            </button>
          </PopoverTrigger>
          <PopoverContent
            id={providerPopoverId}
            className="w-80 p-0"
            align="start"
            onOpenAutoFocus={e => e.preventDefault()}
          >
            <div className="px-3 py-2 border-b border-fill-2">
              <div className="text-sm font-medium">Select provider</div>
              <div className="text-xs text-muted-foreground mt-0.5">
                Filters the model list below
              </div>
            </div>
            <div
              className="max-h-[300px] overflow-y-auto pr-1"
              onWheel={e => e.stopPropagation()}
            >
              <div className="p-2">
                {groups.map(group => {
                  const isSelected =
                    group.integrationName === selectedIntegration
                  return (
                    <button
                      key={group.integrationName}
                      type="button"
                      aria-pressed={isSelected}
                      onClick={() => handleProviderSelect(group.integrationName)}
                      data-selected={isSelected || undefined}
                      className={cn(
                        'menu-item w-full flex items-center justify-between px-2 py-2 text-sm rounded-md',
                        group.inactive && 'opacity-50'
                      )}
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <IntegrationLogo
                          name={group.integrationName}
                          displayName={group.integrationDisplayName}
                          logo={group.logo}
                          size="md"
                        />
                        <span className="text-xs font-medium truncate">
                          {group.integrationDisplayName}
                        </span>
                      </div>
                      {isSelected && (
                        <Check
                          size={14}
                          strokeWidth={1.5}
                          className="text-primary"
                          aria-hidden="true"
                        />
                      )}
                    </button>
                  )
                })}
              </div>
            </div>
          </PopoverContent>
        </Popover>
      </div>

      <div className="space-y-2">
        <Label className="text-sm font-medium text-foreground">
          Model
          {required && <span className="text-destructive" aria-hidden="true">*</span>}
        </Label>
        {modelSelect}
      </div>
    </div>
  )
}
