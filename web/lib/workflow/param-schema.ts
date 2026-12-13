/**
 * Normalization of node parameter definitions into one shape the typed
 * ParamField can render. Sources are heterogeneous:
 * - regular integration actions: flat `parameters: Record<name, ActionParameter>`
 * - MCP server actions: JSON Schema `inputSchema` with properties/required
 * - function/transformer catalogs: `BuilderDetailParameter[]` (type 'select' + options)
 */

export type ParamFieldType =
  | 'string'
  | 'number'
  | 'integer'
  | 'boolean'
  | 'object'
  | 'array'
  | 'enum'
  | 'any'

export interface RawParamDef {
  type?: string | string[]
  required?: boolean
  description?: string
  default?: unknown
  enum?: unknown[]
  options?: string[]
  nullable?: boolean
  placeholder?: string
  multiline?: boolean
  minimum?: number
  maximum?: number
  anyOf?: Array<{ type?: string }>
  items?: { type?: string | string[] }
}

export interface NormalizedParamDef {
  name: string
  type: ParamFieldType
  required: boolean
  description?: string
  default?: unknown
  enumOptions?: string[]
  placeholder?: string
  multiline: boolean
  min?: number
  max?: number
  /** Declared element type for array params (JSON Schema `items.type`). */
  itemsType?: ParamFieldType
}

/** Param names that read as long-form text and deserve a textarea. */
const MULTILINE_NAME_PATTERN =
  /(^|_)(text|body|content|message|comment|description|prompt|template|instructions?|notes?|html|markdown)(s?)($|_)/i

function resolvePrimitiveType(raw: RawParamDef): string {
  let type = raw.type
  if (Array.isArray(type)) {
    type = type.find((t) => t !== 'null') ?? type[0]
  }
  if (!type && raw.anyOf) {
    const nonNull = raw.anyOf.find((t) => t.type !== 'null')
    type = nonNull?.type ?? 'string'
  }
  return typeof type === 'string' ? type : 'string'
}

export function normalizeParamDef(
  name: string,
  raw: RawParamDef
): NormalizedParamDef {
  const enumOptions =
    raw.enum?.map((v) => String(v)) ??
    (raw.options && raw.options.length > 0 ? raw.options : undefined)

  const primitive = resolvePrimitiveType(raw)

  let type: ParamFieldType
  if (enumOptions && enumOptions.length > 0) {
    type = 'enum'
  } else {
    switch (primitive) {
      case 'integer':
        type = 'integer'
        break
      case 'number':
        type = 'number'
        break
      case 'boolean':
        type = 'boolean'
        break
      case 'object':
        type = 'object'
        break
      case 'array':
        type = 'array'
        break
      case 'any':
        type = 'any'
        break
      case 'select':
        // BuilderDetailParameter 'select' without options degrades to string.
        type = 'string'
        break
      default:
        type = 'string'
    }
  }

  let itemsType: ParamFieldType | undefined
  if (type === 'array' && raw.items) {
    const itemPrimitive = resolvePrimitiveType(raw.items)
    const known: readonly string[] = [
      'string',
      'number',
      'integer',
      'boolean',
      'object',
      'array',
    ]
    itemsType = known.includes(itemPrimitive)
      ? (itemPrimitive as ParamFieldType)
      : 'string'
  }

  return {
    name,
    type,
    required: raw.required === true,
    description: raw.description,
    default: raw.default,
    enumOptions,
    placeholder: raw.placeholder,
    multiline:
      raw.multiline === true ||
      (type === 'string' && MULTILINE_NAME_PATTERN.test(name)),
    min: raw.minimum,
    max: raw.maximum,
    itemsType,
  }
}

/**
 * Extract per-parameter definitions from an action's parameter shape, which
 * is either a flat `Record<name, def>` or a JSON Schema object with
 * `properties` + `required` (MCP servers).
 */
export function extractActionParams(
  schema: Record<string, unknown> | undefined | null
): Record<string, RawParamDef> {
  if (!schema) return {}

  const properties = schema.properties as
    | Record<string, RawParamDef>
    | undefined
  if (properties) {
    const requiredFields = Array.isArray(schema.required)
      ? (schema.required as string[])
      : []
    const params: Record<string, RawParamDef> = {}
    for (const [key, value] of Object.entries(properties)) {
      params[key] = { ...value, required: requiredFields.includes(key) }
    }
    return params
  }

  return schema as Record<string, RawParamDef>
}

/** Parse a number input's text, mapping empty/invalid to '' (= unset). */
export function parseNumberInput(
  text: string,
  type: 'number' | 'integer'
): number | '' {
  if (text.trim() === '') return ''
  const parsed = type === 'integer' ? Number.parseInt(text, 10) : Number(text)
  return Number.isFinite(parsed) ? parsed : ''
}
