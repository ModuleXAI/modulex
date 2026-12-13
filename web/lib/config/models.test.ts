import { describe, expect, test } from 'bun:test'
import type { Model, OrganizationLLMsResponse } from '@/lib/types/models'
import { modelsWithStatus, validateModel } from './models'

const entry = {
  id: 'fixture', display_name: 'Offline', name: 'Offline', provider: 'Local model',
  provider_id: 'openai', integration_name: 'local_model', integration_display_name: 'Local model',
} satisfies Model

function response(active: Model[], inactive: Model[]): OrganizationLLMsResponse {
  return {
    success: true, total: active.length + inactive.length,
    active_llm_total: active.length, inactive_llm_total: inactive.length,
    active_llms: active, inactive_llms: inactive,
  }
}

describe('workspace model catalog', () => {
  test('an empty workspace does not activate any provider', () => {
    expect(modelsWithStatus(response([], []))).toEqual({ all: [], active: [], inactive: [] })
  })

  test('keeps the configured local provider separate from unavailable models', () => {
    const other = { ...entry, integration_name: 'openai', status: 'deprecated' as const }
    const models = modelsWithStatus(response([entry], [other]))
    expect(models.active).toEqual([entry])
    expect(models.inactive).toEqual([other])
    expect(models.all).toEqual([entry, other])
  })

  test('requires the integration identity used by model selection', () => {
    expect(validateModel({ ...entry, integration_name: undefined })).toBe(false)
    expect(validateModel(null)).toBe(false)
    expect(() => modelsWithStatus({ ...response([], []), success: false })).toThrow()
  })
})
