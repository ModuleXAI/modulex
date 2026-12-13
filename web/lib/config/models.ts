// Modified for the self-hosted version of ModuleX.

import type { Model, OrganizationLLMsResponse } from '@/lib/types/models'

// Keep only structural identity required: id + provider_id + integration_name
// compose the unique picker key, provider/integration_display_name + a
// name/display_name render and group it. Rich per-model metadata (tokens,
// speed, intelligence, description, data_freshness, supports_vision) is
// OPTIONAL — deprecated/routing-stub entries legitimately omit it, and
// dropping them here would make a saved deprecated selection vanish from the
// pickers and the manage-models dialog. The UI already treats that metadata as
// optional (guarded reads / `?? 0`).
export function validateModel(value: unknown): value is Model {
  if (!value || typeof value !== 'object') return false
  const model = value as Partial<Model>
  return (
    typeof model?.id === 'string' &&
    (typeof model?.name === 'string' || typeof model?.display_name === 'string') &&
    typeof model?.provider === 'string' &&
    typeof model?.provider_id === 'string' &&
    typeof model?.integration_name === 'string' &&
    typeof model?.integration_display_name === 'string'
  )
}

export interface ModelsWithStatus {
  all: Model[]
  active: Model[]
  inactive: Model[]
}

export function modelsWithStatus(data: OrganizationLLMsResponse): ModelsWithStatus {
  if (!data?.success || !Array.isArray(data.active_llms) || !Array.isArray(data.inactive_llms)) {
    throw new Error('Invalid model catalog')
  }
  const unpack = (items: Model[]) => items.filter(validateModel).map(model => ({
    ...model, name: model.display_name || model.name,
  }))
  const active = unpack(data.active_llms)
  const inactive = unpack(data.inactive_llms)
  return { all: [...active, ...inactive], active, inactive }
}
