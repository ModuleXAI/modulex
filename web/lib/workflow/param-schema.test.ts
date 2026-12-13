import { describe, expect, test } from 'bun:test'
import {
  extractActionParams,
  normalizeParamDef,
  parseNumberInput,
} from './param-schema'

describe('extractActionParams', () => {
  test('passes flat ActionParameter records through', () => {
    const flat = {
      channel: { type: 'string', required: true },
      limit: { type: 'integer' },
    }
    expect(extractActionParams(flat)).toEqual(flat)
  })

  test('flattens JSON Schema with required array (MCP)', () => {
    const schema = {
      type: 'object',
      properties: {
        query: { type: 'string', description: 'Search query' },
        count: { type: ['integer', 'null'] },
      },
      required: ['query'],
    }
    const params = extractActionParams(schema)
    expect(params.query.required).toBe(true)
    expect(params.count.required).toBe(false)
    expect(params.count.type).toEqual(['integer', 'null'])
  })

  test('handles missing schema', () => {
    expect(extractActionParams(undefined)).toEqual({})
    expect(extractActionParams(null)).toEqual({})
  })
})

describe('normalizeParamDef', () => {
  test('enum wins over primitive type', () => {
    const def = normalizeParamDef('method', {
      type: 'string',
      enum: ['GET', 'POST'],
    })
    expect(def.type).toBe('enum')
    expect(def.enumOptions).toEqual(['GET', 'POST'])
  })

  test('select with options maps to enum', () => {
    const def = normalizeParamDef('mode', {
      type: 'select',
      options: ['upper', 'lower'],
      required: true,
    })
    expect(def.type).toBe('enum')
    expect(def.required).toBe(true)
  })

  test('union types pick the non-null member', () => {
    expect(normalizeParamDef('n', { type: ['integer', 'null'] }).type).toBe(
      'integer'
    )
  })

  test('anyOf picks the non-null member', () => {
    expect(
      normalizeParamDef('n', { anyOf: [{ type: 'null' }, { type: 'number' }] })
        .type
    ).toBe('number')
  })

  test('long-form names become multiline strings', () => {
    expect(normalizeParamDef('message_text', { type: 'string' }).multiline).toBe(
      true
    )
    expect(normalizeParamDef('body', { type: 'string' }).multiline).toBe(true)
    expect(normalizeParamDef('channel_id', { type: 'string' }).multiline).toBe(
      false
    )
    expect(normalizeParamDef('body', { type: 'integer' }).multiline).toBe(false)
  })

  test('unknown types degrade to string', () => {
    expect(normalizeParamDef('x', {}).type).toBe('string')
    expect(normalizeParamDef('x', { type: 'select' }).type).toBe('string')
  })

  test('array params extract items.type', () => {
    expect(
      normalizeParamDef('ids', { type: 'array', items: { type: 'integer' } })
        .itemsType
    ).toBe('integer')
    expect(
      normalizeParamDef('tags', {
        type: 'array',
        items: { type: ['string', 'null'] },
      }).itemsType
    ).toBe('string')
    expect(normalizeParamDef('tags', { type: 'array' }).itemsType).toBeUndefined()
    expect(normalizeParamDef('n', { type: 'integer' }).itemsType).toBeUndefined()
  })
})

describe('parseNumberInput', () => {
  test('empty input means unset, never NaN', () => {
    expect(parseNumberInput('', 'integer')).toBe('')
    expect(parseNumberInput('  ', 'number')).toBe('')
    expect(parseNumberInput('abc', 'number')).toBe('')
  })

  test('parses by declared type', () => {
    expect(parseNumberInput('42', 'integer')).toBe(42)
    expect(parseNumberInput('3.5', 'number')).toBe(3.5)
    expect(parseNumberInput('3.9', 'integer')).toBe(3)
  })
})
