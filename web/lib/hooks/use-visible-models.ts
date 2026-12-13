'use client'

import { useMemo } from 'react'
import { useOrgSettings } from '@/hooks/use-org-settings'
import {
  stripTrailingParenthetical,
  type NormalizedModel,
} from '@/lib/hooks/use-model-picker'
import type { VisibilityModel } from '@/types/organization-settings'

/**
 * Visibility-aware model composition.
 *
 * The effective dropdown for an integration is its `llm_model_visibility` list when set,
 * else the catalog default. For a visibility entry whose `id` matches a catalog model we
 * reuse the catalog model (full metadata), optionally overriding the label; for a custom
 * slug with no catalog match we synthesize a minimal model from the entry's `display_name`
 * (the runtime passes unknown slugs straight through). This layer sits above
 * `useModelPicker`, which stays source-agnostic.
 */

function customModel(
  integrationName: string,
  entry: VisibilityModel,
  meta: NormalizedModel | undefined
): NormalizedModel {
  const providerId = meta?.providerId ?? integrationName
  const label = entry.display_name?.trim() || entry.id
  return {
    id: `${integrationName}:${providerId}:${entry.id}`,
    modelId: entry.id,
    modelName: label,
    shortModelName: stripTrailingParenthetical(label),
    modelDisplayName: label,
    providerId,
    providerName: meta?.providerName ?? integrationName,
    integrationName,
    integrationDisplayName: meta?.integrationDisplayName ?? integrationName,
    logo: meta?.logo ?? null,
    isEmbedding: false,
    status: 'healthy',
    replacementId: null,
    replacementDisplayName: null,
    isActive: true,
    isSelected: false,
  }
}

export function composeVisibleModels(
  catalog: NormalizedModel[],
  visibility: Record<string, VisibilityModel[]> | undefined
): NormalizedModel[] {
  if (!visibility || Object.keys(visibility).length === 0) return catalog

  const byIntegration = new Map<string, NormalizedModel[]>()
  for (const model of catalog) {
    const bucket = byIntegration.get(model.integrationName)
    if (bucket) bucket.push(model)
    else byIntegration.set(model.integrationName, [model])
  }

  const result: NormalizedModel[] = []
  const integrations = new Set<string>([
    ...byIntegration.keys(),
    ...Object.keys(visibility),
  ])

  for (const integration of integrations) {
    const catalogModels = byIntegration.get(integration) ?? []
    const vis = visibility[integration]
    // Absent or empty visibility ⇒ catalog default for this integration.
    if (!vis || vis.length === 0) {
      result.push(...catalogModels)
      continue
    }
    const byModelId = new Map(catalogModels.map(m => [m.modelId, m]))
    const meta = catalogModels[0]
    const visIds = new Set(vis.map(e => e.id))
    for (const entry of vis) {
      const known = byModelId.get(entry.id)
      if (!known) {
        result.push(customModel(integration, entry, meta))
        continue
      }
      const label = entry.display_name?.trim()
      result.push(
        label
          ? {
              ...known,
              modelName: label,
              shortModelName: stripTrailingParenthetical(label),
              modelDisplayName: label,
            }
          : known
      )
    }
    // Non-healthy catalog models survive visibility curation so a previously
    // saved deprecated/maintenance selection still resolves. The status filter
    // in useModelPicker keeps them out of new picks unless one is the current
    // selection, so this never widens what's offered.
    for (const model of catalogModels) {
      if (model.status !== 'healthy' && !visIds.has(model.modelId)) {
        result.push(model)
      }
    }
  }
  return result
}

export interface VisibleModelsResult {
  models: NormalizedModel[]
  /**
   * The active-id set to pass to `useModelPicker`. For integrations the org has curated
   * a visibility list for, every listed model (including custom slugs that have no
   * credential row) is intended to be selectable, so its id is unioned in. Integrations
   * on the catalog default keep the caller's credential-derived set. `undefined` (every
   * model active) is preserved.
   */
  activeIds: ReadonlySet<string> | undefined
}

/**
 * Wraps a normalized catalog with the org's visibility settings. Returns the catalog
 * unchanged until settings load (so pickers render immediately, then refine).
 */
export function useVisibleModels(
  catalog: NormalizedModel[],
  baseActiveIds?: ReadonlySet<string>
): VisibleModelsResult {
  const { data: settings } = useOrgSettings()
  return useMemo(() => {
    const visibility = settings?.llm_model_visibility
    const models = composeVisibleModels(catalog, visibility)
    if (!visibility || Object.keys(visibility).length === 0 || !baseActiveIds) {
      return { models, activeIds: baseActiveIds }
    }
    const augmented = new Set<string>(baseActiveIds)
    for (const model of models) {
      if (visibility[model.integrationName]) augmented.add(model.id)
    }
    return { models, activeIds: augmented }
  }, [catalog, settings?.llm_model_visibility, baseActiveIds])
}
