import type { Node as FlowNode } from '@xyflow/react'
import type {
  BuilderDetailsResponse,
  FilesConfig,
  FilesOperationDefinition,
} from '@/lib/drafts/types'
import { isPureReference } from '@/lib/workflow/reference-mentions'

/**
 * Files node — every conditional decision here reads the `operations[]` array
 * served by `GET /workflows/builder/details`, which mirrors the backend's own
 * config validator. Nothing in the UI declares which fields an operation needs:
 * a backend that adds an operation or moves a field between required/optional
 * changes this panel without a frontend release, and the panel can never allow
 * a shape the save-time validator rejects.
 */

export const FILES_NODE_TYPE = 'files'

/** Only `content` may legitimately be an empty string (clearing a file). */
const EMPTY_IS_A_VALUE = new Set(['content'])

export function filesOperations(
  builderDetails: BuilderDetailsResponse | null
): FilesOperationDefinition[] {
  return builderDetails?.node_types?.files?.operations ?? []
}

export function filesOperationDef(
  builderDetails: BuilderDetailsResponse | null,
  operation: string | null | undefined
): FilesOperationDefinition | null {
  if (!operation) return null
  return filesOperations(builderDetails).find(op => op.value === operation) ?? null
}

export interface FilesFieldPlan {
  /** Render order: required fields first, then optional, both as served. */
  fields: Array<{ name: string; required: boolean }>
}

export function filesFieldPlan(def: FilesOperationDefinition | null): FilesFieldPlan {
  if (!def) return { fields: [] }
  const seen = new Set<string>()
  const fields: FilesFieldPlan['fields'] = []
  for (const name of def.required_fields ?? []) {
    if (seen.has(name)) continue
    seen.add(name)
    fields.push({ name, required: true })
  }
  for (const name of def.optional_fields ?? []) {
    if (seen.has(name)) continue
    seen.add(name)
    fields.push({ name, required: false })
  }
  return { fields }
}

/**
 * The field that identifies which file this operation acts on, chosen from the
 * fields the operation actually declares — so the node card never shows a
 * leftover value from a different operation.
 */
export function filesTargetField(
  def: FilesOperationDefinition | null
): 'file_name' | 'file_id' | null {
  if (!def) return null
  const fields = [...(def.required_fields ?? []), ...(def.optional_fields ?? [])]
  if (fields.includes('file_name')) return 'file_name'
  if (fields.includes('file_id')) return 'file_id'
  return null
}

function isUnset(name: string, value: unknown): boolean {
  if (value === null || value === undefined) return true
  if (typeof value !== 'string') return false
  return value.trim() === '' && !EMPTY_IS_A_VALUE.has(name)
}

/**
 * Required fields the config has not filled in — the incomplete-config state,
 * the same one the `llm` node shows for a null `model_id`. Returns nothing when
 * the operation is unknown to the served catalog: guessing would be the drift
 * this module exists to prevent.
 */
export function missingFilesFields(
  config: FilesConfig | Record<string, unknown> | undefined | null,
  def: FilesOperationDefinition | null
): string[] {
  if (!def) return []
  const bag = (config ?? {}) as Record<string, unknown>
  return (def.required_fields ?? []).filter(name => isUnset(name, bag[name]))
}

// ─── Field presentation ─────────────────────────────────────────────────────
// Labels/placeholders are copy, not contract: an operation may reference a
// field this map has no entry for, and it still renders (humanized key).

const FIELD_LABELS: Record<string, string> = {
  file_id: 'File',
  file_name: 'File name',
  content: 'Content',
  folder_id: 'Folder',
}

const FIELD_PLACEHOLDERS: Record<string, string> = {
  file_name: 'report-{{agent.title}}.md',
  content: '{{agent.output}}',
}

export function filesFieldLabel(name: string): string {
  return (
    FIELD_LABELS[name] ??
    name.replace(/_/g, ' ').replace(/^./, character => character.toUpperCase())
  )
}

export function filesFieldPlaceholder(name: string): string | undefined {
  return FIELD_PLACEHOLDERS[name]
}

// ─── Output references ──────────────────────────────────────────────────────

/**
 * The served `output_schema` is `{ type: 'dynamic', by_operation: {…} }` — the
 * shape depends on the selected operation, so reference autocomplete has to
 * resolve it per node rather than per node type.
 */
export function filesOutputSchema(
  builderDetails: BuilderDetailsResponse | null,
  operation: string | null | undefined
): Record<string, any> | undefined {
  const schema = builderDetails?.node_types?.files?.output_schema
  if (!schema || !operation) return undefined
  return schema.by_operation?.[operation] as Record<string, any> | undefined
}

/**
 * The references this node emits for the selected operation, ready to paste
 * downstream. Derived from the served per-operation schema — an array property
 * expands to its first element's leaves, everything else to a plain path.
 */
export function filesReferenceHints(
  builderDetails: BuilderDetailsResponse | null,
  nodeId: string,
  operation: string | null | undefined
): string[] {
  const schema = filesOutputSchema(builderDetails, operation)
  const properties = schema?.properties as Record<string, any> | undefined
  if (!properties) return []

  const hints: string[] = []
  for (const [key, property] of Object.entries(properties)) {
    if (property?.type !== 'array') {
      hints.push(`{{${nodeId}.${key}}}`)
      continue
    }
    const items = property.items as Record<string, any> | undefined
    // A scalar item schema (`{ type: 'string' }`) has no leaves — the element
    // itself is the reference. Object items name theirs under `properties`.
    const leaves = items?.properties as Record<string, any> | undefined
    const names = leaves && typeof leaves === 'object' ? Object.keys(leaves) : []
    if (names.length === 0) {
      hints.push(`{{${nodeId}.${key}[0]}}`)
      continue
    }
    for (const name of names) hints.push(`{{${nodeId}.${key}[0].${name}}}`)
  }
  return hints
}

// ─── Run-time error codes ───────────────────────────────────────────────────

/**
 * The files node RAISES on failure and halts the run; the terminal `node_error`
 * frame carries a stable `.code`. Mapping it here keeps the run surfaces from
 * pattern-matching English error prose.
 */
export const FILES_ERROR_COPY: Record<string, string> = {
  file_not_found: 'That file no longer exists.',
  storage_quota_exceeded: 'Storage is full — free space or upgrade.',
  file_too_large: 'File is too large to read/append (5 MiB text limit).',
  file_not_text:
    "This file isn't text (e.g. a PDF/image), so it can't be read or appended as text.",
  file_invalid: 'Invalid file name.',
}

export function filesErrorCopy(code: string | null | undefined): string | null {
  if (!code) return null
  return FILES_ERROR_COPY[code] ?? null
}

// ─── Footguns (advisory, never blocking) ────────────────────────────────────

/**
 * The file a node acts on, as a comparable key. A `{{writeNode.id}}` template
 * denotes the file that node creates, so it collapses to that node's id — which
 * is also how a write node names its own output file.
 */
function fileTargetKey(node: FlowNode): string | null {
  const data = node.data as Record<string, any> | undefined
  const config = data?.files_config as FilesConfig | undefined
  if (!config) return null
  if (config.operation === 'write') return node.id

  const fileId = typeof config.file_id === 'string' ? config.file_id.trim() : ''
  if (!fileId) return null
  if (!isPureReference(fileId)) return fileId
  const inner = fileId.slice(2, -2).replace(/^\.\.\./, '')
  return inner.split('.')[0]?.split('[')[0] || null
}

function filesNodeOperation(node: FlowNode): string | null {
  const data = node.data as Record<string, any> | undefined
  if ((data?.nodeType ?? node.type) !== FILES_NODE_TYPE) return null
  return (data?.files_config as FilesConfig | undefined)?.operation ?? null
}

/**
 * Append mints a new storage key and drops the old blob, so a `url` another
 * node captured from the SAME file earlier in the run goes stale (404). Returns
 * the peer nodes on the other side of that hazard. Get Content is safe — it
 * yields a value, not a URL — so it is never a peer.
 */
export function filesStaleUrlPeers(nodes: FlowNode[], nodeId: string): FlowNode[] {
  const self = nodes.find(node => node.id === nodeId)
  if (!self) return []
  const operation = filesNodeOperation(self)
  if (!operation) return []

  const key = fileTargetKey(self)
  if (!key) return []

  const wanted =
    operation === 'append'
      ? new Set(['read', 'write'])
      : operation === 'read' || operation === 'write'
        ? new Set(['append'])
        : null
  if (!wanted) return []

  return nodes.filter(node => {
    if (node.id === nodeId) return false
    const peerOperation = filesNodeOperation(node)
    return (
      peerOperation !== null &&
      wanted.has(peerOperation) &&
      fileTargetKey(node) === key
    )
  })
}

export function nodeDisplayName(node: FlowNode): string {
  const label = (node.data as Record<string, unknown> | undefined)?.label
  return typeof label === 'string' && label ? label : node.id
}
