import type { ComposerLLMConfig } from '@/lib/types/composer'

/**
 * Per-org LLM preferences, stored backend-side in `organizations.settings` (JSONB)
 * and reached via /api/organizations/settings.
 *
 * - `llm_model_visibility[integration]` — the exact set of models the org wants in the
 *   dropdown for that integration. Each entry is `{ id, display_name? }` where `id` is the
 *   slug used at runtime (a catalog model id like `gpt-5.5`, or a custom OpenRouter slug
 *   like `anthropic/my-ft-model`). Absent integration ⇒ fall back to the catalog default.
 * - `composer_llm` — the org's default composer model (replaces the old per-user cookie).
 */
export interface VisibilityModel {
  id: string
  display_name?: string
}

export interface OrgSettings {
  llm_model_visibility: Record<string, VisibilityModel[]>
  composer_llm: ComposerLLMConfig | null
}

export interface PutLlmModelVisibilityRequest {
  integration_name: string
  /** Full desired list. An empty array resets the integration to its catalog default. */
  models: VisibilityModel[]
}

export interface PutLlmModelVisibilityResponse {
  llm_model_visibility: Record<string, VisibilityModel[]>
}

export interface PutComposerLlmRequest {
  integration_name: string
  provider_id: string
  model_id: string
  credential_id?: string
}

export interface PutComposerLlmResponse {
  composer_llm: ComposerLLMConfig | null
}
