import {
  MCP_BUILTIN_TOOL_NAMES,
  type McpBuiltinToolName,
} from '@/types/mcp-publishing'

export const BUILTIN_TOOL_NAMES: readonly McpBuiltinToolName[] = MCP_BUILTIN_TOOL_NAMES

const encoder = new TextEncoder()
const EXTERNAL_TOOL_NAME = /^[a-z][a-z0-9_]{0,63}$/

function utf8Length(value: string): number {
  return encoder.encode(value).byteLength
}

export function validateServerBasics(nameInput: string, descriptionInput: string) {
  const name = nameInput.trim()
  const description = descriptionInput.trim()
  const errors: { name?: string; description?: string } = {}

  if (!name) errors.name = 'Server name is required.'
  else if (utf8Length(name) > 256) errors.name = 'Server name must be 256 bytes or fewer.'

  if (utf8Length(description) > 4096) {
    errors.description = 'Description must be 4096 bytes or fewer.'
  }

  return { name, description, errors }
}

export function validateKeyName(input: string): { value?: string; error?: string } {
  const value = input.trim()
  if (!value) return { error: 'Key name is required.' }
  if (utf8Length(value) > 128) return { error: 'Key name must be 128 bytes or fewer.' }
  return { value }
}

export function validateRateLimit(value: number): string | null {
  return Number.isInteger(value) && value >= 1 && value <= 1000
    ? null
    : 'Rate limit must be between 1 and 1000.'
}

export function validateExternalToolName(value: string): string | null {
  if (!value) return null
  if (!EXTERNAL_TOOL_NAME.test(value)) {
    return 'Use 1–64 lowercase letters, numbers, or underscores, starting with a letter.'
  }
  if (BUILTIN_TOOL_NAMES.includes(value as McpBuiltinToolName)) {
    return 'This name is reserved by a built-in tool.'
  }
  return null
}

export function toOptionalExpiryIso(
  value: string,
  now = new Date()
): { value?: string; error?: string } {
  if (!value) return { value: undefined }
  const expiresAt = new Date(`${value}T23:59:59.999Z`)
  const latestAllowed = new Date(now)
  latestAllowed.setUTCDate(latestAllowed.getUTCDate() + 365)
  if (Number.isNaN(expiresAt.getTime())) return { error: 'Enter a valid expiration date.' }
  if (expiresAt.getTime() <= now.getTime()) return { error: 'Expiration must be in the future.' }
  if (expiresAt.getTime() > latestAllowed.getTime()) {
    return { error: 'Expiration cannot be more than 365 days away.' }
  }
  return { value: expiresAt.toISOString() }
}
