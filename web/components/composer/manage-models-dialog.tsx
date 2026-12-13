// Modified for the self-hosted version of ModuleX.
'use client'

import { Check, ChevronRight, ExternalLink, Loader2, Plus, Search } from 'lucide-react'
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { ModelStatusBadge } from '@/components/model-status-badge'
import { IntegrationLogo } from '@/components/ui/provider-logo'
import { useInvalidateOrgSettings, useOrgSettings } from '@/hooks/use-org-settings'
import { organizationsAPI } from '@/lib/api/organizations'
import type { NormalizedModel } from '@/lib/hooks/use-model-picker'
import type { ModelStatus } from '@/lib/types/models'
import { cn } from '@/lib/utils'
import type { VisibilityModel } from '@/types/organization-settings'

// Managed providers are curated-only: hide/show catalog models, no custom slugs

interface ManageModelsDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Normalized chat models across every LLM provider (the picker's catalog). */
  catalog: NormalizedModel[]
}

interface Candidate {
  id: string
  label: string
  sub?: string
  custom: boolean
  status: ModelStatus
  /** Resolved replacement display name when deprecated/maintenance, else null. */
  replacementName?: string | null
}

interface ProviderGroupData {
  name: string
  displayName: string
  isOpenRouter: boolean
  allowCustom: boolean
  candidates: Candidate[]
}

export function ManageModelsDialog({ open, onOpenChange, catalog }: ManageModelsDialogProps) {
  const { data: settings } = useOrgSettings()
  const invalidateOrgSettings = useInvalidateOrgSettings()

  // selected[integration] = the desired visible set for that provider.
  const [selected, setSelected] = useState<Map<string, Map<string, VisibilityModel>>>(new Map())
  // Only providers the user actually changed get a PUT (untouched ones keep their
  // "follow the catalog default" state instead of being frozen to an explicit list).
  const [dirty, setDirty] = useState<Set<string>>(new Set())
  const [expanded, setExpanded] = useState<Set<string>>(new Set())
  const [search, setSearch] = useState('')
  const [saving, setSaving] = useState(false)
  const seededRef = useRef(false)

  const catalogByIntegration = useMemo(() => {
    const map = new Map<string, NormalizedModel[]>()
    for (const model of catalog) {
      if (model.isEmbedding) continue
      const bucket = map.get(model.integrationName)
      if (bucket) bucket.push(model)
      else map.set(model.integrationName, [model])
    }
    return map
  }, [catalog])

  // `replacement_id` is a bare model id; resolve it to a display name for the
  // deprecated badge. (The dialog uses raw normalized models, so it resolves
  // here rather than relying on useModelPicker.) Keyed by modelId, first wins.
  const replacementNames = useMemo(() => {
    const map = new Map<string, string>()
    for (const model of catalog) {
      if (!map.has(model.modelId)) map.set(model.modelId, model.modelDisplayName)
    }
    return map
  }, [catalog])

  // Seed every provider's working set once per open, from its visibility list or the
  // catalog default. seededRef stops a background settings refetch clobbering edits.
  useEffect(() => {
    if (!open) {
      seededRef.current = false
      return
    }
    if (seededRef.current || catalogByIntegration.size === 0) return
    seededRef.current = true
    const init = new Map<string, Map<string, VisibilityModel>>()
    for (const [integration, models] of catalogByIntegration) {
      const vis = settings?.llm_model_visibility?.[integration]
      const set = new Map<string, VisibilityModel>()
      if (vis && vis.length > 0) {
        for (const entry of vis) set.set(entry.id, entry)
      } else {
        for (const model of models) {
          set.set(model.modelId, { id: model.modelId, display_name: model.modelDisplayName })
        }
      }
      init.set(integration, set)
    }
    setSelected(init)
    setDirty(new Set())
    setExpanded(new Set())
    setSearch('')
  }, [open, settings, catalogByIntegration])

  const groups = useMemo<ProviderGroupData[]>(() => {
    return Array.from(catalogByIntegration, ([name, models]) => {
      const isOpenRouter = name === 'openrouter'
      const map = new Map<string, Candidate>()
      for (const model of models) {
        const replacementName =
          model.status !== 'healthy' && model.replacementId
            ? replacementNames.get(model.replacementId) ?? model.replacementId
            : null
        map.set(model.modelId, {
          id: model.modelId,
          label: model.modelDisplayName,
          custom: false,
          status: model.status,
          replacementName,
        })
      }
      // Selected custom slugs absent from the catalog list (e.g. OpenRouter
      // passthrough slugs). These are always healthy — only catalog models
      // carry a status.
      for (const [id, entry] of selected.get(name) ?? []) {
        if (!map.has(id)) {
          map.set(id, { id, label: entry.display_name || id, sub: id, custom: true, status: 'healthy' })
        }
      }
      return {
        name,
        displayName: models[0].integrationDisplayName,
        isOpenRouter,
        allowCustom: name !== 'local_model',
        candidates: Array.from(map.values()),
      }
    })
  }, [catalogByIntegration, replacementNames, selected])

  const query = search.trim().toLowerCase()

  const toggleModel = (integration: string, candidate: Candidate) => {
    setSelected(prev => {
      const next = new Map(prev)
      const set = new Map(next.get(integration) ?? [])
      if (set.has(candidate.id)) set.delete(candidate.id)
      else {
        set.set(candidate.id, {
          id: candidate.id,
          display_name: candidate.label !== candidate.id ? candidate.label : undefined,
        })
      }
      next.set(integration, set)
      return next
    })
    setDirty(prev => new Set(prev).add(integration))
  }

  const addCustom = (integration: string, slug: string, label: string) => {
    setSelected(prev => {
      const next = new Map(prev)
      const set = new Map(next.get(integration) ?? [])
      set.set(slug, { id: slug, display_name: label || undefined })
      next.set(integration, set)
      return next
    })
    setDirty(prev => new Set(prev).add(integration))
    setExpanded(prev => new Set(prev).add(integration))
  }

  const totalSelected = useMemo(() => {
    let n = 0
    for (const set of selected.values()) n += set.size
    return n
  }, [selected])

  const save = async () => {
    if (dirty.size === 0) {
      onOpenChange(false)
      return
    }
    setSaving(true)
    try {
      await Promise.all(
        Array.from(dirty).map(integration =>
          organizationsAPI.putLlmModelVisibility({
            integration_name: integration,
            models: Array.from(selected.get(integration)?.values() ?? []),
          })
        )
      )
      invalidateOrgSettings()
      toast.success(`Updated visible models for ${dirty.size} provider${dirty.size > 1 ? 's' : ''}`)
      onOpenChange(false)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to save model visibility')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg gap-3">
        <DialogHeader className="gap-1">
          <DialogTitle className="text-sm">Manage visible models</DialogTitle>
          <DialogDescription className="text-xs leading-relaxed">
            Choose which models appear in the dropdown, per provider — everyone in the
            organization shares this set. Unchecking all of a provider resets it to the default.
          </DialogDescription>
        </DialogHeader>

        <div className="relative">
          <Search
            size={14}
            strokeWidth={1.5}
            aria-hidden
            className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-(--text-muted)"
          />
          <Input
            value={search}
            onChange={e => setSearch(e.target.value)}
            placeholder="Search models across all providers…"
            aria-label="Search models"
            className="h-8 pl-8 text-xs"
          />
        </div>

        <div className="-mr-1 max-h-[360px] space-y-1.5 overflow-y-auto pr-1">
          {groups.map(group => {
            const set = selected.get(group.name) ?? new Map<string, VisibilityModel>()
            const rows = query
              ? group.candidates.filter(c => `${c.label} ${c.id}`.toLowerCase().includes(query))
              : group.candidates
            // While searching, reveal any group that has matches; otherwise honor expand state.
            const isOpen = query ? rows.length > 0 : expanded.has(group.name)

            return (
              <ProviderGroup
                key={group.name}
                group={group}
                rows={rows}
                isOpen={isOpen}
                selectedSet={set}
                searching={!!query}
                onToggleExpand={() =>
                  setExpanded(prev => {
                    const next = new Set(prev)
                    if (next.has(group.name)) next.delete(group.name)
                    else next.add(group.name)
                    return next
                  })
                }
                onToggleModel={candidate => toggleModel(group.name, candidate)}
                onAddCustom={(slug, label) => addCustom(group.name, slug, label)}
              />
            )
          })}
        </div>

        <DialogFooter className="items-center gap-2 sm:gap-2">
          <span className="mr-auto self-center text-xs text-(--text-secondary) tabular-nums">
            {totalSelected} model{totalSelected === 1 ? '' : 's'} selected
            {dirty.size > 0 && ` · ${dirty.size} changed`}
          </span>
          <Button type="button" variant="ghost" size="sm" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button type="button" size="sm" onClick={save} disabled={saving || dirty.size === 0}>
            {saving ? (
              <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" />
            ) : (
              'Save'
            )}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function ProviderGroup({
  group,
  rows,
  isOpen,
  selectedSet,
  searching,
  onToggleExpand,
  onToggleModel,
  onAddCustom,
}: {
  group: ProviderGroupData
  rows: Candidate[]
  isOpen: boolean
  selectedSet: Map<string, VisibilityModel>
  searching: boolean
  onToggleExpand: () => void
  onToggleModel: (candidate: Candidate) => void
  onAddCustom: (slug: string, label: string) => void
}) {
  const customFieldId = useId()
  const [customSlug, setCustomSlug] = useState('')
  const [customLabel, setCustomLabel] = useState('')

  const submitCustom = () => {
    const slug = customSlug.trim()
    if (!slug) return
    onAddCustom(slug, customLabel.trim())
    setCustomSlug('')
    setCustomLabel('')
  }

  return (
    <div
      className={cn(
        'overflow-hidden rounded-lg border transition-colors duration-150',
        isOpen ? 'border-border bg-(--bg-surface)' : 'border-fill-2'
      )}
    >
      <button
        type="button"
        onClick={onToggleExpand}
        // While searching the group is forced open; the chevron is not actionable.
        disabled={searching}
        aria-expanded={isOpen}
        className={cn(
          'flex w-full items-center gap-2 px-2.5 py-2 text-left transition-colors duration-150',
          'focus-visible:outline-hidden focus-visible:bg-fill-2',
          !searching && 'hover:bg-fill-2'
        )}
      >
        <ChevronRight
          size={12}
          strokeWidth={1.5}
          aria-hidden
          className={cn(
            'shrink-0 text-(--text-muted) transition-transform duration-150',
            isOpen && 'rotate-90'
          )}
        />
        <IntegrationLogo
          name={group.name}
          displayName={group.displayName}
          className="w-4! h-4!"
        />
        <span className="truncate text-xs font-medium text-(--text-primary)">
          {group.displayName}
        </span>
        <span className="ml-auto shrink-0 text-xs text-(--text-secondary) tabular-nums">
          {selectedSet.size} visible
        </span>
      </button>

      {isOpen && (
        <div className="border-t border-fill-2 p-1">
          {rows.length === 0 && (
            <div className="px-2 py-1.5 text-xs text-(--text-secondary)">No models found.</div>
          )}
          {rows.map(candidate => {
            const checked = selectedSet.has(candidate.id)
            return (
              <button
                key={candidate.id}
                type="button"
                onClick={() => onToggleModel(candidate)}
                aria-pressed={checked}
                className="menu-item flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left"
              >
                <div className="flex min-w-0 flex-col">
                  <span className="flex min-w-0 items-center gap-1.5">
                    <span className="truncate text-xs">{candidate.label}</span>
                    {candidate.status !== 'healthy' && (
                      <ModelStatusBadge
                        status={candidate.status}
                        replacementName={candidate.replacementName}
                        className="shrink-0"
                      />
                    )}
                  </span>
                  {candidate.sub && (
                    <span className="truncate font-mono text-xs text-(--text-secondary)">
                      {candidate.sub}
                    </span>
                  )}
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                  {candidate.custom && (
                    <span className="rounded bg-fill-2 px-1 py-0.5 text-2xs uppercase tracking-wider text-(--text-muted)">
                      custom
                    </span>
                  )}
                  <span
                    className={cn(
                      'flex size-4 items-center justify-center rounded border transition-colors duration-150',
                      checked
                        ? 'border-primary bg-primary text-primary-foreground'
                        : 'border-border'
                    )}
                  >
                    {checked && <Check size={12} strokeWidth={2} aria-hidden />}
                  </span>
                </div>
              </button>
            )
          })}

          {group.allowCustom && !searching && (
            <div className="mt-1 border-t border-fill-2 px-1 pt-2">
              <div className="flex items-end gap-2">
                <div className="flex-1 space-y-1">
                  <label htmlFor={`${customFieldId}-slug`} className="text-xs text-(--text-secondary)">Custom model slug</label>
                  <Input
                    id={`${customFieldId}-slug`}
                    value={customSlug}
                    onChange={e => setCustomSlug(e.target.value)}
                    placeholder="anthropic/my-ft-model"
                    className="h-7 text-xs placeholder:font-mono"
                    onKeyDown={e => {
                      if (e.key === 'Enter') {
                        e.preventDefault()
                        submitCustom()
                      }
                    }}
                  />
                </div>
                <div className="flex-1 space-y-1">
                  <label htmlFor={`${customFieldId}-label`} className="text-xs text-(--text-secondary)">Label (optional)</label>
                  <Input
                    id={`${customFieldId}-label`}
                    value={customLabel}
                    onChange={e => setCustomLabel(e.target.value)}
                    placeholder="My fine-tune"
                    className="h-7 text-xs"
                  />
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={submitCustom}
                  disabled={!customSlug.trim()}
                  className="h-7"
                  aria-label="Add custom model"
                >
                  <Plus size={14} strokeWidth={1.5} />
                </Button>
              </div>
              {group.isOpenRouter && (
                <a
                  href="https://openrouter.ai/models"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-1.5 inline-flex items-center gap-1 text-xs text-primary hover:underline"
                >
                  <ExternalLink size={12} strokeWidth={1.5} aria-hidden />
                  Find model slugs on openrouter.ai
                </a>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export default ManageModelsDialog
