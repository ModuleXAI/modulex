/**
 * Headless model picker hook.
 *
 * The codebase ships six different model-picker UI components — chat
 * dropdown, composer dropdown, node selector, embedding selector
 * (full + compact), and an embedding config section. Each grew its own
 * grouping/filtering/selection logic. This hook centralizes that logic
 * so every UI surface can stay slim and focused on rendering.
 *
 * Design principles
 * -----------------
 * - Pure logic: no data fetching, no storage, no side effects. The caller
 *   supplies normalized models; the hook computes derived state.
 * - Source agnostic: works with `Model[]` (lib/types/models) AND
 *   `Provider[]` (lib/drafts/types) via the `normalize*` adapters.
 * - Stable references: every derived value is memoized so consumers can
 *   safely pass them into `React.memo` children and effect dependency
 *   arrays without thrashing.
 * - Type-safe: no `any`. NormalizedModel is the canonical contract.
 *
 * Usage
 * -----
 * ```ts
 * const normalized = useMemo(() => models.map(normalizeModel), [models])
 * const { groups, selectedModel } = useModelPicker({
 *   models: normalized,
 *   variant: 'chat',
 *   selectedId,
 *   activeIds: useMemo(
 *     () => new Set(activeModels.map(m => composeModelId(m))),
 *     [activeModels],
 *   ),
 * })
 * ```
 */

import { useMemo } from 'react'
import type { Provider, ProviderModel } from '@/lib/drafts/types'
import { readRoutedModelSlug } from '@/lib/models/model-vendor'
import type { Model, ModelStatus } from '@/lib/types/models'

// ─── Types ───────────────────────────────────────────────────────────────────

/**
 * The canonical model shape consumed by the hook. Adapt your backend type
 * via `normalizeModel` / `normalizeProviderModel`.
 */
export interface NormalizedModel {
  /** Composite identifier: `<integrationName>:<providerId>:<modelId>` */
  id: string
  modelId: string
  modelName: string
  /**
   * `modelName` with a trailing parenthetical (e.g. `(Bedrock)`, `(AWS)`)
   * stripped. Use this in compact UI (dropdown buttons, list items) where
   * horizontal space is tight. The full `modelName` should still be shown
   * in detail panels for clarity.
   */
  shortModelName: string
  modelDisplayName: string
  providerId: string
  providerName: string
  integrationName: string
  integrationDisplayName: string
  description?: string
  /** Backend-supplied Iconify name (e.g. `modulex:openai-themed`) when available. */
  logo?: string | null
  /**
   * Upstream model slug the serving integration forwards (`body_extra.model`),
   * e.g. `anthropic/claude-sonnet-4.6` for a Claude model sold through
   * OpenRouter. The most reliable vendor signal — see `resolveModelVendorId`.
   */
  routedModelSlug?: string | null
  isEmbedding: boolean
  supportsVision?: boolean
  maxInputTokens?: number
  maxOutputTokens?: number
  intelligence?: number
  speed?: number
  dataFreshness?: string
  inputUsdPer1mTokens?: number
  outputUsdPer1mTokens?: number
  embeddingDimension?: number
  /** Display name of the default credential bound to this model, if any. */
  defaultCredentialDisplayName?: string | null
  /** Catalog health. Defaults to `'healthy'` when the backend omits it. */
  status: ModelStatus
  /** When not healthy, the model id requests are routed to (raw backend id). */
  replacementId: string | null
  /**
   * Display name of the replacement model, resolved from the catalog by
   * `useModelPicker`. Null when healthy or when the replacement is unknown.
   */
  replacementDisplayName: string | null
  /** True when the user has a credential / active config for this model. */
  isActive: boolean
  /** True when this is the currently selected model. */
  isSelected: boolean
}

export interface ModelGroup {
  integrationName: string
  integrationDisplayName: string
  logo?: string | null
  models: NormalizedModel[]
  /** True when no model in this group has an active credential. */
  inactive: boolean
}

export type ModelPickerVariant = 'chat' | 'embedding' | 'all'

export interface UseModelPickerOptions {
  /**
   * Pre-normalized models. Build this with `normalizeModel` (for
   * `lib/types/models` Model) or `normalizeProviders` (for
   * `lib/drafts/types` Provider[]).
   */
  models: NormalizedModel[]
  /** What to filter by; defaults to 'chat'. */
  variant?: ModelPickerVariant
  /**
   * Set of composite ids that are "active" (have credentials). When
   * omitted, every model is considered active. Use a `Set` for O(1)
   * lookup — wrap construction in `useMemo` on the caller side.
   */
  activeIds?: ReadonlySet<string>
  /** Currently selected composite id, or null. */
  selectedId?: string | null
}

export interface UseModelPickerResult {
  /** Models grouped by integration (provider), preserving insertion order. */
  groups: ModelGroup[]
  /** Flattened, filtered, decorated model list. */
  models: NormalizedModel[]
  /** The model whose id matches `selectedId`, or null. */
  selectedModel: NormalizedModel | null
  /** True when filtering left zero models. */
  isEmpty: boolean
}

// ─── String helpers ──────────────────────────────────────────────────────────

/**
 * Removes a trailing parenthetical suffix from a name. Used to shorten
 * provider-deployment qualifiers in compact UI.
 *
 * Examples:
 *   stripTrailingParenthetical("Claude 3.5 Sonnet (Bedrock)") → "Claude 3.5 Sonnet"
 *   stripTrailingParenthetical("Llama 3.1 (AWS)")             → "Llama 3.1"
 *   stripTrailingParenthetical("GPT-4")                       → "GPT-4"
 */
export function stripTrailingParenthetical(name: string): string {
  return name.replace(/\s*\([^)]+\)\s*$/, '')
}

// ─── ID composition ──────────────────────────────────────────────────────────

/** Builds the canonical composite id used to identify a model uniquely. */
export function composeModelId(
  parts:
    | { integrationName: string; providerId: string; modelId: string }
    | { integration_name: string; provider_id: string; id?: string; modelId?: string }
): string {
  if ('integrationName' in parts) {
    return `${parts.integrationName}:${parts.providerId}:${parts.modelId}`
  }
  return `${parts.integration_name}:${parts.provider_id}:${parts.modelId ?? parts.id}`
}

// ─── Adapters ────────────────────────────────────────────────────────────────

/** Adapts a backend `Model` to `NormalizedModel`. */
export function normalizeModel(model: Model): NormalizedModel {
  return {
    id: `${model.integration_name}:${model.provider_id}:${model.id}`,
    modelId: model.id,
    modelName: model.name,
    shortModelName: stripTrailingParenthetical(model.name),
    modelDisplayName: model.display_name,
    providerId: model.provider_id,
    providerName: model.provider,
    integrationName: model.integration_name,
    integrationDisplayName: model.integration_display_name,
    description: model.description,
    logo: (model as Model & { logo?: string | null }).logo ?? null,
    routedModelSlug: readRoutedModelSlug(model.body_extra),
    isEmbedding: !!model.is_embedding,
    supportsVision: model.supports_vision,
    maxInputTokens: model.max_input_tokens,
    maxOutputTokens: model.max_output_tokens,
    intelligence: model.intelligence,
    speed: model.speed,
    dataFreshness: model.data_freshness,
    inputUsdPer1mTokens: model.input_usd_per_1m_tokens,
    outputUsdPer1mTokens: model.output_usd_per_1m_tokens,
    defaultCredentialDisplayName: model.default_credential_display_name ?? null,
    status: model.status ?? 'healthy',
    replacementId: model.replacement_id ?? null,
    replacementDisplayName: null,
    isActive: true,
    isSelected: false,
  }
}

/** Adapts a `(Provider, ProviderModel)` pair to `NormalizedModel`. */
export function normalizeProviderModel(
  provider: Provider,
  model: ProviderModel
): NormalizedModel {
  return {
    id: `${provider.name}:${model.provider_id}:${model.id}`,
    modelId: model.id,
    modelName: model.display_name,
    shortModelName: stripTrailingParenthetical(model.display_name),
    modelDisplayName: model.display_name,
    providerId: model.provider_id,
    providerName: model.provider,
    integrationName: provider.name,
    integrationDisplayName: provider.display_name,
    description: model.description,
    logo: provider.logo ?? null,
    routedModelSlug: readRoutedModelSlug(model.body_extra),
    isEmbedding: !!model.is_embedding,
    supportsVision: model.supports_vision,
    maxInputTokens: model.max_input_tokens,
    maxOutputTokens: model.max_output_tokens,
    intelligence: model.intelligence,
    speed: model.speed,
    dataFreshness: model.data_freshness,
    inputUsdPer1mTokens: model.input_usd_per_1m_tokens,
    outputUsdPer1mTokens: model.output_usd_per_1m_tokens,
    embeddingDimension: model.embedding_dimension,
    status: model.status ?? 'healthy',
    replacementId: model.replacement_id ?? null,
    replacementDisplayName: null,
    isActive: true,
    isSelected: false,
  }
}

/** Flattens `Provider[]` to `NormalizedModel[]`. */
export function normalizeProviders(providers: Provider[]): NormalizedModel[] {
  return providers.flatMap(provider =>
    provider.models.map(model => normalizeProviderModel(provider, model))
  )
}

// ─── Internal helpers (kept module-private) ──────────────────────────────────

function passesVariantFilter(
  model: NormalizedModel,
  variant: ModelPickerVariant
): boolean {
  if (variant === 'all') return true
  if (variant === 'embedding') return model.isEmbedding
  return !model.isEmbedding // 'chat'
}

// ─── Hook ────────────────────────────────────────────────────────────────────

export function useModelPicker({
  models,
  variant = 'chat',
  activeIds,
  selectedId = null,
}: UseModelPickerOptions): UseModelPickerResult {
  // `replacement_id` is a bare model id; resolve it to a display name once so
  // every non-healthy model can show "routes to <name>" without each consumer
  // re-deriving it. Keyed by modelId, first-seen wins.
  const replacementNames = useMemo<Map<string, string>>(() => {
    const map = new Map<string, string>()
    for (const model of models) {
      if (!map.has(model.modelId)) map.set(model.modelId, model.modelDisplayName)
    }
    return map
  }, [models])

  // Decorate + variant-filter in a single pass; memoize on inputs so React.memo
  // children downstream see stable references. Keeps every status here so the
  // selectedModel lookup below never loses a deprecated selection.
  const decoratedModels = useMemo<NormalizedModel[]>(() => {
    const result: NormalizedModel[] = []
    for (const model of models) {
      if (!passesVariantFilter(model, variant)) continue
      const isActive = activeIds ? activeIds.has(model.id) : true
      const isSelected = selectedId !== null && model.id === selectedId
      const replacementDisplayName =
        model.status !== 'healthy' && model.replacementId
          ? replacementNames.get(model.replacementId) ?? null
          : null
      // Only allocate a new object when derived state actually changes.
      if (
        model.isActive === isActive &&
        model.isSelected === isSelected &&
        model.replacementDisplayName === replacementDisplayName
      ) {
        result.push(model)
      } else {
        result.push({ ...model, isActive, isSelected, replacementDisplayName })
      }
    }
    return result
  }, [models, variant, activeIds, selectedId, replacementNames])

  // Selectable = healthy models, plus the currently-selected one even when it is
  // deprecated/maintenance (so a saved selection still renders and is offered
  // back to the picker). All other non-healthy models are hidden from new picks.
  const selectableModels = useMemo<NormalizedModel[]>(
    () => decoratedModels.filter(m => m.status === 'healthy' || m.isSelected),
    [decoratedModels]
  )

  // Group by integration, preserving first-seen ordering.
  const groups = useMemo<ModelGroup[]>(() => {
    const order: string[] = []
    const buckets = new Map<string, NormalizedModel[]>()
    for (const model of selectableModels) {
      const bucket = buckets.get(model.integrationName)
      if (bucket) {
        bucket.push(model)
      } else {
        buckets.set(model.integrationName, [model])
        order.push(model.integrationName)
      }
    }
    return order.map(integrationName => {
      const groupModels = buckets.get(integrationName)!
      const first = groupModels[0]
      return {
        integrationName,
        integrationDisplayName: first.integrationDisplayName,
        logo: first.logo,
        models: groupModels,
        inactive: groupModels.every(m => !m.isActive),
      }
    })
  }, [selectableModels])

  // Resolve against the full decorated list (not the selectable subset) so a
  // deprecated/maintenance selection always renders rather than throwing
  // "selected model not in list".
  const selectedModel = useMemo<NormalizedModel | null>(() => {
    if (selectedId === null) return null
    return decoratedModels.find(m => m.id === selectedId) ?? null
  }, [decoratedModels, selectedId])

  return {
    groups,
    models: selectableModels,
    selectedModel,
    isEmpty: selectableModels.length === 0,
  }
}
