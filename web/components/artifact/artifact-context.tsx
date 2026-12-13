// Modified for the self-hosted version of ModuleX.
'use client'

import {
  createContext,
  ReactNode,
  useCallback,
  useContext,
  useEffect,
  useReducer,
  useRef
} from 'react'
import { useShellStore } from '@/stores/shell-store'

// Local type for tool invocation to avoid complex generic constraints from 'ai' package
type LocalToolInvocation = {
  toolCallId: string
  toolName: string
  args: Record<string, unknown>
  state?: string
  result?: unknown
}

// Part types as seen in render-message.tsx
export type TextPart = {
  type: 'text'
  text: string
}

export type ReasoningPart = {
  type: 'reasoning'
  reasoningText: string
}

export type ToolInvocationPart = {
  type: 'tool-invocation'
  toolInvocation: LocalToolInvocation
}

export type StreamFilesPart = {
  type: 'stream-files'
  files: Record<string, string>
  selectedFile?: string
}

export type Part = TextPart | ReasoningPart | ToolInvocationPart | StreamFilesPart

interface ArtifactState {
  part: Part | null
  isOpen: boolean
}

type ArtifactAction =
  | { type: 'OPEN'; payload: Part }
  | { type: 'CLOSE' }
  | { type: 'UPDATE'; payload: Part }

const initialState: ArtifactState = {
  part: null,
  isOpen: false
}

function artifactReducer(
  state: ArtifactState,
  action: ArtifactAction
): ArtifactState {
  switch (action.type) {
    case 'OPEN':
      return { part: action.payload, isOpen: true }
    case 'UPDATE':
      return { ...state, part: action.payload }
    case 'CLOSE':
      return { ...state, isOpen: false }
    default:
      return state
  }
}

interface ArtifactContextValue {
  state: ArtifactState
  open: (part: Part, shouldCloseSidebar?: boolean) => void
  update: (part: Part) => void
  close: () => void
}

const ArtifactContext = createContext<ArtifactContextValue | undefined>(
  undefined
)

export function ArtifactProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(artifactReducer, initialState)
  // Shell translation: the artifact competes for width with the 240px
  // second panel (formerly the primary sidebar).
  const sidebarOpen = useShellStore(state => state.showPanel)
  const setOpen = useShellStore(state => state.setShowPanel)
  const prevSidebarOpenRef = useRef(sidebarOpen)

  const close = useCallback(() => {
    dispatch({ type: 'CLOSE' })
    try {
      window.dispatchEvent(new CustomEvent('artifact-closed'))
    } catch {}
  }, [])

  // Close artifact only when sidebar transitions from closed to open (not when both are already open)
  useEffect(() => {
    const prevSidebarOpen = prevSidebarOpenRef.current
    const sidebarJustOpened = sidebarOpen && !prevSidebarOpen

    if (sidebarJustOpened && state.isOpen) {
      close()
    }

    prevSidebarOpenRef.current = sidebarOpen
  }, [sidebarOpen, state.isOpen, close])

  const open = (part: Part, shouldCloseSidebar: boolean = false) => {
    dispatch({ type: 'OPEN', payload: part })
    // Only close sidebar if explicitly requested (e.g., when auto-opening during response)
    if (shouldCloseSidebar) {
      setOpen(false)
    }
    try {
      window.dispatchEvent(new CustomEvent('artifact-opened'))
    } catch {}
  }

  const update = useCallback((part: Part) => {
    dispatch({ type: 'UPDATE', payload: part })
  }, [])

  return (
    <ArtifactContext.Provider value={{ state, open, update, close }}>
      {children}
    </ArtifactContext.Provider>
  )
}

export function useArtifact() {
  const context = useContext(ArtifactContext)
  if (context === undefined) {
    throw new Error('useArtifact must be used within an ArtifactProvider')
  }
  return context
}
