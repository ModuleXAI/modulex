import modulexIcons from './modulex.json'

export const PLACEHOLDER_ICON = 'lucide:blocks'

// Allow underscores in the name portion (manifests may use snake_case).
// We normalize underscores to dashes inside resolveIconName before lookup.
const ICONIFY_NAME_RE = /^[a-z][a-z0-9-]*:[a-z0-9_-]+$/

// Sync membership test for the locally-bundled modulex: set.
// Built from modulex.json at module load — no Iconify internal lookup needed.
const MODULEX_ICON_NAMES = new Set(Object.keys(modulexIcons.icons))

export function isLocalModulexIcon(iconName: string): boolean {
  if (!iconName.startsWith('modulex:')) return false
  return MODULEX_ICON_NAMES.has(iconName.slice('modulex:'.length))
}

/**
 * Convention-based fallback Iconify name for a tool/provider when the
 * backend doesn't supply an explicit `logo` field. Useful for LLM provider
 * lists where the model record carries only the integration name.
 *
 * Example:
 *   defaultProviderIconName("openai")        → "modulex:openai-themed"
 *   defaultProviderIconName("jina_ai")       → "modulex:jina-ai-themed"
 */
export function defaultProviderIconName(name: string): string {
  return `modulex:${name.toLowerCase().replace(/_/g, '-')}-themed`
}

/**
 * True when both theme variants of a provider's conventional icon are bundled
 * locally. Callers use this to decide between a more accurate icon id and a
 * fallback: picking an id the set doesn't carry would render the placeholder,
 * which is worse than a less precise but real logo.
 *
 * Example:
 *   hasLocalProviderIcon("anthropic") → true   (anthropic-dark + anthropic-light)
 *   hasLocalProviderIcon("qwen")      → false  (not built yet)
 */
export function hasLocalProviderIcon(name: string): boolean {
  const base = defaultProviderIconName(name).replace(/-themed$/, '')
  return isLocalModulexIcon(`${base}-dark`) && isLocalModulexIcon(`${base}-light`)
}

/**
 * Extracts the provider/integration identifier from an Iconify-shaped
 * logo string. The format is `prefix:NAME[-variant]`; we take the
 * portion after `:` and stop at the first `-`.
 *
 * Used for LLM provider rendering where the backend supplies a logo
 * field like `modulex:openai-themed` and we want to derive the canonical
 * provider id (`openai`) for downstream lookups.
 *
 * Examples:
 *   providerIdFromIconifyLogo("modulex:openai-themed") → "openai"
 *   providerIdFromIconifyLogo("modulex:slack-dark")    → "slack"
 *   providerIdFromIconifyLogo("logos:slack-icon")      → "slack"
 *   providerIdFromIconifyLogo("modulex:firecrawl")     → "firecrawl"
 *   providerIdFromIconifyLogo("https://...") | null    → null
 */
export function providerIdFromIconifyLogo(
  logo: string | null | undefined
): string | null {
  if (!logo || !isIconifyName(logo)) return null
  const afterColon = logo.slice(logo.indexOf(':') + 1)
  const dashIdx = afterColon.indexOf('-')
  return dashIdx === -1 ? afterColon : afterColon.slice(0, dashIdx)
}

export function isIconifyName(value: string | null | undefined): value is string {
  if (!value) return false
  return ICONIFY_NAME_RE.test(value)
}

/**
 * Resolves a backend `logo` value into a renderable Iconify icon name.
 *
 * Behavior:
 *   - If `logo` isn't an Iconify-shaped string → placeholder
 *   - Normalizes underscore → dash in the name portion (catalog uses kebab-case)
 *   - Expands `-themed` suffix to `-dark` or `-light` based on the current theme
 *   - Otherwise returns the (normalized) Iconify name as-is
 *
 * Examples:
 *   resolveIconName("modulex:slack-themed", "dark")    → "modulex:slack-dark"
 *   resolveIconName("modulex:jina_ai-themed", "light") → "modulex:jina-ai-light"
 *   resolveIconName("modulex:firecrawl", "dark")       → "modulex:firecrawl"
 *   resolveIconName("logos:slack-icon", "dark")        → "logos:slack-icon"
 *   resolveIconName("https://...", "dark")             → PLACEHOLDER_ICON
 *   resolveIconName(null, "dark")                      → PLACEHOLDER_ICON
 */
export function resolveIconName(
  logo: string | null | undefined,
  theme: 'dark' | 'light' = 'dark'
): string {
  if (!isIconifyName(logo)) return PLACEHOLDER_ICON

  const colonIdx = logo.indexOf(':')
  const prefix = logo.slice(0, colonIdx)
  let name = logo.slice(colonIdx + 1)

  // Catalog stores names in kebab-case; normalize any snake_case from the manifest.
  name = name.replace(/_/g, '-')

  // -themed is a runtime hint: pick -dark or -light based on the active theme.
  if (name.endsWith('-themed')) {
    name = name.replace(/-themed$/, `-${theme}`)
  }

  return `${prefix}:${name}`
}
