'use client'

import { create } from 'zustand'
import type { UserPresence, PendingOperation, BroadcastEvent, CursorMovedEvent, JoinedEvent, WorkflowListItem } from '@/lib/websocket/types'

/**
 * Workflow Sync Store
 *
 * Manages the state for real-time workflow collaboration:
 * - Connection state
 * - Workflow version (for conflict detection)
 * - Active users and their presence
 * - Node locks
 * - Pending operations (for optimistic updates)
 * - Remote user cursors
 */

// Performance constants
const MAX_REMOTE_CURSORS = 50 // Maximum number of remote cursors to track (prevents memory growth)
const STALE_CURSOR_TIMEOUT = 60000 // 1 minute in ms

// Remote cursor position from other users
export interface RemoteCursor {
  userId: string
  userName: string
  color: string
  x: number
  y: number
  nodeId?: string
  lastUpdate: number // timestamp for cleanup
}

interface WorkflowSyncState {
  // Connection
  workflowId: string | null
  isConnected: boolean
  isConnecting: boolean
  connectionError: Error | null
  notFound: boolean // Workflow not found via WebSocket

  // Versioning
  version: number
  lastSyncedAt: string | null
  isSaving: boolean

  // Presence
  users: UserPresence[]
  currentUserId: string | null

  // Locks
  nodeLocks: Record<string, string> // nodeId -> userId
  myLocks: Set<string>

  // Pending operations (for optimistic updates)
  pendingOperations: Map<string, PendingOperation>

  // External updates (from other users)
  lastExternalUpdate: BroadcastEvent | null
  externalUpdateCounter: number // Increments to trigger re-renders

  // Remote cursors (from other users)
  remoteCursors: Map<string, RemoteCursor> // userId -> cursor data

  // Loaded workflow from WebSocket joined event
  loadedWorkflow: JoinedEvent['workflow'] | null
  loadedWorkflowVersion: number
  loadedWorkflowCounter: number // Increments to trigger re-renders even when version is same
  loadedWorkflowLiveDeploymentId: string | null | undefined // undefined = not loaded, null = no deployment

  // Workflow list (organization-wide, from WebSocket)
  workflowList: WorkflowListItem[]
  workflowListTotal: number
  workflowListLoaded: boolean // true once we've received at least one workflows_list event
  // true while the list is a REST seed (possibly stale snapshot) rather than
  // the socket's authoritative WORKFLOWS_LIST — safe to RENDER, but actions
  // that commit to an id (the list page's auto-redirect) must wait it out.
  workflowListProvisional: boolean

  // Actions - Connection
  setWorkflowId: (id: string | null) => void
  setConnected: (connected: boolean) => void
  setConnecting: (connecting: boolean) => void
  setConnectionError: (error: Error | null) => void
  setNotFound: (notFound: boolean) => void
  setCurrentUserId: (userId: string | null) => void

  // Actions - Versioning
  setVersion: (version: number) => void
  setLastSyncedAt: (time: string | null) => void
  setSaving: (saving: boolean) => void

  // Actions - Presence
  updateUsers: (users: UserPresence[]) => void
  addUser: (user: UserPresence) => void
  removeUser: (userId: string) => void
  updateUserCursor: (userId: string, nodeId: string | null) => void
  updateUserIdleState: (userId: string, isIdle: boolean) => void

  // Actions - Locks
  setNodeLocks: (locks: Record<string, string>) => void
  setLock: (nodeId: string, userId: string) => void
  removeLock: (nodeId: string) => void
  addMyLock: (nodeId: string) => void
  removeMyLock: (nodeId: string) => void
  clearMyLocks: () => void

  // Actions - Pending Operations
  addPendingOperation: (op: PendingOperation) => void
  updatePendingOperation: (id: string, status: PendingOperation['status']) => void
  removePendingOperation: (id: string) => void
  clearPendingOperations: () => void

  // Actions - External Updates
  setExternalUpdate: (event: BroadcastEvent) => void
  clearExternalUpdate: () => void

  // Actions - Remote Cursors
  updateRemoteCursor: (cursor: CursorMovedEvent) => void
  removeRemoteCursor: (userId: string) => void
  clearRemoteCursors: () => void
  cleanupStaleCursors: () => void

  // Actions - Loaded Workflow
  setLoadedWorkflow: (workflow: JoinedEvent['workflow'], version: number, liveDeploymentId?: string | null) => void
  clearLoadedWorkflow: () => void

  // Actions - Workflow List
  setWorkflowList: (workflows: WorkflowListItem[], total: number) => void
  seedWorkflowList: (workflows: WorkflowListItem[], total: number) => void
  clearWorkflowList: () => void
  removeWorkflowFromList: (workflowId: string) => void

  // Helper getters
  isNodeLockedByOther: (nodeId: string) => boolean
  getNodeLockOwner: (nodeId: string) => UserPresence | null
  isMyLock: (nodeId: string) => boolean

  // Reset
  reset: () => void
  // Reset only workflow-specific state (preserves organization-wide data like workflowList)
  resetWorkflowState: () => void
}

const initialState = {
  workflowId: null,
  isConnected: false,
  isConnecting: false,
  connectionError: null,
  notFound: false,
  version: 0,
  lastSyncedAt: null,
  isSaving: false,
  users: [],
  currentUserId: null,
  nodeLocks: {},
  myLocks: new Set<string>(),
  pendingOperations: new Map<string, PendingOperation>(),
  lastExternalUpdate: null as BroadcastEvent | null,
  externalUpdateCounter: 0,
  remoteCursors: new Map<string, RemoteCursor>(),
  loadedWorkflow: null as JoinedEvent['workflow'] | null,
  loadedWorkflowVersion: 0,
  loadedWorkflowCounter: 0,
  loadedWorkflowLiveDeploymentId: undefined as string | null | undefined,
  workflowList: [] as WorkflowListItem[],
  workflowListTotal: 0,
  workflowListLoaded: false,
  workflowListProvisional: false,
}

export const useWorkflowSyncStore = create<WorkflowSyncState>((set, get) => ({
  ...initialState,

  // Connection Actions
  setWorkflowId: (id) => set({ workflowId: id }),

  setConnected: (connected) =>
    set({
      isConnected: connected,
      isConnecting: false,
      connectionError: connected ? null : get().connectionError,
    }),

  setConnecting: (connecting) =>
    set({
      isConnecting: connecting,
      connectionError: connecting ? null : get().connectionError,
    }),

  setConnectionError: (error) =>
    set({
      connectionError: error,
      isConnecting: false,
    }),

  setNotFound: (notFound) =>
    set({
      notFound,
      isConnecting: false,
    }),

  setCurrentUserId: (userId) => set({ currentUserId: userId }),

  // Versioning Actions
  setVersion: (version) => set({ version }),

  setLastSyncedAt: (time) => set({ lastSyncedAt: time }),

  setSaving: (saving) => set({ isSaving: saving }),

  // Presence Actions
  updateUsers: (users) =>
    set((state) => {
      // Get the set of active user IDs
      const activeUserIds = new Set(users.map((u) => u.userId))

      // Remove cursors for users who are no longer in the room
      const newCursors = new Map(state.remoteCursors)
      let cursorsChanged = false
      for (const [userId] of state.remoteCursors) {
        if (!activeUserIds.has(userId)) {
          newCursors.delete(userId)
          cursorsChanged = true
        }
      }

      return {
        users,
        ...(cursorsChanged ? { remoteCursors: newCursors } : {}),
      }
    }),

  addUser: (user) =>
    set((state) => ({
      users: state.users.some((u) => u.userId === user.userId)
        ? state.users.map((u) => (u.userId === user.userId ? user : u))
        : [...state.users, user],
    })),

  removeUser: (userId) =>
    set((state) => ({
      users: state.users.filter((u) => u.userId !== userId),
    })),

  updateUserCursor: (userId, nodeId) =>
    set((state) => ({
      users: state.users.map((u) =>
        u.userId === userId ? { ...u, cursor: nodeId ? { nodeId } : null } : u
      ),
    })),

  updateUserIdleState: (userId, isIdle) =>
    set((state) => ({
      users: state.users.map((u) =>
        u.userId === userId ? { ...u, isIdle } : u
      ),
    })),

  // Lock Actions
  setNodeLocks: (locks) => set({ nodeLocks: locks }),

  setLock: (nodeId, userId) =>
    set((state) => ({
      nodeLocks: { ...state.nodeLocks, [nodeId]: userId },
    })),

  removeLock: (nodeId) =>
    set((state) => {
      const { [nodeId]: _, ...rest } = state.nodeLocks
      return { nodeLocks: rest }
    }),

  addMyLock: (nodeId) =>
    set((state) => ({
      myLocks: new Set([...state.myLocks, nodeId]),
    })),

  removeMyLock: (nodeId) =>
    set((state) => {
      const newLocks = new Set(state.myLocks)
      newLocks.delete(nodeId)
      return { myLocks: newLocks }
    }),

  clearMyLocks: () => set({ myLocks: new Set() }),

  // Pending Operations Actions
  addPendingOperation: (op) =>
    set((state) => {
      const newOps = new Map(state.pendingOperations)
      newOps.set(op.id, op)
      return { pendingOperations: newOps }
    }),

  updatePendingOperation: (id, status) =>
    set((state) => {
      const newOps = new Map(state.pendingOperations)
      const op = newOps.get(id)
      if (op) {
        newOps.set(id, { ...op, status })
      }
      return { pendingOperations: newOps }
    }),

  removePendingOperation: (id) =>
    set((state) => {
      const newOps = new Map(state.pendingOperations)
      newOps.delete(id)
      return { pendingOperations: newOps }
    }),

  clearPendingOperations: () =>
    set({ pendingOperations: new Map() }),

  // External Update Actions
  setExternalUpdate: (event) =>
    set((state) => ({
      lastExternalUpdate: event,
      externalUpdateCounter: state.externalUpdateCounter + 1,
    })),

  clearExternalUpdate: () =>
    set({ lastExternalUpdate: null }),

  // Remote Cursor Actions
  updateRemoteCursor: (cursor) =>
    set((state) => {
      const newCursors = new Map(state.remoteCursors)
      newCursors.set(cursor.userId, {
        userId: cursor.userId,
        userName: cursor.userName,
        color: cursor.color,
        x: cursor.x,
        y: cursor.y,
        nodeId: cursor.nodeId,
        lastUpdate: Date.now(),
      })

      // Prevent memory growth: limit cursor count by removing oldest if exceeded
      if (newCursors.size > MAX_REMOTE_CURSORS) {
        let oldestUserId: string | null = null
        let oldestTime = Infinity
        for (const [userId, c] of newCursors) {
          if (c.lastUpdate < oldestTime) {
            oldestTime = c.lastUpdate
            oldestUserId = userId
          }
        }
        if (oldestUserId) {
          newCursors.delete(oldestUserId)
        }
      }

      return { remoteCursors: newCursors }
    }),

  removeRemoteCursor: (userId) =>
    set((state) => {
      const newCursors = new Map(state.remoteCursors)
      newCursors.delete(userId)
      return { remoteCursors: newCursors }
    }),

  clearRemoteCursors: () =>
    set({ remoteCursors: new Map() }),

  cleanupStaleCursors: () =>
    set((state) => {
      const now = Date.now()
      const newCursors = new Map(state.remoteCursors)
      let changed = false

      for (const [userId, cursor] of state.remoteCursors) {
        if (now - cursor.lastUpdate > STALE_CURSOR_TIMEOUT) {
          newCursors.delete(userId)
          changed = true
        }
      }

      return changed ? { remoteCursors: newCursors } : {}
    }),

  // Loaded Workflow Actions
  setLoadedWorkflow: (workflow, version, liveDeploymentId) =>
    set((state) => ({
      loadedWorkflow: workflow,
      loadedWorkflowVersion: version,
      loadedWorkflowCounter: state.loadedWorkflowCounter + 1, // Always increment to trigger re-render
      loadedWorkflowLiveDeploymentId: liveDeploymentId,
    })),

  clearLoadedWorkflow: () =>
    set({ loadedWorkflow: null, loadedWorkflowVersion: 0, loadedWorkflowLiveDeploymentId: undefined }),

  // Workflow List Actions
  setWorkflowList: (workflows, total) =>
    set({
      workflowList: workflows,
      workflowListTotal: total,
      workflowListLoaded: true,
      workflowListProvisional: false,
    }),

  // REST snapshot fill while the socket round-trip is in flight — never
  // overwrites socket data (callers gate on !workflowListLoaded).
  seedWorkflowList: (workflows, total) =>
    set({
      workflowList: workflows,
      workflowListTotal: total,
      workflowListLoaded: true,
      workflowListProvisional: true,
    }),

  clearWorkflowList: () =>
    set({
      workflowList: [],
      workflowListTotal: 0,
      workflowListLoaded: false,
      workflowListProvisional: false,
    }),

  removeWorkflowFromList: (workflowId) => {
    const { workflowList, workflowListTotal } = get()
    const filtered = workflowList.filter((w) => w.id !== workflowId)
    set({
      workflowList: filtered,
      workflowListTotal: Math.max(0, workflowListTotal - (filtered.length < workflowList.length ? 1 : 0)),
    })
  },

  // Helper Getters
  isNodeLockedByOther: (nodeId) => {
    const state = get()
    const lockOwner = state.nodeLocks[nodeId]
    return !!lockOwner && lockOwner !== state.currentUserId
  },

  getNodeLockOwner: (nodeId) => {
    const state = get()
    const lockOwnerId = state.nodeLocks[nodeId]
    if (!lockOwnerId) return null
    return state.users.find((u) => u.userId === lockOwnerId) || null
  },

  isMyLock: (nodeId) => {
    const state = get()
    return state.myLocks.has(nodeId)
  },

  // Reset
  reset: () =>
    set({
      ...initialState,
      myLocks: new Set<string>(),
      pendingOperations: new Map<string, PendingOperation>(),
      lastExternalUpdate: null,
      externalUpdateCounter: 0,
      remoteCursors: new Map<string, RemoteCursor>(),
      loadedWorkflow: null,
      loadedWorkflowVersion: 0,
      loadedWorkflowCounter: 0,
      loadedWorkflowLiveDeploymentId: undefined,
      workflowList: [],
      workflowListTotal: 0,
      workflowListLoaded: false,
    }),

  // Reset only workflow-specific state (preserves organization-wide data like workflowList)
  resetWorkflowState: () =>
    set((state) => ({
      // Reset connection state
      workflowId: null,
      isConnected: false,
      isConnecting: false,
      connectionError: null,
      notFound: false,
      // Reset versioning
      version: 0,
      lastSyncedAt: null,
      isSaving: false,
      // Reset presence
      users: [],
      currentUserId: null,
      // Reset locks
      nodeLocks: {},
      myLocks: new Set<string>(),
      // Reset pending operations
      pendingOperations: new Map<string, PendingOperation>(),
      // Reset external updates
      lastExternalUpdate: null,
      externalUpdateCounter: 0,
      // Reset remote cursors
      remoteCursors: new Map<string, RemoteCursor>(),
      // Reset loaded workflow
      loadedWorkflow: null,
      loadedWorkflowVersion: 0,
      loadedWorkflowCounter: 0,
      loadedWorkflowLiveDeploymentId: undefined,
      // PRESERVE workflowList, workflowListTotal, workflowListLoaded
      // These are organization-wide and should persist across workflow navigation
    })),
}))

/**
 * Subscribe to organization changes to reset the store
 * Uses a flag to prevent duplicate listeners during hot reload
 */
declare global {
  interface Window {
    __workflow_sync_store_listener_added__?: boolean
  }
}

if (typeof window !== 'undefined' && !window.__workflow_sync_store_listener_added__) {
  window.__workflow_sync_store_listener_added__ = true

  const handleOrganizationChange = () => {
    useWorkflowSyncStore.getState().reset()
  }

  window.addEventListener('organization-changed', handleOrganizationChange)
}
