import type {
  McpDetailSection,
  McpServer,
  McpSettingsView,
  OneTimeMcpKey,
} from '@/types/mcp-publishing'

export interface McpSettingsState {
  organizationId: string | null
  view: McpSettingsView
  secretDiscardedByOrganizationChange: boolean
}

export type McpSettingsEvent =
  | { type: 'START_CREATE' }
  | { type: 'SET_CREATE_STEP'; step: 1 | 2 }
  | { type: 'OPEN_DETAIL'; serverId: string; section?: McpDetailSection }
  | {
      type: 'SHOW_CREATED_SECRET'
      server: McpServer
      key: OneTimeMcpKey
    }
  | { type: 'SHOW_ROTATED_SECRET'; server: McpServer; key: OneTimeMcpKey }
  | { type: 'RETURN_TO_LIST' }
  | { type: 'ORGANIZATION_CHANGED'; organizationId: string | null }
  | { type: 'CLEAR_ORGANIZATION_CHANGE_NOTICE' }

export function createInitialMcpSettingsState(
  organizationId: string | null
): McpSettingsState {
  return {
    organizationId,
    view: { type: 'list' },
    secretDiscardedByOrganizationChange: false,
  }
}

export function canRevealMcpSecret(
  originatingOrganizationId: string,
  currentOrganizationId: string | null
): boolean {
  return Boolean(currentOrganizationId && originatingOrganizationId === currentOrganizationId)
}

export function mcpSettingsReducer(
  state: McpSettingsState,
  event: McpSettingsEvent
): McpSettingsState {
  switch (event.type) {
    case 'START_CREATE':
      return { ...state, view: { type: 'create', step: 1 } }
    case 'SET_CREATE_STEP':
      return { ...state, view: { type: 'create', step: event.step } }
    case 'OPEN_DETAIL':
      return {
        ...state,
        view: {
          type: 'detail',
          serverId: event.serverId,
          section: event.section ?? 'overview',
        },
      }
    case 'SHOW_CREATED_SECRET':
      return {
        ...state,
        view: {
          type: 'secret',
          server: event.server,
          key: event.key,
        },
      }
    case 'SHOW_ROTATED_SECRET':
      return {
        ...state,
        view: {
          type: 'rotation-secret',
          server: event.server,
          key: event.key,
        },
      }
    case 'RETURN_TO_LIST':
      return { ...state, view: { type: 'list' } }
    case 'ORGANIZATION_CHANGED':
      return {
        organizationId: event.organizationId,
        view: { type: 'list' },
        secretDiscardedByOrganizationChange:
          state.view.type === 'secret' || state.view.type === 'rotation-secret',
      }
    case 'CLEAR_ORGANIZATION_CHANGE_NOTICE':
      return { ...state, secretDiscardedByOrganizationChange: false }
  }
}
