import { describe, expect, test } from 'bun:test'
import { isValidSlug, suggestSlug, validateSlug } from './slug'

describe('validateSlug', () => {
  test('accepts the documented shape', () => {
    for (const slug of ['ac', 'acme', 'acme-prod', 'a1', 'a-1-b', 'a'.repeat(64)]) {
      expect(validateSlug(slug)).toBeNull()
    }
  })

  test('rejects anything that does not start with a letter', () => {
    expect(validateSlug('1acme')).toBe('Slug must start with a lowercase letter')
    expect(validateSlug('-acme')).toBe('Slug must start with a lowercase letter')
  })

  test('rejects length violations at both ends', () => {
    expect(validateSlug('a')).toBe('Slug must be at least 2 characters')
    expect(validateSlug('a'.repeat(65))).toBe('Slug must be at most 64 characters')
  })

  test('rejects uppercase, spaces and other punctuation', () => {
    const message = 'Slug can only contain lowercase letters, digits and hyphens'
    expect(validateSlug('acme Prod')).toBe(message)
    expect(validateSlug('acme prod')).toBe(message)
    expect(validateSlug('acme_prod')).toBe(message)
    // A leading capital trips the more specific first-character rule instead.
    expect(validateSlug('Acme')).toBe('Slug must start with a lowercase letter')
  })

  test('rejects hyphens that are not single separators', () => {
    expect(validateSlug('acme-')).toBe('Slug cannot end with a hyphen')
    expect(validateSlug('acme--prod')).toBe('Slug cannot contain consecutive hyphens')
  })

  test('names the field it is validating', () => {
    expect(validateSlug('', 'Endpoint name')).toBe('Endpoint name is required')
  })

  test('isValidSlug mirrors validateSlug', () => {
    expect(isValidSlug('acme-prod')).toBe(true)
    expect(isValidSlug('Acme')).toBe(false)
  })
})

describe('suggestSlug', () => {
  test('lowercases and collapses separators', () => {
    expect(suggestSlug('Acme Prod')).toBe('acme-prod')
    expect(suggestSlug('Acme   //  Prod')).toBe('acme-prod')
  })

  test('drops leading non-letters and trailing hyphens', () => {
    expect(suggestSlug('123 Acme')).toBe('acme')
    expect(suggestSlug('Acme!')).toBe('acme')
  })

  test('returns empty rather than inventing a slug', () => {
    expect(suggestSlug('日本語')).toBe('')
    expect(suggestSlug('1')).toBe('')
  })

  test('never suggests something validateSlug would reject', () => {
    for (const name of ['Acme Prod', 'My  API--Gateway', 'x9 test', 'Ünïcode name']) {
      const slug = suggestSlug(name)
      if (slug) expect(validateSlug(slug)).toBeNull()
    }
  })
})
