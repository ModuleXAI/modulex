// Modified for the self-hosted version of ModuleX.
import { describe, expect, test } from 'bun:test'

import {
  readRoutedModelSlug,
  resolveIntegrationIconId,
  resolveModelVendorId,
} from './model-vendor'

describe('readRoutedModelSlug', () => {
  test('reads body_extra.model', () => {
    expect(readRoutedModelSlug({ model: 'anthropic/claude-sonnet-4.6' })).toBe(
      'anthropic/claude-sonnet-4.6'
    )
  })

  test('returns null for absent or malformed wire values', () => {
    expect(readRoutedModelSlug(null)).toBeNull()
    expect(readRoutedModelSlug(undefined)).toBeNull()
    expect(readRoutedModelSlug({})).toBeNull()
    expect(readRoutedModelSlug({ model: '' })).toBeNull()
    expect(readRoutedModelSlug({ model: 42 })).toBeNull()
    expect(readRoutedModelSlug('anthropic/claude')).toBeNull()
  })
})

describe('resolveModelVendorId', () => {
  // Rows below mirror real entries in the backend's llm_providers manifests.
  test('reads the vendor through the OpenRouter gateway', () => {
    expect(
      resolveModelVendorId({
        routedModelSlug: 'anthropic/claude-sonnet-4.6',
        modelId: 'anthropic/claude-sonnet-4.6',
        modelName: 'Claude Sonnet 4.6',
        providerName: 'OpenRouter',
      })
    ).toBe('anthropic')

    expect(
      resolveModelVendorId({
        routedModelSlug: 'openai/gpt-5.5',
        modelId: 'openai/gpt-5.5',
        modelName: 'GPT 5.5',
        providerName: 'OpenRouter',
      })
    ).toBe('openai')
  })

  test('reads the vendor through the ModulexAI gateway', () => {
    expect(
      resolveModelVendorId({
        routedModelSlug: 'anthropic/claude-sonnet-4.6',
        modelId: 'claude-sonnet-4.6',
        modelName: 'Claude Sonnet 4.6',
        providerName: 'Anthropic',
      })
    ).toBe('anthropic')

    // The gateway `bedrock-*` rows claim provider "OpenRouter"; the routed
    // slug is what makes them resolve correctly.
    expect(
      resolveModelVendorId({
        routedModelSlug: 'anthropic/claude-haiku-4.5',
        modelId: 'bedrock-claude-haiku-4.5',
        modelName: 'Claude Haiku 4.5 (Bedrock)',
        providerName: 'OpenRouter',
      })
    ).toBe('anthropic')
  })

  test('reads the vendor through Bedrock dot-namespaced slugs', () => {
    expect(
      resolveModelVendorId({
        routedModelSlug: 'anthropic.claude-sonnet-4-6',
        modelId: 'bedrock-claude-sonnet-4.6',
        providerName: 'AWS Bedrock',
      })
    ).toBe('anthropic')

    expect(
      resolveModelVendorId({
        routedModelSlug: 'google.gemma-3-27b-it',
        modelId: 'bedrock-gemma-3-27b',
        providerName: 'AWS Bedrock',
      })
    ).toBe('gemini')
  })

  test('keeps direct integrations on their own vendor', () => {
    expect(
      resolveModelVendorId({
        routedModelSlug: 'claude-opus-4-7',
        modelId: 'claude-opus-4.7',
        providerName: 'Anthropic',
      })
    ).toBe('anthropic')

    expect(
      resolveModelVendorId({
        routedModelSlug: 'gpt-5.5',
        modelId: 'gpt-5.5',
        providerName: 'OpenAI',
      })
    ).toBe('openai')

    expect(
      resolveModelVendorId({
        routedModelSlug: 'gemini-2.5-flash',
        modelId: 'gemini-2.5-flash',
        providerName: 'Gemini',
      })
    ).toBe('gemini')

    expect(
      resolveModelVendorId({
        routedModelSlug: 'grok-4-0709',
        modelId: 'grok-4-0709',
        providerName: 'xAI',
      })
    ).toBe('xai')
  })

  test('does not mistake a dotted version for a namespace', () => {
    // "gpt-5.5" splits to "gpt-5", which is not a vendor — the provider name
    // has to carry it instead.
    expect(
      resolveModelVendorId({ routedModelSlug: 'gpt-5.5', modelId: 'gpt-5.5' })
    ).toBe('openai')
    expect(
      resolveModelVendorId({
        routedModelSlug: 'gemini-2.5-pro',
        modelId: 'gemini-2.5-pro',
      })
    ).toBe('gemini')
  })

  test('falls back to the model family when nothing else identifies a vendor', () => {
    expect(
      resolveModelVendorId({ modelId: 'some-claude-thing', providerName: 'Acme Gateway' })
    ).toBe('anthropic')
    expect(resolveModelVendorId({ modelId: 'text-embedding-3-large' })).toBe('openai')
    expect(resolveModelVendorId({ modelId: 'llama-3.1-70b' })).toBe('meta')
  })

  test('returns null when no signal identifies a vendor', () => {
    expect(
      resolveModelVendorId({ modelId: 'internal-router-v2', providerName: 'Acme Gateway' })
    ).toBeNull()
  })
})

describe('resolveIntegrationIconId', () => {
  test('passes integrations through by name', () => {
    expect(resolveIntegrationIconId('openrouter')).toBe('openrouter')
    expect(resolveIntegrationIconId('local_model')).toBe('local_model')
  })

  test('aliases integrations whose icon ships under another id', () => {
    expect(resolveIntegrationIconId('bedrock')).toBe('aws')
  })
})
