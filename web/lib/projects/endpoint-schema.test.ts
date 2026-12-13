import { describe, expect, test } from 'bun:test'
import {
  buildSchemaPreviewParams,
  formatDefault,
  readRequestSchema,
  requestSchemaExample,
} from './endpoint-schema'

describe('formatDefault', () => {
  test('renders a plain string bare, the way it reads in prose', () => {
    expect(formatDefault('Turkish')).toBe('Turkish')
    expect(formatDefault('en-US')).toBe('en-US')
  })

  test('QUOTES an empty string — bare would render "defaults to" and trail off', () => {
    expect(formatDefault('')).toBe('""')
  })

  test('quotes a whitespace-only or padded string so the spacing is visible', () => {
    expect(formatDefault('   ')).toBe('"   "')
    expect(formatDefault(' Turkish ')).toBe('" Turkish "')
  })

  test('renders the falsy non-string defaults rather than swallowing them', () => {
    expect(formatDefault(false)).toBe('false')
    expect(formatDefault(0)).toBe('0')
    expect(formatDefault(null)).toBe('null')
  })

  test('renders structured defaults as JSON', () => {
    expect(formatDefault([])).toBe('[]')
    expect(formatDefault(['a', 'b'])).toBe('["a","b"]')
    expect(formatDefault({ depth: 2 })).toBe('{"depth":2}')
  })

  test('QUOTES strings that impersonate a non-string value', () => {
    // Bare, each of these would render identically to the value it mimics, and
    // the admin could not tell which one the endpoint substitutes.
    expect(formatDefault('null')).toBe('"null"')
    expect(formatDefault('0')).toBe('"0"')
    expect(formatDefault('true')).toBe('"true"')
    expect(formatDefault('false')).toBe('"false"')
    expect(formatDefault('[]')).toBe('"[]"')
    expect(formatDefault('{"a":1}')).toBe('"{\\"a\\":1}"')
    expect(formatDefault('"quoted"')).toBe('"\\"quoted\\""')
    expect(formatDefault('1998')).toBe('"1998"')
  })

  test('a quoted string is never mistaken for the value it mimics', () => {
    for (const real of [null, 0, true, false, [], { a: 1 }]) {
      const impersonator = formatDefault(JSON.stringify(real))
      expect(impersonator).not.toBe(formatDefault(real))
    }
  })

  test('leaves genuinely unambiguous strings bare', () => {
    // None of these parse as JSON, so none can collide with another type.
    for (const value of ['Turkish', 'en-US', 'NULL', 'True', 'Infinity', 'NaN', '1998a', '-']) {
      expect(formatDefault(value)).toBe(value)
    }
  })
})

describe('buildSchemaPreviewParams', () => {
  test('sends the pin only when the mode is pinned', () => {
    const params = buildSchemaPreviewParams({
      workflow_id: 'wf-1',
      binding_mode: 'pinned',
      pinned_deployment_id: 'dep-1',
    })
    expect(params.get('pinned_deployment_id')).toBe('dep-1')
    expect(params.get('binding_mode')).toBe('pinned')
  })

  test('DROPS a stale pin when the mode is live (400 pinned_deployment_not_allowed)', () => {
    const params = buildSchemaPreviewParams({
      workflow_id: 'wf-1',
      binding_mode: 'live',
      pinned_deployment_id: 'dep-1',
    })
    expect(params.has('pinned_deployment_id')).toBe(false)
    expect(params.get('binding_mode')).toBe('live')
  })

  test('omits the pin rather than sending an empty value', () => {
    for (const pin of [null, undefined, '']) {
      const params = buildSchemaPreviewParams({
        workflow_id: 'wf-1',
        binding_mode: 'pinned',
        pinned_deployment_id: pin,
      })
      expect(params.has('pinned_deployment_id')).toBe(false)
    }
  })

  test('always carries the workflow id', () => {
    expect(
      buildSchemaPreviewParams({ workflow_id: 'wf-1', binding_mode: 'live' }).get('workflow_id')
    ).toBe('wf-1')
  })
})

describe('readRequestSchema', () => {
  test('renders every served property, required or not', () => {
    const fields = readRequestSchema({
      type: 'object',
      properties: {
        query: { type: 'string', description: 'What to ask' },
        limit: { type: 'integer' },
      },
      required: ['query'],
      additionalProperties: false,
    })

    expect(fields).toEqual([
      {
        name: 'query',
        type: 'string',
        description: 'What to ask',
        required: true,
        hasDefault: false,
        defaultValue: undefined,
      },
      {
        name: 'limit',
        type: 'integer',
        description: undefined,
        required: false,
        hasDefault: false,
        defaultValue: undefined,
      },
    ])
  })

  test('an optional parameter is shown, not hidden', () => {
    const fields = readRequestSchema({ properties: { locale: { type: 'string' } } })
    expect(fields).toHaveLength(1)
    expect(fields[0]).toMatchObject({ name: 'locale', required: false })
  })

  test('surfaces the default that makes a parameter optional', () => {
    // The real staging shape: one string default, one EMPTY string default.
    const fields = readRequestSchema({
      type: 'object',
      properties: {
        language: { type: 'string', description: 'Report language', default: 'Turkish' },
        research_topic: { type: 'string', description: 'Topic', default: '' },
      },
      additionalProperties: false,
    })

    expect(fields[0]).toMatchObject({ required: false, hasDefault: true, defaultValue: 'Turkish' })
    expect(fields[1]).toMatchObject({ required: false, hasDefault: true, defaultValue: '' })
  })

  test('distinguishes an absent default from a falsy one', () => {
    const fields = readRequestSchema({
      properties: {
        none: { type: 'string' },
        empty: { type: 'string', default: '' },
        zero: { type: 'integer', default: 0 },
        off: { type: 'boolean', default: false },
        nul: { type: 'string', default: null },
      },
    })
    const byName = Object.fromEntries(fields.map(f => [f.name, f.hasDefault]))
    expect(byName).toEqual({ none: false, empty: true, zero: true, off: true, nul: true })
  })

  test('a required field carries no default', () => {
    const fields = readRequestSchema({
      properties: { query: { type: 'string' } },
      required: ['query'],
    })
    expect(fields[0]).toMatchObject({ required: true, hasDefault: false })
  })

  test('nothing is filtered — the served schema is already narrowed', () => {
    const fields = readRequestSchema({
      properties: { a: { type: 'string' }, b: { type: 'string' }, c: { type: 'string' } },
      required: ['a'],
    })
    expect(fields.map(field => field.name)).toEqual(['a', 'b', 'c'])
  })

  test('tolerates a union type and an empty schema', () => {
    expect(readRequestSchema({ properties: { id: { type: ['string', 'null'] } } })[0]?.type).toBe(
      'string | null'
    )
    expect(readRequestSchema({})).toEqual([])
  })
})

describe('requestSchemaExample', () => {
  test('builds a typed placeholder body', () => {
    const example = requestSchemaExample(
      readRequestSchema({
        properties: {
          query: { type: 'string' },
          limit: { type: 'integer' },
          strict: { type: 'boolean' },
          tags: { type: 'array' },
        },
        required: ['query'],
      })
    )

    expect(JSON.parse(example)).toEqual({ query: '...', limit: 0, strict: false, tags: [] })
  })

  test('prefers a real default over a synthetic placeholder', () => {
    const example = requestSchemaExample(
      readRequestSchema({
        properties: {
          query: { type: 'string' },
          language: { type: 'string', default: 'Turkish' },
          depth: { type: 'integer', default: 3 },
        },
        required: ['query'],
      })
    )

    expect(JSON.parse(example)).toEqual({ query: '...', language: 'Turkish', depth: 3 })
  })

  test('an empty schema is an empty body', () => {
    expect(requestSchemaExample([])).toBe('{}')
  })
})
