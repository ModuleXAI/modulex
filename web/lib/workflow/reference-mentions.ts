import type { OutputReference } from '@/lib/workflow/reference-utils'

/**
 * Pure logic for the workflow reference mention editor.
 *
 * The wire format is the backend template grammar: `{{nodeId}}`,
 * `{{nodeId.path[0].field}}`, `{{inputField}}`, `{{loopId_iteration}}`.
 * Because the grammar is self-delimiting, mention token spans are DERIVED
 * from the text on every change instead of being tracked as parallel state —
 * external updates (collaboration echoes, programmatic writes, reloads)
 * hydrate for free and offsets can never desync.
 */

export interface ReferenceMention {
  value: string
  start: number
  end: number
}

export type MentionTriggerKind = 'at' | 'braces'

export interface TriggerMatch {
  kind: MentionTriggerKind
  /** Index of the first trigger character in the text. */
  index: number
  /** Length of the trigger sequence ("@" = 1, "{{" = 2). */
  length: number
  /** Text typed between the trigger and the caret. */
  query: string
}

const REFERENCE_PATTERN = /\{\{[^{}]+\}\}/g

/** Derive mention token spans from the input text. */
export function scanReferenceMentions(text: string): ReferenceMention[] {
  const mentions: ReferenceMention[] = []
  REFERENCE_PATTERN.lastIndex = 0
  let match: RegExpExecArray | null
  while ((match = REFERENCE_PATTERN.exec(text)) !== null) {
    mentions.push({
      value: match[0],
      start: match.index,
      end: match.index + match[0].length
    })
  }
  return mentions
}

export function findMentionAt(
  mentions: ReferenceMention[],
  position: number
): ReferenceMention | undefined {
  return mentions.find((m) => position > m.start && position < m.end)
}

/**
 * Find the active mention trigger before the caret, if any.
 *
 * Two triggers are supported:
 * - `{{` — the native template grammar. Allowed mid-word (`prefix{{` is
 *   legitimate); the query may contain anything except braces/newlines.
 * - `@` — discoverable social-style trigger. Only at a word boundary so
 *   emails/handles in prose don't open the menu; the query may not contain
 *   whitespace.
 *
 * A trigger inside an already-complete `{{...}}` token never matches.
 */
export function findTriggerMatch(
  text: string,
  caret: number,
  mentions: ReferenceMention[]
): TriggerMatch | null {
  const before = text.slice(0, caret)

  let braces: TriggerMatch | null = null
  const braceIndex = before.lastIndexOf('{{')
  if (braceIndex !== -1 && !findMentionAt(mentions, braceIndex + 1)) {
    const query = before.slice(braceIndex + 2)
    const isInsideCompleteToken = mentions.some(
      (m) => m.start === braceIndex && caret < m.end
    )
    if (
      !isInsideCompleteToken &&
      !query.includes('}') &&
      !query.includes('{') &&
      !query.includes('\n')
    ) {
      braces = { kind: 'braces', index: braceIndex, length: 2, query }
    }
  }

  let at: TriggerMatch | null = null
  const atIndex = before.lastIndexOf('@')
  if (atIndex !== -1 && !findMentionAt(mentions, atIndex)) {
    const prevChar = before[atIndex - 1]
    const isWordBoundary =
      atIndex === 0 || prevChar === ' ' || prevChar === '\n' || prevChar === '\t'
    const query = before.slice(atIndex + 1)
    if (isWordBoundary && !/\s/.test(query) && !query.includes('{')) {
      at = { kind: 'at', index: atIndex, length: 1, query }
    }
  }

  if (braces && at) return braces.index > at.index ? braces : at
  return braces ?? at
}

export type MentionTokenState = 'valid' | 'unknown'

/**
 * Classify a `{{...}}` token against the available upstream outputs.
 *
 * A token is `valid` when its root resolves to a known ancestor node, a
 * start-node input field, or a loop-state field. Paths beyond the schema
 * extraction depth are intentionally NOT marked unknown — the backend
 * resolves deeper paths than the UI can enumerate, and the extractor is
 * depth-limited.
 */
export function classifyReference(
  reference: string,
  outputs: OutputReference[]
): MentionTokenState {
  const inner = reference.slice(2, -2).replace(/^\.\.\./, '')
  if (!inner) return 'unknown'
  const root = inner.split('.')[0]?.split('[')[0] ?? ''
  const plainReference = `{{${inner}}}`

  for (const output of outputs) {
    if (output.nodeId === root) return 'valid'
    // Start-node inputs ({{fieldName}}) and loop fields ({{loopId_x}}) are
    // stored as fullReference strings rather than nodeId-rooted paths.
    if (output.paths.some((p) => p.fullReference === plainReference))
      return 'valid'
  }
  return 'unknown'
}

/**
 * Spread form: `{{...nodeId.path}}` as a whole list item splices the
 * referenced array's elements into the surrounding list at run time (engine
 * support is feature-flagged via builder-details `features.array_spread`).
 */
export function isSpreadReference(value: string): boolean {
  return isPureReference(value) && value.startsWith('{{...')
}

/** Toggle a pure reference between its spread and plain forms. */
export function setSpreadReference(value: string, spread: boolean): string {
  if (!isPureReference(value)) return value
  const inner = value.slice(2, -2).replace(/^\.\.\./, '')
  return spread ? `{{...${inner}}}` : `{{${inner}}}`
}

/**
 * The backend's pure-reference check is shape-based: ANY string that starts
 * with `{{` and ends with `}}` is treated as ONE reference and resolved as a
 * whole. So `"{{a}} {{b}}"`, `"{{a}}{{b}}"`, and `"{{a}} junk}}"` all silently
 * resolve to `None`. Flag every brace-bracketed value that isn't exactly one
 * reference. Only applies to mapping-resolved fields, not template strings.
 */
export function hasUnresolvableMultiReference(value: string): boolean {
  return (
    value.startsWith('{{') && value.endsWith('}}') && !isPureReference(value)
  )
}

/** Whether a value is exactly one `{{reference}}` and nothing else. */
export function isPureReference(value: string): boolean {
  const mentions = scanReferenceMentions(value)
  return (
    mentions.length === 1 &&
    mentions[0].start === 0 &&
    mentions[0].end === value.length
  )
}
