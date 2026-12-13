// Modified for the self-hosted version of ModuleX.
/**
 * Research Agent Stream Parser
 *
 * Parses and processes streaming responses from the research agent orchestration system.
 * Handles dynamic tool executions, message content blocks, and artifact generation.
 */

export type StreamMessageType =
  | 'planning'
  | 'user'
  | 'assistant'
  | 'tool_execution'
  | 'artifact_ready'
  | 'system_status'
  | 'completion'

export type ContentBlock = TextBlock | ToolUseBlock

export interface TextBlock {
  type: 'text'
  text: string
}

export interface ToolUseBlock {
  type: 'tool_use'
  id: string
  name: string
  input: Record<string, any>
}

export interface RawMessage {
  role: 'human' | 'ai' | 'tool'
  content: string | ContentBlock[]
}

export interface StreamChunk {
  type?: 'planning' | 'done'
  message?: string
  meta?: {
    model?: string
    provider?: string
    auth_mode?: string
  }
  messages?: RawMessage[]
  files?: Record<string, string>
}

export interface ProcessedMessage {
  id: string
  type: StreamMessageType
  content?: string
  toolName?: string
  toolInput?: Record<string, any>
  toolId?: string
  fileName?: string
  fileContent?: string
  files?: Record<string, string>
  timestamp: number
  isComplete?: boolean
}

export interface StreamState {
  messages: ProcessedMessage[]
  activeTools: Set<string>
  artifacts: Map<string, { path: string; content: string; timestamp: number }>
  isStreaming: boolean
  isComplete: boolean
  startTime: number
  lastChunkTime: number
}

// Tool configuration for dynamic label generation
const toolConfig: Record<string, {
  icon: string
  getLabel: (input: Record<string, any>) => string
  relevantFields: string[]
}> = {
  'write_file': {
    icon: 'FileText',
    getLabel: (input) => `Writing file: ${input.file_path || 'unknown'}`,
    relevantFields: ['file_path', 'content']
  },
  'task': {
    icon: 'Search',
    getLabel: (input) => {
      const subagent = input.subagent_type || 'task'
      return `Running ${subagent.replace('-agent', '').replace(/-/g, ' ')}`
    },
    relevantFields: ['description', 'subagent_type']
  },
  'read_file': {
    icon: 'FileSearch',
    getLabel: (input) => `Reading file: ${input.file_path || 'unknown'}`,
    relevantFields: ['file_path']
  },
  'search': {
    icon: 'Search',
    getLabel: (input) => `Searching: ${input.query || 'unknown'}`,
    relevantFields: ['query']
  },
  'default': {
    icon: 'Loader',
    getLabel: (input) => {
      const keys = Object.keys(input).filter(k => typeof input[k] === 'string')
      return keys.length > 0 ? `Executing operation` : 'Processing'
    },
    relevantFields: []
  }
}

/**
 * Gets display information for a tool
 */
export function getToolDisplay(toolName: string, input: Record<string, any>) {
  const config = toolConfig[toolName] || toolConfig.default
  const relevantFields = config.relevantFields.length > 0
    ? config.relevantFields
    : Object.keys(input).filter(k => typeof input[k] === 'string')

  return {
    icon: config.icon,
    label: config.getLabel(input),
    details: relevantFields
      .map(field => input[field])
      .filter(Boolean)
  }
}

/**
 * Identifies the primary artifact file from a files object
 */
export function identifyFinalArtifact(files: Record<string, string>): { path: string; content: string } | null {
  if (!files || Object.keys(files).length === 0) return null

  // Priority order for final report detection
  const priorities: Array<string | ((path: string) => boolean)> = [
    '/final_report.md',
    '/report.md',
    (path: string) => path.endsWith('.md'),
    (path: string) => path.includes('report'),
    (path: string) => Object.keys(files)[0] === path // First file as fallback
  ]

  for (const priority of priorities) {
    if (typeof priority === 'string' && files[priority]) {
      return { path: priority, content: files[priority] }
    } else if (typeof priority === 'function') {
      const path = Object.keys(files).find(priority)
      if (path) return { path, content: files[path] }
    }
  }

  return null
}

/**
 * Generates a preview of content
 */
export function generatePreview(content: string, maxLength: number = 500): string {
  if (!content) return ''

  // For markdown, try to get first paragraph
  const paragraphs = content.split('\n\n')
  const firstParagraph = paragraphs[0]

  if (firstParagraph && firstParagraph.length <= maxLength) {
    return firstParagraph
  }

  // Otherwise truncate with ellipsis
  return content.substring(0, maxLength).trim() + '...'
}

/**
 * Extracts title from markdown content
 */
export function extractTitle(content: string): string | null {
  const match = content.match(/^#\s+(.+)$/m)
  return match ? match[1] : null
}

/**
 * Detects artifact type from file name
 */
export function detectArtifactType(fileName: string): 'markdown' | 'html' | 'json' | 'text' {
  const ext = fileName.split('.').pop()?.toLowerCase()

  const typeMap: Record<string, 'markdown' | 'html' | 'json' | 'text'> = {
    'md': 'markdown',
    'html': 'html',
    'json': 'json',
    'txt': 'text'
  }

  return typeMap[ext || ''] || 'text'
}
