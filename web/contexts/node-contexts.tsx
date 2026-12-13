"use client"

import { createContext, useContext, useMemo, ReactNode } from 'react'
import type { ToolDefinition, Provider } from '@/lib/drafts/types'

/**
 * Node contexts split from the original monolithic NodeContext.
 * This separation allows for more granular re-renders:
 * - NodeExecutionContext: Changes during workflow runs (frequent)
 * - NodeSelectionContext: Changes during user interactions (moderate)
 * - NodeActionsContext: Stable callbacks and config (rare changes)
 */

// ============================================================================
// Execution Context - Changes frequently during workflow runs
// ============================================================================

export interface NodeExecutionContextValue {
  executionState: Record<string, 'pending' | 'running' | 'completed' | 'error'>
  isRunning: boolean
  nodeOutputs: Record<string, any>
  interruptData: { nodeId: string; message: string; resumeSchema?: any } | null
}

const NodeExecutionContext = createContext<NodeExecutionContextValue | null>(null)

export const useNodeExecutionContext = () => {
  const context = useContext(NodeExecutionContext)
  if (!context) {
    throw new Error('useNodeExecutionContext must be used within a NodeExecutionContext.Provider')
  }
  return context
}

// ============================================================================
// Selection Context - Changes during user interactions
// ============================================================================

// Which node-anchored floating panel is currently open (drives the action
// rail's active-button state on that node).
export type OpenNodePanel = { nodeId: string; kind: 'replace' | 'quick-add' } | null

export interface NodeSelectionContextValue {
  isChatTargetSelectionMode: boolean
  chatSelectedTargets: string[]
  invalidNodeIds: Set<string>
  selectedNodeId: string | null
  openNodePanel: OpenNodePanel
  // Also exposed here (not only in Actions) so display-only nodes (start/end)
  // can read canvas density without subscribing to the callback-bearing
  // Actions value, whose identity churns with nodes state.
  isCompactNode: boolean
}

const NodeSelectionContext = createContext<NodeSelectionContextValue | null>(null)

export const useNodeSelectionContext = () => {
  const context = useContext(NodeSelectionContext)
  if (!context) {
    throw new Error('useNodeSelectionContext must be used within a NodeSelectionContext.Provider')
  }
  return context
}

// ============================================================================
// Actions Context - Stable callbacks and config (rarely changes)
// ============================================================================

export interface NodeActionsContextValue {
  isViewOnly: boolean
  isCompactNode: boolean
  onDelete: (nodeId: string) => void
  onOutputClick: (nodeId: string, nodeLabel: string, output: any) => void
  onDuplicate: (nodeId: string) => void
  onToggleEnabled: (nodeId: string) => void
  // Opens the Replace panel for this node (absent = affordance hidden).
  onReplace?: (nodeId: string) => void
  // Opens the Add-elements panel for this node (absent = affordance hidden).
  onAddElements?: (nodeId: string) => void
  // Opens the side-peek Config tab for this node (absent = affordance hidden).
  onEdit?: (nodeId: string) => void
  // Commits an inline node rename (absent = Rename hidden). Replaces the
  // rename affordance of the removed inspector header.
  onRename?: (nodeId: string, label: string) => void
}

const NodeActionsContext = createContext<NodeActionsContextValue | null>(null)

export const useNodeActionsContext = () => {
  const context = useContext(NodeActionsContext)
  if (!context) {
    throw new Error('useNodeActionsContext must be used within a NodeActionsContext.Provider')
  }
  return context
}

// ============================================================================
// Catalog Context - builder-details catalog + on-node config/quick-add wiring
// Read once by every node so tool logos, inline model/config editing, and the
// quick-add picker don't each spin up their own builder-details subscription.
// ============================================================================

export interface NodeCatalogContextValue {
  availableTools: ToolDefinition[]
  providers: Provider[]
  onConfigChange: (nodeId: string, updates: Record<string, unknown>) => void
  onQuickAdd?: (sourceNodeId: string, sourceHandleId?: string) => void
  // Credential awareness for the on-node "Connect {integration}" state.
  // Both optional so preview/harness contexts stay valid without wiring.
  hasCredentialForIntegration?: (integrationName: string) => boolean
  onAddCredential?: (integrationName: string) => void
}

const NodeCatalogContext = createContext<NodeCatalogContextValue | null>(null)

export const useNodeCatalogContext = () => {
  const context = useContext(NodeCatalogContext)
  if (!context) {
    throw new Error('useNodeCatalogContext must be used within a NodeCatalogContext.Provider')
  }
  return context
}

// ============================================================================
// Combined hook for components that need all contexts
// ============================================================================

export const useNodeContext = () => {
  const execution = useNodeExecutionContext()
  const selection = useNodeSelectionContext()
  const actions = useNodeActionsContext()
  const catalog = useNodeCatalogContext()

  return {
    ...execution,
    ...selection,
    ...actions,
    ...catalog,
  }
}

// ============================================================================
// Provider Component
// ============================================================================

interface NodeContextProviderProps {
  children: ReactNode
  // Execution context values
  executionState: Record<string, 'pending' | 'running' | 'completed' | 'error'>
  isRunning: boolean
  nodeOutputs: Record<string, any>
  interruptData: { nodeId: string; message: string; resumeSchema?: any } | null
  // Selection context values
  isChatTargetSelectionMode: boolean
  chatSelectedTargets: string[]
  invalidNodeIds: Set<string>
  selectedNodeId: string | null
  openNodePanel?: OpenNodePanel
  // Actions context values
  isViewOnly: boolean
  isCompactNode: boolean
  onDelete: (nodeId: string) => void
  onOutputClick: (nodeId: string, nodeLabel: string, output: any) => void
  onDuplicate: (nodeId: string) => void
  onToggleEnabled: (nodeId: string) => void
  onReplace?: (nodeId: string) => void
  onAddElements?: (nodeId: string) => void
  onEdit?: (nodeId: string) => void
  onRename?: (nodeId: string, label: string) => void
  // Catalog context values
  availableTools: ToolDefinition[]
  providers: Provider[]
  onConfigChange: (nodeId: string, updates: Record<string, unknown>) => void
  onQuickAdd?: (sourceNodeId: string, sourceHandleId?: string) => void
  hasCredentialForIntegration?: (integrationName: string) => boolean
  onAddCredential?: (integrationName: string) => void
}

export function NodeContextProvider({
  children,
  // Execution
  executionState,
  isRunning,
  nodeOutputs,
  interruptData,
  // Selection
  isChatTargetSelectionMode,
  chatSelectedTargets,
  invalidNodeIds,
  selectedNodeId,
  openNodePanel = null,
  // Actions
  isViewOnly,
  isCompactNode,
  onDelete,
  onOutputClick,
  onDuplicate,
  onToggleEnabled,
  onReplace,
  onAddElements,
  onEdit,
  onRename,
  // Catalog
  availableTools,
  providers,
  onConfigChange,
  onQuickAdd,
  hasCredentialForIntegration,
  onAddCredential,
}: NodeContextProviderProps) {
  // Memoize each context value separately for optimal re-render performance
  const executionValue = useMemo<NodeExecutionContextValue>(() => ({
    executionState,
    isRunning,
    nodeOutputs,
    interruptData,
  }), [executionState, isRunning, nodeOutputs, interruptData])

  const selectionValue = useMemo<NodeSelectionContextValue>(() => ({
    isChatTargetSelectionMode,
    chatSelectedTargets,
    invalidNodeIds,
    selectedNodeId,
    openNodePanel,
    isCompactNode,
  }), [isChatTargetSelectionMode, chatSelectedTargets, invalidNodeIds, selectedNodeId, openNodePanel, isCompactNode])

  const actionsValue = useMemo<NodeActionsContextValue>(() => ({
    isViewOnly,
    isCompactNode,
    onDelete,
    onOutputClick,
    onDuplicate,
    onToggleEnabled,
    onReplace,
    onAddElements,
    onEdit,
    onRename,
  }), [isViewOnly, isCompactNode, onDelete, onOutputClick, onDuplicate, onToggleEnabled, onReplace, onAddElements, onEdit, onRename])

  const catalogValue = useMemo<NodeCatalogContextValue>(() => ({
    availableTools,
    providers,
    onConfigChange,
    onQuickAdd,
    hasCredentialForIntegration,
    onAddCredential,
  }), [availableTools, providers, onConfigChange, onQuickAdd, hasCredentialForIntegration, onAddCredential])

  return (
    <NodeExecutionContext.Provider value={executionValue}>
      <NodeSelectionContext.Provider value={selectionValue}>
        <NodeActionsContext.Provider value={actionsValue}>
          <NodeCatalogContext.Provider value={catalogValue}>
            {children}
          </NodeCatalogContext.Provider>
        </NodeActionsContext.Provider>
      </NodeSelectionContext.Provider>
    </NodeExecutionContext.Provider>
  )
}
