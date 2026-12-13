// Modified for the self-hosted version of ModuleX.
'use client'

import {
  createContext,
  ReactNode,
  useCallback,
  useContext,
  useReducer
} from 'react'

// Agent config schema type based on the provided example
export interface AgentConfigSchema {
  schema_version: string
  timestamp: string
  agent: {
    id: string
    name: string
    type: string
    description: string
    execution_id: string
    capabilities: string[]
  }
  model: {
    model_name: string
    provider: string | null
    parameters: Record<string, any>
    auth_mode: string | null
  }
  tools: {
    base_tools: {
      count: number
      tools: any[]
    }
    mcp_tools: {
      count: number
      tools: any[]
    }
    total_count: number
  }
  subagents: {
    count: number
    subagents: any[]
  }
  execution: {
    recursion_limit: number
    timeout: number
    stream_mode: string
    enable_subgraphs: boolean
  }
  workflow_graph: {
    nodes: any[]
    edges: any[]
    layout: string
  }
  metadata: Record<string, any>
}

interface VisulexState {
  schema: AgentConfigSchema | null
  isOpen: boolean
}

type VisulexAction =
  | { type: 'OPEN'; payload: AgentConfigSchema }
  | { type: 'CLOSE' }
  | { type: 'TOGGLE' }

const initialState: VisulexState = {
  schema: null,
  isOpen: false
}

function visulexReducer(
  state: VisulexState,
  action: VisulexAction
): VisulexState {
  switch (action.type) {
    case 'OPEN':
      return { schema: action.payload, isOpen: true }
    case 'CLOSE':
      return { ...state, isOpen: false }
    case 'TOGGLE':
      return { ...state, isOpen: !state.isOpen }
    default:
      return state
  }
}

interface VisulexContextValue {
  state: VisulexState
  open: (schema: AgentConfigSchema) => void
  close: () => void
  toggle: () => void
}

const VisulexContext = createContext<VisulexContextValue | undefined>(
  undefined
)

export function VisulexProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(visulexReducer, initialState)

  const open = useCallback((schema: AgentConfigSchema) => {
    dispatch({ type: 'OPEN', payload: schema })
  }, [])

  const close = useCallback(() => {
    dispatch({ type: 'CLOSE' })
  }, [])

  const toggle = useCallback(() => {
    dispatch({ type: 'TOGGLE' })
  }, [])

  return (
    <VisulexContext.Provider value={{ state, open, close, toggle }}>
      {children}
    </VisulexContext.Provider>
  )
}

export function useVisulex() {
  const context = useContext(VisulexContext)
  if (context === undefined) {
    throw new Error('useVisulex must be used within a VisulexProvider')
  }
  return context
}
