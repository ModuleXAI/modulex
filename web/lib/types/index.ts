import { ModelMessage, JSONValue } from 'ai'

// Local type for tool invocation to avoid complex generic constraints from 'ai' package
// This type is compatible with the UIToolInvocation from the ai package
export type ToolInvocation = {
  toolCallId: string
  toolName: string
  args: Record<string, unknown>
  state?: string
  result?: unknown
}

// Custom Message type compatible with the application's usage patterns
// This replaces the ai package's Message type which has changed significantly in v5
export type Message = {
  id: string
  role: 'user' | 'assistant' | 'system' | 'data'
  content: string
  createdAt?: Date
  annotations?: JSONValue[]
  toolInvocations?: ToolInvocation[]
  experimental_attachments?: Array<{
    name?: string
    contentType?: string
    url: string
  }>
}

export type SearchResults = {
  images: SearchResultImage[]
  results: SearchResultItem[]
  number_of_results?: number
  query: string
}

// If enabled the include_images_description is true, the images will be an array of { url: string, description: string }
// Otherwise, the images will be an array of strings
export type SearchResultImage =
  | string
  | {
      url: string
      description: string
      number_of_results?: number
    }


export type SerperSearchResults = {
  searchParameters: {
    q: string
    type: string
    engine: string
  }
  videos: SerperSearchResultItem[]
}

export type SearchResultItem = {
  title: string
  url: string
  content: string
}

export type SerperSearchResultItem = {
  title: string
  link: string
  snippet: string
  imageUrl: string
  duration: string
  source: string
  channel: string
  date: string
  position: number
}

export interface Chat extends Record<string, any> {
  id: string
  title: string
  createdAt: Date
  userId: string
  path: string
  messages: ExtendedCoreMessage[] // Note: Changed from AIMessage to ExtendedCoreMessage
  sharePath?: string
  // New backend fields
  is_private?: boolean
  creator_id?: string // User ID of the chat creator
  running_id?: string | null
  created_at?: string
  updated_at?: string
  folder?: string // Dynamic folder name from backend
}

// ExtendedCoreMessage for saveing annotations
export type ExtendedCoreMessage = Omit<ModelMessage, 'role' | 'content'> & {
  role: ModelMessage['role'] | 'data'
  content: ModelMessage['content'] | JSONValue
  // Embed annotations directly on assistant messages for persistence
  annotations?: JSONValue[]
}

export type AIMessage = {
  role: 'user' | 'assistant' | 'system' | 'function' | 'data' | 'tool'
  content: string
  id: string
  name?: string
  type?:
    | 'answer'
    | 'related'
    | 'skip'
    | 'inquiry'
    | 'input'
    | 'input_related'
    | 'tool'
    | 'followup'
    | 'end'
}

// Re-export ChatMessage from chats API
export type { ChatMessage } from '@/lib/api/chats'
