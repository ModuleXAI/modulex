import { describe, expect, test } from 'bun:test'
import {
  classifyReference,
  findTriggerMatch,
  hasUnresolvableMultiReference,
  isPureReference,
  isSpreadReference,
  scanReferenceMentions,
  setSpreadReference,
} from './reference-mentions'
import type { OutputReference } from './reference-utils'

describe('scanReferenceMentions', () => {
  test('finds tokens with offsets', () => {
    const text = 'Summarize {{node_a.results[0].title}} and {{input_field}}'
    const mentions = scanReferenceMentions(text)
    expect(mentions).toHaveLength(2)
    expect(mentions[0]).toEqual({
      value: '{{node_a.results[0].title}}',
      start: 10,
      end: 37,
    })
    expect(text.slice(mentions[1].start, mentions[1].end)).toBe(
      '{{input_field}}'
    )
  })

  test('ignores unterminated and empty braces', () => {
    expect(scanReferenceMentions('open {{node_a')).toHaveLength(0)
    expect(scanReferenceMentions('empty {{}}')).toHaveLength(0)
  })

  test('does not span across separate tokens', () => {
    const mentions = scanReferenceMentions('{{a}}{{b}}')
    expect(mentions.map((m) => m.value)).toEqual(['{{a}}', '{{b}}'])
  })
})

describe('findTriggerMatch', () => {
  test('detects {{ trigger mid-word with query', () => {
    const text = 'prefix{{no'
    const match = findTriggerMatch(text, text.length, [])
    expect(match).toEqual({ kind: 'braces', index: 6, length: 2, query: 'no' })
  })

  test('detects @ trigger only at word boundaries', () => {
    expect(findTriggerMatch('hello @se', 9, [])).toEqual({
      kind: 'at',
      index: 6,
      length: 1,
      query: 'se',
    })
    expect(findTriggerMatch('user@domain', 11, [])).toBeNull()
  })

  test('@ query may not contain whitespace', () => {
    expect(findTriggerMatch('@a b', 4, [])).toBeNull()
  })

  test('trigger inside an existing token is ignored', () => {
    const text = '{{node_a.x}}'
    const mentions = scanReferenceMentions(text)
    expect(findTriggerMatch(text, 6, mentions)).toBeNull()
  })

  test('picks the trigger closest to the caret', () => {
    const text = '@one {{tw'
    const match = findTriggerMatch(text, text.length, [])
    expect(match?.kind).toBe('braces')
  })

  test('completed token does not retrigger at its end', () => {
    const text = 'see {{node_a}}'
    const mentions = scanReferenceMentions(text)
    expect(findTriggerMatch(text, text.length, mentions)).toBeNull()
  })
})

const outputs: OutputReference[] = [
  {
    nodeId: 'node_a',
    nodeName: 'Web Search',
    nodeType: 'tool',
    paths: [
      { path: '', fullReference: '{{node_a}}', type: 'object' },
      {
        path: 'results[0].title',
        fullReference: '{{node_a.results[0].title}}',
        type: 'string',
      },
    ],
  },
  {
    nodeId: 'input',
    nodeName: 'Workflow Input',
    nodeType: 'start',
    paths: [{ path: 'topic', fullReference: '{{topic}}', type: 'string' }],
  },
]

describe('classifyReference', () => {
  test('known node root is valid even for unlisted deep paths', () => {
    expect(classifyReference('{{node_a.results[3].url}}', outputs)).toBe(
      'valid'
    )
  })

  test('start-input field references match by full reference', () => {
    expect(classifyReference('{{topic}}', outputs)).toBe('valid')
  })

  test('unknown root is unknown', () => {
    expect(classifyReference('{{ghost.field}}', outputs)).toBe('unknown')
  })

  test('spread form classifies like the plain reference', () => {
    expect(classifyReference('{{...node_a.results[0].title}}', outputs)).toBe(
      'valid'
    )
    expect(classifyReference('{{...topic}}', outputs)).toBe('valid')
    expect(classifyReference('{{...ghost}}', outputs)).toBe('unknown')
  })
})

describe('spread references', () => {
  test('isSpreadReference detects only pure spread tokens', () => {
    expect(isSpreadReference('{{...node_a.tags}}')).toBe(true)
    expect(isSpreadReference('{{node_a.tags}}')).toBe(false)
    expect(isSpreadReference('x {{...node_a.tags}}')).toBe(false)
  })

  test('setSpreadReference toggles forms idempotently', () => {
    expect(setSpreadReference('{{a.b}}', true)).toBe('{{...a.b}}')
    expect(setSpreadReference('{{...a.b}}', true)).toBe('{{...a.b}}')
    expect(setSpreadReference('{{...a.b}}', false)).toBe('{{a.b}}')
    expect(setSpreadReference('{{a.b}}', false)).toBe('{{a.b}}')
    expect(setSpreadReference('not a ref', true)).toBe('not a ref')
  })
})

describe('pure / multi reference shapes', () => {
  test('isPureReference', () => {
    expect(isPureReference('{{node_a.results[0].title}}')).toBe(true)
    expect(isPureReference(' {{node_a}}')).toBe(false)
    expect(isPureReference('{{node_a}} ')).toBe(false)
    expect(isPureReference('{{a}}{{b}}')).toBe(false)
  })

  test('hasUnresolvableMultiReference flags brace-bracketed non-pure values', () => {
    expect(hasUnresolvableMultiReference('{{a}}{{b}}')).toBe(true)
    expect(hasUnresolvableMultiReference('{{a}} - {{b}}')).toBe(true)
    expect(hasUnresolvableMultiReference('{{a}} junk}}')).toBe(true)
    expect(hasUnresolvableMultiReference('x {{a}} {{b}}')).toBe(false)
    expect(hasUnresolvableMultiReference('{{a}} {{b}} y')).toBe(false)
    expect(hasUnresolvableMultiReference('{{a}}')).toBe(false)
    expect(hasUnresolvableMultiReference('{{a.b[0]}}')).toBe(false)
  })
})
