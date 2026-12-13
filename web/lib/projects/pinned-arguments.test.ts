import { describe, expect, test } from 'bun:test'
import {
  buildPinnedArgumentsPayload,
  createPinnedArgumentRow,
  displayPinnedValue,
  isCustomValue,
  isStructuredPin,
  readPinnedArguments,
  resolveGrantedIntegrations,
  serializePinnedArguments,
  validatePinnedArgumentRow,
  validatePinnedArguments,
  validatePinnedName,
  validatePinnedValue,
} from './pinned-arguments'

/** The tokens the backend serves today; every caller takes them as an argument. */
const TOKENS = ['{external_subject}', '{external_user_id}']

describe('validatePinnedValue', () => {
  test('accepts the served placeholders', () => {
    expect(validatePinnedValue('{external_subject}', TOKENS)).toBeNull()
    expect(validatePinnedValue('{external_user_id}', TOKENS)).toBeNull()
  })

  test('accepts a placeholder embedded in a longer string', () => {
    expect(validatePinnedValue('idp:{external_subject}', TOKENS)).toBeNull()
    expect(validatePinnedValue('{external_subject}/{external_user_id}', TOKENS)).toBeNull()
  })

  test('accepts a literal with no placeholder at all', () => {
    expect(validatePinnedValue('eu', TOKENS)).toBeNull()
    expect(validatePinnedValue('customer-42', TOKENS)).toBeNull()
  })

  test('REJECTS a token that is not served, and names it', () => {
    const message = validatePinnedValue('{external_id}', TOKENS)
    expect(message).toContain('{external_id}')
    expect(message).toContain('{external_subject}')
    expect(message).toContain('{external_user_id}')
  })

  test('rejects near-misses, unmatched braces and leftover braces', () => {
    for (const value of [
      '{external_subjects}',
      '{EXTERNAL_SUBJECT}',
      '{ external_subject }',
      '{external_subject',
      'external_subject}',
      '{{external_subject}}',
    ]) {
      expect(validatePinnedValue(value, TOKENS)).not.toBeNull()
    }
  })

  test('rejects an empty or whitespace-only value', () => {
    expect(validatePinnedValue('', TOKENS)).not.toBeNull()
    expect(validatePinnedValue('   ', TOKENS)).not.toBeNull()
  })

  test('ACCEPTS a served token that this frontend has never heard of', () => {
    // The whole point of reading the list from the server: a third placeholder
    // works with no frontend change.
    expect(validatePinnedValue('{external_tenant}', [...TOKENS, '{external_tenant}'])).toBeNull()
  })

  test('makes no placeholder judgment when the token list is unavailable', () => {
    // Validating against a guess is what serving the list replaced; the backend
    // still checks at save time. Emptiness is still caught.
    expect(validatePinnedValue('{external_subject}', [])).toBeNull()
    expect(validatePinnedValue('{anything_at_all}', [])).toBeNull()
    expect(validatePinnedValue('  ', [])).not.toBeNull()
  })
})

describe('validatePinnedName', () => {
  test('accepts a plain argument name', () => {
    expect(validatePinnedName('customer_ref', ['customer_ref'])).toBeNull()
  })

  test('TRIMS surrounding whitespace rather than rejecting it', () => {
    // An error about a space the admin cannot see is the worse failure, and the
    // backend trims too.
    expect(validatePinnedName(' customer_ref', ['customer_ref'])).toBeNull()
    expect(validatePinnedName('customer_ref ', ['customer_ref'])).toBeNull()
  })

  test('rejects an empty or whitespace-only name', () => {
    expect(validatePinnedName('', [])).toBe('Enter an argument name')
    expect(validatePinnedName('   ', [])).toBe('Enter an argument name')
  })

  test('catches a duplicate that only collides after trimming', () => {
    // " customer_ref" and "customer_ref" both trim to one object key, so the
    // second would silently win.
    expect(validatePinnedName(' customer_ref', ['customer_ref', 'customer_ref'])).not.toBeNull()
  })
})

describe('validatePinnedArgumentRow', () => {
  test('ignores a row the admin added and left completely blank', () => {
    expect(validatePinnedArgumentRow(createPinnedArgumentRow(), [], TOKENS)).toBeNull()
  })

  test('reports a half-filled row on whichever side is missing', () => {
    const named = createPinnedArgumentRow({ name: 'customer_ref' })
    expect(validatePinnedArgumentRow(named, ['customer_ref'], TOKENS)?.value).toBeTruthy()
    expect(validatePinnedArgumentRow(named, ['customer_ref'], TOKENS)?.name).toBeUndefined()

    const valued = createPinnedArgumentRow({ value: '{external_subject}' })
    expect(validatePinnedArgumentRow(valued, [], TOKENS)?.name).toBeTruthy()
  })

  test('does not judge a structured pin, which cannot be fixed on this surface', () => {
    const row = createPinnedArgumentRow({
      name: 'filter',
      value: '{"user":"{nonsense}"}',
      original: { user: '{nonsense}' },
    })
    expect(validatePinnedArgumentRow(row, ['filter'], TOKENS)).toBeNull()
  })
})

describe('validatePinnedArguments', () => {
  test('skips integrations whose credential is not granted', () => {
    const draft = { tavily: [createPinnedArgumentRow({ name: '', value: '{nope}' })] }
    expect(validatePinnedArguments(draft, [], TOKENS)).toEqual({})
    expect(Object.keys(validatePinnedArguments(draft, ['tavily'], TOKENS))).toHaveLength(1)
  })

  test('keys errors by row id so two bad rows both surface', () => {
    const first = createPinnedArgumentRow({ name: 'a', value: '{nope}' })
    const second = createPinnedArgumentRow({ name: 'b', value: '{also_nope}' })
    const errors = validatePinnedArguments({ orders: [first, second] }, ['orders'], TOKENS)
    expect(Object.keys(errors).sort()).toEqual([first.id, second.id].sort())
  })
})

describe('serializePinnedArguments', () => {
  test('builds the integration → argument → value object', () => {
    const draft = {
      appointments: [createPinnedArgumentRow({ name: 'customer_ref', value: '{external_subject}' })],
      orders: [createPinnedArgumentRow({ name: 'region', value: 'eu', custom: true })],
    }
    expect(serializePinnedArguments(draft, ['appointments', 'orders'])).toEqual({
      appointments: { customer_ref: '{external_subject}' },
      orders: { region: 'eu' },
    })
  })

  test('DROPS an integration whose credential is no longer ticked', () => {
    const draft = {
      appointments: [createPinnedArgumentRow({ name: 'customer_ref', value: '{external_subject}' })],
      tavily: [createPinnedArgumentRow({ name: 'q', value: 'eu', custom: true })],
    }
    expect(serializePinnedArguments(draft, ['appointments'])).toEqual({
      appointments: { customer_ref: '{external_subject}' },
    })
  })

  test('omits an integration once its last row is gone', () => {
    expect(serializePinnedArguments({ orders: [] }, ['orders'])).toEqual({})
    expect(serializePinnedArguments({ orders: [createPinnedArgumentRow()] }, ['orders'])).toEqual({})
  })

  test('trims name and value so stray spaces cannot break the resolved filter', () => {
    const draft = {
      orders: [createPinnedArgumentRow({ name: ' user_id ', value: ' {external_user_id} ' })],
    }
    expect(serializePinnedArguments(draft, ['orders'])).toEqual({
      orders: { user_id: '{external_user_id}' },
    })
  })

  test('keeps a numeric or boolean pin at its original type', () => {
    const draft = {
      orders: [
        createPinnedArgumentRow({ name: 'limit', value: '10', custom: true, original: 10 }),
        createPinnedArgumentRow({ name: 'active', value: 'true', custom: true, original: true }),
      ],
    }
    expect(serializePinnedArguments(draft, ['orders'])).toEqual({
      orders: { limit: 10, active: true },
    })
  })

  test('a retyped non-string becomes the string the admin actually typed', () => {
    const draft = {
      orders: [createPinnedArgumentRow({ name: 'limit', value: '20', custom: true, original: 10 })],
    }
    expect(serializePinnedArguments(draft, ['orders'])).toEqual({ orders: { limit: '20' } })
  })
})

describe('structured pins', () => {
  const NESTED = { filter: { user: '{external_subject}' } }

  test('an object or array pin survives a read/serialize cycle byte-identically', () => {
    // The backend resolves placeholders at any depth, so dropping these on read
    // would silently destroy a pin set through the API.
    const stored = {
      orders: {
        scope: NESTED,
        tags: ['{external_user_id}', 'eu'],
        plain: '{external_subject}',
      },
    }
    const draft = readPinnedArguments({ pinned_arguments: stored })
    expect(serializePinnedArguments(draft, ['orders'])).toEqual(stored)
  })

  test('survives an edit of a sibling row in the same integration', () => {
    const draft = readPinnedArguments({
      pinned_arguments: { orders: { scope: NESTED, region: 'eu' } },
    })
    const edited = {
      orders: draft.orders.map(row => (row.name === 'region' ? { ...row, value: 'us' } : row)),
    }
    expect(serializePinnedArguments(edited, ['orders'])).toEqual({
      orders: { scope: NESTED, region: 'us' },
    })
  })

  test('is flagged structured so the UI can render it read-only', () => {
    const draft = readPinnedArguments({
      pinned_arguments: { orders: { scope: NESTED, tags: ['a'], nothing: null, region: 'eu' } },
    })
    const structured = Object.fromEntries(
      draft.orders.map(row => [row.name, isStructuredPin(row)])
    )
    expect(structured).toEqual({ scope: true, tags: true, nothing: true, region: false })
  })

  test('a structured row is never in custom-text mode', () => {
    const [row] = readPinnedArguments({ pinned_arguments: { orders: { scope: NESTED } } }).orders
    expect(isCustomValue(row, TOKENS)).toBe(false)
  })

  test('renders as JSON, not as [object Object]', () => {
    expect(displayPinnedValue(NESTED)).toBe('{"filter":{"user":"{external_subject}"}}')
    expect(displayPinnedValue(['a'])).toBe('["a"]')
    expect(displayPinnedValue(10)).toBe('10')
    expect(displayPinnedValue('eu')).toBe('eu')
  })
})

describe('isCustomValue', () => {
  test('derives the mode from the value, so it settles once the tokens arrive', () => {
    const row = createPinnedArgumentRow({ name: 'a', value: '{external_subject}' })
    // Before the list loads there is no vocabulary, so the row reads as custom…
    expect(isCustomValue(row, [])).toBe(true)
    // …and flips to the picker on its own once it arrives. Nothing re-seeds it.
    expect(isCustomValue(row, TOKENS)).toBe(false)
  })

  test('an explicit "Custom value" choice wins over the derivation', () => {
    const row = createPinnedArgumentRow({ value: '{external_subject}', custom: true })
    expect(isCustomValue(row, TOKENS)).toBe(true)
  })

  test('a literal and an embedded placeholder both read as custom', () => {
    expect(isCustomValue(createPinnedArgumentRow({ value: 'eu' }), TOKENS)).toBe(true)
    expect(
      isCustomValue(createPinnedArgumentRow({ value: 'idp:{external_subject}' }), TOKENS)
    ).toBe(true)
  })

  test('an empty new row starts on the picker, not on free text', () => {
    expect(isCustomValue(createPinnedArgumentRow(), TOKENS)).toBe(false)
  })
})

describe('readPinnedArguments', () => {
  test('returns an empty draft for an endpoint that has none', () => {
    expect(readPinnedArguments(null)).toEqual({})
    expect(readPinnedArguments(undefined)).toEqual({})
    expect(readPinnedArguments({})).toEqual({})
  })

  test('round-trips a stored config unchanged', () => {
    const stored = {
      appointments: { customer_ref: '{external_subject}' },
      orders: { user_id: '{external_user_id}', region: 'eu', limit: 10, active: false },
    }
    const draft = readPinnedArguments({ pinned_arguments: stored })
    expect(serializePinnedArguments(draft, ['appointments', 'orders'])).toEqual(stored)
  })

  test('ignores an integration entry that is not an object of arguments', () => {
    const draft = readPinnedArguments({
      pinned_arguments: { orders: { good: 'eu' }, broken: 'not-an-object' },
    })
    expect(Object.keys(draft)).toEqual(['orders'])
  })

  test('gives every row a distinct id, including identical values', () => {
    const draft = readPinnedArguments({
      pinned_arguments: { orders: { a: 'eu', b: 'eu' }, other: { a: 'eu' } },
    })
    const ids = [...draft.orders, ...draft.other].map(row => row.id)
    expect(new Set(ids).size).toBe(ids.length)
  })
})

describe('resolveGrantedIntegrations', () => {
  const CREDENTIALS = [
    { credential_id: 'c1', integration_name: 'appointments', display_name: 'Appointments Key' },
    { credential_id: 'c2', integration_name: 'orders', display_name: 'Orders EU Key' },
    { credential_id: 'c3', integration_name: 'orders', display_name: 'Orders US Key' },
    { credential_id: 'c4', integration_name: 'tavily', display_name: 'Tavily Key' },
  ]

  test('collapses several credentials of one integration into a single block', () => {
    expect(resolveGrantedIntegrations(['c2', 'c3'], CREDENTIALS)).toEqual([
      { name: 'orders', credentials: ['Orders EU Key', 'Orders US Key'] },
    ])
  })

  test('covers only the ticked ids', () => {
    expect(resolveGrantedIntegrations(['c1'], CREDENTIALS)).toEqual([
      { name: 'appointments', credentials: ['Appointments Key'] },
    ])
    expect(resolveGrantedIntegrations([], CREDENTIALS)).toEqual([])
  })

  test('ignores an id with no matching credential', () => {
    expect(resolveGrantedIntegrations(['gone'], CREDENTIALS)).toEqual([])
  })
})

describe('buildPinnedArgumentsPayload', () => {
  const CREDENTIALS = [
    { credential_id: 'c1', integration_name: 'appointments', display_name: 'Appointments Key' },
    { credential_id: 'c2', integration_name: 'orders', display_name: 'Orders EU Key' },
    { credential_id: 'c3', integration_name: 'orders', display_name: 'Orders US Key' },
  ]

  const draft = {
    orders: [createPinnedArgumentRow({ name: 'user_id', value: '{external_user_id}' })],
    appointments: [
      createPinnedArgumentRow({ name: 'customer_ref', value: '{external_subject}' }),
    ],
  }

  test('CREATE PATH: pins survive when nothing is granted server-side yet', () => {
    // The endpoint is POSTed before any grant call lands, so the persisted grant
    // list is empty at that moment. This asserts the composition the dialog
    // actually calls, not a restatement of it — the earlier version rebuilt the
    // steps in the test file, and the create-path mutation passed it clean.
    expect(
      buildPinnedArgumentsPayload({
        draft,
        tickedCredentialIds: ['c2'],
        credentials: CREDENTIALS,
      })
    ).toEqual({ orders: { user_id: '{external_user_id}' } })
  })

  test('an empty ticked set yields no pins at all', () => {
    // What the create path would produce if it were fed the persisted grants.
    expect(
      buildPinnedArgumentsPayload({ draft, tickedCredentialIds: [], credentials: CREDENTIALS })
    ).toEqual({})
  })

  test('two credentials of one integration contribute a single map', () => {
    expect(
      buildPinnedArgumentsPayload({
        draft,
        tickedCredentialIds: ['c2', 'c3'],
        credentials: CREDENTIALS,
      })
    ).toEqual({ orders: { user_id: '{external_user_id}' } })
  })

  test('drops the integrations that are not ticked, and keeps the ones that are', () => {
    expect(
      buildPinnedArgumentsPayload({
        draft,
        tickedCredentialIds: ['c1'],
        credentials: CREDENTIALS,
      })
    ).toEqual({ appointments: { customer_ref: '{external_subject}' } })
  })
})
