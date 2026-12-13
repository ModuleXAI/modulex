// Modified for the self-hosted version of ModuleX.
/**
 * Resolve the model vendor from the routed slug before trying the integration
 * name. An OpenAI-compatible gateway can route to another vendor's model.
 */

/**
 * Canonical vendor ids, spelled the way `defaultProviderIconName` expects
 * (`google` → `modulex:google-themed`). Values are the id used for the icon
 * lookup, so `google` maps to `gemini`: the icon set ships Google's AI brand
 * mark, not the corporate one.
 */
const VENDOR_ALIASES: Record<string, string> = {
  anthropic: 'anthropic',
  claude: 'anthropic',
  openai: 'openai',
  'open-ai': 'openai',
  google: 'gemini',
  'google-vertex': 'gemini',
  'google-ai-studio': 'gemini',
  gemini: 'gemini',
  gemma: 'gemini',
  xai: 'xai',
  'x-ai': 'xai',
  grok: 'xai',
  amazon: 'amazon',
  meta: 'meta',
  'meta-llama': 'meta',
  mistral: 'mistral',
  mistralai: 'mistral',
  deepseek: 'deepseek',
  qwen: 'qwen',
  alibaba: 'qwen',
  cohere: 'cohere',
  perplexity: 'perplexity',
}

/**
 * Model-name families, checked when no namespace or provider name identified
 * the vendor. Order matters: first match wins.
 */
const VENDOR_FAMILIES: ReadonlyArray<readonly [RegExp, string]> = [
  [/claude/, 'anthropic'],
  [/gemini|gemma/, 'gemini'],
  [/grok/, 'xai'],
  [/gpt|codex|\bo[1-9]\b|text-embedding/, 'openai'],
  [/llama/, 'meta'],
  [/mi[sx]tral|magistral|devstral/, 'mistral'],
  [/deepseek/, 'deepseek'],
  [/qwen/, 'qwen'],
  [/command-[ar]|rerank/, 'cohere'],
  [/sonar/, 'perplexity'],
]

/** Integrations whose own icon lives under a different id in the icon set. */
const INTEGRATION_ICON_ALIASES: Record<string, string> = {
  bedrock: 'aws',
}

/**
 * Reads the upstream slug a gateway forwards (`body_extra.model`). Returns null
 * for absent/malformed values rather than throwing — this is untrusted wire data.
 */
export function readRoutedModelSlug(bodyExtra: unknown): string | null {
  if (!bodyExtra || typeof bodyExtra !== 'object') return null
  const slug = (bodyExtra as { model?: unknown }).model
  return typeof slug === 'string' && slug.length > 0 ? slug : null
}

/**
 * Extracts a vendor from a namespaced slug: `anthropic/claude-sonnet-4.6` and
 * `anthropic.claude-sonnet-4-6` both yield `anthropic`.
 *
 * The namespace is only honoured when it is a known vendor, which keeps
 * dotted version numbers from being mistaken for one — `gpt-5.5` splits to
 * `gpt-5`, which no alias claims, so the caller falls through to the next
 * signal instead of inventing a `gpt-5` vendor.
 */
function vendorFromNamespace(slug: string | null | undefined): string | null {
  if (!slug) return null
  const separator = slug.search(/[/.]/)
  if (separator <= 0) return null
  return VENDOR_ALIASES[slug.slice(0, separator).toLowerCase()] ?? null
}

function vendorFromProviderName(name: string | null | undefined): string | null {
  if (!name) return null
  const key = name.toLowerCase().replace(/\s+/g, '-')
  return VENDOR_ALIASES[key] ?? null
}

function vendorFromFamily(...names: Array<string | null | undefined>): string | null {
  const haystack = names.filter(Boolean).join(' ').toLowerCase()
  if (!haystack) return null
  for (const [pattern, vendor] of VENDOR_FAMILIES) {
    if (pattern.test(haystack)) return vendor
  }
  return null
}

/** The subset of a normalized model this resolver reads. */
export interface ModelVendorSignals {
  /** Upstream slug the serving gateway forwards, from `body_extra.model`. */
  routedModelSlug?: string | null
  modelId: string
  modelName?: string | null
  modelDisplayName?: string | null
  /** Catalog `provider` display name — a vendor for some integrations, a gateway for others. */
  providerName?: string | null
}

/**
 * Best-effort vendor id for a model, or null when nothing identifies one.
 *
 * Signals, most trustworthy first:
 *   1. `body_extra.model` namespace — what the gateway actually calls upstream.
 *   2. The model id's own namespace — OpenRouter ids are already `vendor/model`.
 *   3. The catalog `provider` display name — correct for direct integrations.
 *   4. The model name's family (claude / gpt / gemini / grok / …).
 *
 * Returning null is meaningful: the caller keeps its previous fallback rather
 * than guessing, so an unrecognised model degrades to today's behaviour.
 */
export function resolveModelVendorId(model: ModelVendorSignals): string | null {
  return (
    vendorFromNamespace(model.routedModelSlug) ??
    vendorFromNamespace(model.modelId) ??
    vendorFromProviderName(model.providerName) ??
    vendorFromFamily(model.modelId, model.modelName, model.modelDisplayName)
  )
}

/**
 * Icon id for an integration (the gateway itself), used by provider/group rows
 * where the label names the integration rather than a model.
 */
export function resolveIntegrationIconId(integrationName: string): string {
  return INTEGRATION_ICON_ALIASES[integrationName.toLowerCase()] ?? integrationName
}
