/**
 * Catalog health of a model. Absent on the wire ⇒ treat as `'healthy'`.
 * `deprecated`/`maintenance` models are hidden from new selections but the
 * backend still routes them to their `replacement_id` at execution time.
 */
export type ModelStatus = 'healthy' | 'maintenance' | 'deprecated'

export interface Model {
  id: string
  name: string // UI'da kullanılıyor
  display_name: string // Backend'den geliyor
  provider: string
  body_extra?: object | null
  headers_extra?: object | null
  provider_id: string
  integration_name: string // Logo için kullanılacak
  integration_display_name: string // Kategori ismi için kullanılacak
  // Per-model metadata is optional: deprecated/routing-stub catalog entries
  // omit it, and the FE must not drop them from the data on that basis.
  max_input_tokens?: number
  max_output_tokens?: number
  description?: string
  data_freshness?: string
  intelligence?: number
  speed?: number
  supports_vision?: boolean
  is_embedding?: boolean // Embedding modeli mi?
  input_usd_per_1m_tokens?: number
  output_usd_per_1m_tokens?: number
  default_credential_display_name?: string
  status?: ModelStatus // absent ⇒ healthy
  replacement_id?: string | null // model id requests route to when not healthy
}

export interface OrganizationLLMsResponse {
  success: boolean
  total: number
  active_llm_total: number
  inactive_llm_total: number
  active_llms: Model[]
  inactive_llms: Model[]
}
