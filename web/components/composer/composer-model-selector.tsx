'use client'

import { Check, ChevronsUpDown, SlidersHorizontal, X } from 'lucide-react'
import { memo, useCallback, useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'

import { ManageModelsDialog } from '@/components/composer/manage-models-dialog'
import { ModelStatusBadge } from '@/components/model-status-badge'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { ProviderLogo } from '@/components/ui/provider-logo'
import { Separator } from '@/components/ui/separator'
import { useModels } from '@/hooks/use-models'
import { useOrgSettings, useInvalidateOrgSettings } from '@/hooks/use-org-settings'
import { track } from '@/lib/analytics'
import { organizationsAPI } from '@/lib/api/organizations'
import {
  composeModelId,
  normalizeModel,
  useModelPicker,
  type NormalizedModel
} from '@/lib/hooks/use-model-picker'
import { useVisibleModels } from '@/lib/hooks/use-visible-models'
import { cn } from '@/lib/utils/index'
import { isOrgAdminOrOwner } from '@/lib/utils/organization'
import { useChatStore } from '@/components/composer/chat-store-context'
import type { ComposerLLMConfig } from '@/lib/types/composer'

function isSameLLM(a: ComposerLLMConfig | null, b: ComposerLLMConfig | null): boolean {
  if (!a || !b) return a === b
  return (
    a.integration_name === b.integration_name &&
    a.provider_id === b.provider_id &&
    a.model_id === b.model_id
  )
}

interface ComposerModelSelectorProps {
  disabled?: boolean
  /**
   * Bumping counter from the composer input. Each increment is a "you tried to
   * send without a model" signal: open the picker and flash the trigger so the
   * requirement reads instantly, without a toast.
   */
  nudge?: number
}

export const ComposerModelSelector = memo(function ComposerModelSelector({
  disabled = false,
  nudge = 0
}: ComposerModelSelectorProps) {
  const [open, setOpen] = useState(false)
  const [shaking, setShaking] = useState(false)
  const [manageOpen, setManageOpen] = useState(false)
  const { models, activeModels, inactiveModels } = useModels()
  const useStore = useChatStore()
  const selectedLLM = useStore(s => s.selectedLLM)
  const setSelectedLLM = useStore(s => s.setSelectedLLM)
  const composerDefaultLLM = useStore(s => s.composerDefaultLLM)
  const setComposerDefaultLLM = useStore(s => s.setComposerDefaultLLM)

  const { data: orgSettings } = useOrgSettings()
  const invalidateOrgSettings = useInvalidateOrgSettings()

  // Role is read from localStorage; org switches happen in-app without a reload
  // (they fire `organization-changed`), so recompute on that event rather than once.
  const [isAdmin, setIsAdmin] = useState(false)
  useEffect(() => {
    const compute = () => setIsAdmin(isOrgAdminOrOwner())
    compute()
    window.addEventListener('organization-changed', compute)
    return () => window.removeEventListener('organization-changed', compute)
  }, [])

  // Normalize raw Model[] into the picker's canonical shape, then apply the org's
  // model-visibility list (visibility-list-else-catalog, custom slugs included).
  const normalized = useMemo<NormalizedModel[]>(
    () => models.map(normalizeModel),
    [models]
  )

  // Build a stable Set of active composite ids. The hook does O(1) lookups
  // against this, so wrapping with useMemo avoids per-render rebuilds.
  const hasActiveInactiveSplit =
    activeModels.length > 0 || inactiveModels.length > 0
  const baseActiveIds = useMemo<ReadonlySet<string> | undefined>(() => {
    if (!hasActiveInactiveSplit) return undefined
    return new Set(activeModels.map(m => composeModelId(m)))
  }, [activeModels, hasActiveInactiveSplit])

  const { models: visibleModels, activeIds } = useVisibleModels(normalized, baseActiveIds)

  const selectedId = selectedLLM
    ? `${selectedLLM.integration_name}:${selectedLLM.provider_id}:${selectedLLM.model_id}`
    : null

  const { groups, selectedModel } = useModelPicker({
    models: visibleModels,
    variant: 'chat',
    activeIds,
    selectedId
  })

  // Pre-select the org's server-side composer default once settings load.
  useEffect(() => {
    if (orgSettings) setComposerDefaultLLM(orgSettings.composer_llm)
  }, [orgSettings, setComposerDefaultLLM])

  // Send-without-a-model nudge: open the picker and flash the trigger. The
  // input only bumps this when no model is set, so we don't re-check here.
  // Keyed on `nudge` alone so an unrelated re-render can't re-open the popover.
  useEffect(() => {
    if (!nudge) return
    setOpen(true)
    // Replay the shake even on rapid repeat nudges: drop the class, then re-add
    // next frame so the CSS keyframe restarts from 0 (it won't restart if the
    // class merely stays applied).
    setShaking(false)
    const raf = requestAnimationFrame(() => setShaking(true))
    const done = setTimeout(() => setShaking(false), 500)
    return () => {
      cancelAnimationFrame(raf)
      clearTimeout(done)
    }
  }, [nudge])

  // A selection that differs from the org default is a per-session override; only
  // then is there something to clear (clearing reverts to the org default).
  const isOverride = !!selectedLLM && !isSameLLM(selectedLLM, composerDefaultLLM)

  const handleSelect = useCallback(
    (model: NormalizedModel) => {
      if (!model.isActive) return
      track('workflow_composer_model_changed', {
        model_id: model.modelId,
        integration_name: model.integrationName
      })
      const llmConfig: ComposerLLMConfig = {
        integration_name: model.integrationName,
        provider_id: model.providerId,
        model_id: model.modelId
      }
      // Everyone gets a session override (sent explicitly on /composer/chat).
      setSelectedLLM(llmConfig)
      setOpen(false)
      // Admins/owners also persist it as the org default (members can't — backend 403s).
      if (isAdmin) {
        organizationsAPI
          .putComposerLlm(llmConfig)
          .then(() => {
            setComposerDefaultLLM(llmConfig)
            invalidateOrgSettings()
          })
          .catch((err) => {
            toast.error(err instanceof Error ? err.message : 'Failed to save default model')
          })
      }
    },
    [setSelectedLLM, isAdmin, setComposerDefaultLLM, invalidateOrgSettings]
  )

  const handleClear = useCallback(
    (e: React.MouseEvent) => {
      e.stopPropagation()
      // Drop the session override back to the org default.
      setSelectedLLM(composerDefaultLLM)
    },
    [setSelectedLLM, composerDefaultLLM]
  )

  return (
    <>
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          disabled={disabled}
          className={cn(
            // Reference trigger grammar (SelectModelLocked): a ghost/sm
            // button living inside the bottom-toolbar segmented pill — the
            // PILL carries the surface, the trigger only tints on state.
            // Replaces the retired peek-chip chrome (Figma 2:3090/2:3761).
            'inline-flex h-6 min-w-0 max-w-full items-center gap-1.5 rounded-sm px-1.5 text-xs font-medium text-(--text-secondary)',
            'transition-colors duration-fast',
            'hover:bg-fill-2 hover:text-(--text-primary)',
            'focus:outline-none focus-visible:bg-fill-2 focus-visible:text-(--text-primary)',
            'data-[state=open]:bg-fill-1 data-[state=open]:text-(--text-primary)',
            'disabled:opacity-50 disabled:cursor-not-allowed',
            isOverride && 'pr-1',
            shaking && 'motion-safe:animate-shake ring-2 ring-primary'
          )}
        >
          {selectedModel ? (
            <>
              <ProviderLogo
                model={selectedModel}
                className="w-3.5! h-3.5!"
              />
              <span translate="no" className="sr-only">
                {selectedModel.providerName}
              </span>
              <span className="truncate max-w-[120px]">
                {selectedModel.shortModelName}
              </span>
              {selectedModel.status !== 'healthy' && (
                <ModelStatusBadge
                  status={selectedModel.status}
                  replacementName={
                    selectedModel.replacementDisplayName ??
                    selectedModel.replacementId
                  }
                  showReplacement={false}
                  className="shrink-0"
                />
              )}
              <ChevronsUpDown
                size={12}
                strokeWidth={1.5}
                aria-hidden="true"
                className="text-muted-foreground flex-shrink-0"
              />
              {isOverride && (
                <span
                  role="button"
                  tabIndex={0}
                  aria-label="Reset to default model"
                  onClick={handleClear}
                  onKeyDown={e => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      handleClear(e as unknown as React.MouseEvent)
                    }
                  }}
                  className="ml-0.5 p-0.5 rounded hover:bg-fill-2 focus-visible:bg-fill-2 transition-colors cursor-pointer"
                >
                  <X
                    size={14}
                    strokeWidth={1.5}
                    aria-hidden="true"
                    className="text-muted-foreground"
                  />
                </span>
              )}
            </>
          ) : (
            <>
              <span className="text-muted-foreground">Model</span>
              <ChevronsUpDown
                size={12}
                strokeWidth={1.5}
                aria-hidden="true"
                className="text-muted-foreground"
              />
            </>
          )}
        </button>
      </PopoverTrigger>
      <PopoverContent
        className="w-64 p-0"
        align="start"
        side="top"
        sideOffset={4}
        onOpenAutoFocus={e => e.preventDefault()}
      >
        <div className="px-3 py-2 border-b border-fill-2">
          <div className="text-xs font-medium">Select model</div>
          <div className="text-xs text-muted-foreground mt-0.5">
            Choose an AI model for Composer
          </div>
        </div>
        <div className="max-h-[300px] overflow-y-auto">
          <div className="p-1.5">
            {groups.map(group => (
              <div key={group.integrationName}>
                <div className="px-2 py-1 text-xs font-semibold text-muted-foreground">
                  {group.integrationDisplayName}
                </div>
                {group.models.map(model => (
                  <button
                    key={model.id}
                    onClick={() => handleSelect(model)}
                    data-selected={model.isSelected || undefined}
                    className={cn(
                      'menu-item w-full flex items-center justify-between px-2 py-1.5 text-xs rounded-md',
                      !model.isActive && 'opacity-50 cursor-not-allowed'
                    )}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <ProviderLogo
                        model={model}
                        className="w-3.5! h-3.5!"
                      />
                      <span className="text-xs truncate">{model.shortModelName}</span>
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
                        aria-hidden="true"
                        className="text-primary shrink-0"
                      />
                    )}
                  </button>
                ))}
                <Separator className="my-1 opacity-30" />
              </div>
            ))}
          </div>
        </div>
        {isAdmin && (
          <div className="border-t border-fill-2 p-1.5">
            <button
              type="button"
              onClick={() => {
                setOpen(false)
                setManageOpen(true)
              }}
              className="menu-item flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-xs"
            >
              <SlidersHorizontal size={14} strokeWidth={1.5} aria-hidden className="text-(--text-muted)" />
              Manage models
            </button>
          </div>
        )}
      </PopoverContent>
    </Popover>
    {manageOpen && (
      <ManageModelsDialog
        open={manageOpen}
        onOpenChange={setManageOpen}
        catalog={normalized}
      />
    )}
    </>
  )
})

export default ComposerModelSelector
