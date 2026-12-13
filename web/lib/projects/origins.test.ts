// Modified for the self-hosted version of ModuleX.
import { describe, expect, test } from 'bun:test'
import { normalizeOrigin, projectHostname, validateOrigin } from './origins'

describe('validateOrigin', () => {
  test('accepts scheme + host, with or without a port', () => {
    expect(validateOrigin('https://app.example.com')).toBeNull()
    expect(validateOrigin('http://localhost:3000')).toBeNull()
    expect(validateOrigin('https://app.example.com/')).toBeNull()
  })

  test('rejects a wildcard with an explanation', () => {
    expect(validateOrigin('*')).toContain('wildcard')
  })

  test('rejects a bare host or a non-http scheme', () => {
    expect(validateOrigin('app.example.com')).toBe(
      'Enter a full origin, for example https://app.example.com'
    )
    expect(validateOrigin('ftp://example.com')).toBe('Origin must start with https:// or http://')
  })

  test('rejects anything past the origin', () => {
    expect(validateOrigin('https://example.com/app')).toBe(
      'Origin must not include a path, query or fragment'
    )
    expect(validateOrigin('https://example.com?a=1')).toBe(
      'Origin must not include a path, query or fragment'
    )
    expect(validateOrigin('https://user:pw@example.com')).toBe(
      'Origin must not include credentials'
    )
  })
})

describe('normalizeOrigin', () => {
  test('drops the trailing slash and keeps an explicit port', () => {
    expect(normalizeOrigin('https://app.example.com/')).toBe('https://app.example.com')
    expect(normalizeOrigin('http://localhost:3000')).toBe('http://localhost:3000')
  })

  test('drops the default port the URL parser elides', () => {
    expect(normalizeOrigin('https://example.com:443')).toBe('https://example.com')
  })
})

describe('projectHostname', () => {
  test('extracts the host from a full base URL', () => {
    expect(projectHostname('https://acme2482385.modulex.example')).toBe('acme2482385.modulex.example')
  })

  test('tolerates a bare hostname', () => {
    expect(projectHostname('acme2482385.modulex.example')).toBe('acme2482385.modulex.example')
  })

  test('is null when the environment has no projects apex', () => {
    expect(projectHostname(null)).toBeNull()
  })
})
