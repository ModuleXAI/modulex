// Modified for the self-hosted version of ModuleX.
'use client'

import { McpInlineConfirmation } from '@/components/mcp/mcp-inline-confirmation'
import { McpOneTimeKey } from '@/components/mcp/mcp-one-time-key'
import { McpServerCreate } from '@/components/mcp/mcp-server-create'
import { McpServerDetail } from '@/components/mcp/mcp-server-detail'
import { McpServerList } from '@/components/mcp/mcp-server-list'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { useAppOrganization } from '@/hooks/use-app-organization'
import { useOrganizationRole } from '@/hooks/use-organization-role'
import {
  invalidateServerCollections,
  mcpPublishingKeys,
} from '@/hooks/use-mcp-publishing-query'
import {
  canRevealMcpSecret,
  createInitialMcpSettingsState,
  mcpSettingsReducer,
} from '@/lib/mcp/settings-state'
import {
  type SettingsNavigationIntent,
  useSettingsDialogStore,
} from '@/stores/settings-dialog-store'
import { AlertCircle, Building2, ShieldAlert } from 'lucide-react'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useLayoutEffect, useReducer, useRef, useState } from 'react'

interface McpSettingsContentProps {
  active: boolean
}

interface PendingSecretNavigation {
  intent: SettingsNavigationIntent
  secretId: string
}

interface PendingSecretOperation {
  id: string
  organizationId: string
}

export function McpSettingsContent({ active }: McpSettingsContentProps) {
  const { organization, organizationId, isLoading: organizationLoading } = useAppOrganization()
  const { isAdmin, isOwner, isLoading: roleLoading } = useOrganizationRole()
  const [state, dispatch] = useReducer(
    mcpSettingsReducer,
    organizationId,
    createInitialMcpSettingsState
  )
  const [pendingNavigation, setPendingNavigation] = useState<PendingSecretNavigation | null>(null)
  const [pendingSecretOperation, setPendingSecretOperation] = useState<PendingSecretOperation | null>(null)
  const [deletedServer, setDeletedServer] = useState<{ name: string; organizationId: string } | null>(null)
  const queryClient = useQueryClient()
  const previousOrganizationId = useRef<string | null>(organizationId)
  const currentOrganizationId = useRef<string | null>(organizationId)
  const secretOperationSequence = useRef(0)
  const contentRoot = useRef<HTMLDivElement>(null)
  const returnFocusServerId = useRef<string | null>(null)
  const returnFocusCreate = useRef(false)
  const setNavigationGuard = useSettingsDialogStore(value => value.setNavigationGuard)
  const closeSettings = useSettingsDialogStore(value => value.closeSettings)
  const setActiveTab = useSettingsDialogStore(value => value.setActiveTab)
  const reduceMotion = useReducedMotion()

  const explicitRole = organization?.role?.toLocaleLowerCase()
  const canManage = Boolean(
    (explicitRole === 'owner' || explicitRole === 'admin') && (isOwner || isAdmin)
  )
  const queriesEnabled = active && Boolean(organizationId) && canManage
  const view = state.view
  const secretView = view.type === 'secret' || view.type === 'rotation-secret'
  const currentSecretId = view.type === 'secret' || view.type === 'rotation-secret'
    ? view.key.id
    : null
  const navigationGuardId = pendingSecretOperation?.id ?? currentSecretId
  const navigationGuardRequired = Boolean(pendingSecretOperation || secretView)
  const viewKey = view.type === 'detail'
    ? `${view.type}-${view.serverId}-${view.section}`
    : view.type
  const viewFocusKey = view.type === 'create'
    ? `${view.type}-${view.step}`
    : viewKey
  const viewLabel = view.type === 'list'
    ? 'ModuleX MCP servers'
    : view.type === 'create'
      ? 'Create MCP server'
      : view.type === 'detail'
        ? `${view.section} MCP server settings`
        : 'One-time MCP key'

  const focusCurrentView = useCallback(() => {
    const root = contentRoot.current
    if (!root) return

    if (view.type === 'list' && returnFocusServerId.current) {
      const serverButton = Array.from(
        root.querySelectorAll<HTMLElement>('[data-mcp-server-id]')
      ).find(element => element.dataset.mcpServerId === returnFocusServerId.current)
      if (serverButton) {
        serverButton.focus()
        return
      }
    }

    if (view.type === 'list' && returnFocusCreate.current) {
      const createButton = root.querySelector<HTMLElement>('[data-mcp-create-trigger]')
      if (createButton) {
        createButton.focus()
        returnFocusCreate.current = false
        return
      }
    }

    const heading = root.querySelector<HTMLElement>(
      '[data-mcp-view] [data-mcp-focus-heading]'
    )
    if (heading) {
      heading.focus()
      return
    }

    const intentionalControl = root.querySelector<HTMLElement>(
      '[data-mcp-view] button:not([disabled]), [data-mcp-view] input:not([disabled]), [data-mcp-view] select:not([disabled]), [data-mcp-view] textarea:not([disabled]), [data-mcp-view] [tabindex="0"]'
    )
    if (intentionalControl) {
      intentionalControl.focus()
      return
    }

  }, [view.type])

  useLayoutEffect(() => {
    currentOrganizationId.current = organizationId
  }, [organizationId])

  useEffect(() => {
    const previousId = previousOrganizationId.current
    if (previousId && previousId !== organizationId) {
      queryClient.removeQueries({ queryKey: mcpPublishingKeys.all(previousId) })
    }
    previousOrganizationId.current = organizationId
    dispatch({ type: 'ORGANIZATION_CHANGED', organizationId })
  }, [organizationId, queryClient])

  useEffect(() => {
    if (!navigationGuardRequired) {
      setNavigationGuard(null)
      return
    }
    setNavigationGuard(intent => {
      if (navigationGuardId) setPendingNavigation({ intent, secretId: navigationGuardId })
    })
    return () => setNavigationGuard(null)
  }, [navigationGuardId, navigationGuardRequired, setNavigationGuard])

  useEffect(() => {
    if (!navigationGuardRequired) return
    const preventSecretLoss = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', preventSecretLoss)
    return () => window.removeEventListener('beforeunload', preventSecretLoss)
  }, [navigationGuardRequired])

  useEffect(() => {
    const frame = requestAnimationFrame(focusCurrentView)
    return () => cancelAnimationFrame(frame)
  }, [focusCurrentView, viewFocusKey])

  const startSecretOperation = (originatingOrganizationId: string) => {
    const id = `${originatingOrganizationId}:${++secretOperationSequence.current}`
    setPendingSecretOperation({ id, organizationId: originatingOrganizationId })
    return id
  }

  const endSecretOperation = (operationId: string) => {
    setPendingSecretOperation(current => current?.id === operationId ? null : current)
  }

  const discardSecretAndNavigate = () => {
    const intent = pendingNavigation?.intent
    setPendingNavigation(null)
    setPendingSecretOperation(null)
    dispatch({ type: 'RETURN_TO_LIST' })
    setNavigationGuard(null)
    if (intent?.type === 'close') closeSettings()
    if (intent?.type === 'tab') setActiveTab(intent.tab)
    if (intent?.type === 'organization') intent.proceed()
  }

  if (organizationLoading || roleLoading) {
    return <div className="flex min-h-0 flex-1 flex-col gap-3" role="status" aria-label="Loading ModuleX MCP settings"><Skeleton className="h-16 w-full" /><Skeleton className="h-24 w-full" /><Skeleton className="h-24 w-full" /></div>
  }

  if (state.organizationId !== organizationId) {
    return <div className="flex min-h-0 flex-1 flex-col gap-3" role="status" aria-label="Changing ModuleX MCP organization"><Skeleton className="h-16 w-full" /><Skeleton className="h-24 w-full" /><Skeleton className="h-24 w-full" /></div>
  }

  if (!organizationId) {
    return (
      <div className="flex min-h-0 flex-1 items-center justify-center rounded-lg border border-dashed border-fill-2 bg-card p-6 text-center">
        <div className="max-w-sm"><Building2 size={24} strokeWidth={1.5} className="mx-auto text-(--text-tier-3)" aria-hidden /><h3 className="mt-3 text-sm font-medium">Select an organization</h3><p className="mt-1 text-xs text-(--text-secondary)">Choose an organization before managing ModuleX MCP servers.</p></div>
      </div>
    )
  }

  if (!canManage) {
    return (
      <div className="flex min-h-0 flex-1 items-center justify-center rounded-lg border border-dashed border-fill-2 bg-card p-6 text-center">
        <div className="max-w-sm"><ShieldAlert size={24} strokeWidth={1.5} className="mx-auto text-(--text-tier-3)" aria-hidden /><h3 className="mt-3 text-sm font-medium">Admin access required</h3><p className="mt-1 text-xs text-(--text-secondary)">Only organization admins and owners can view or manage ModuleX MCP servers.</p></div>
      </div>
    )
  }

  return (
    <div ref={contentRoot} className="relative flex min-h-0 min-w-0 flex-1 flex-col">
      {state.secretDiscardedByOrganizationChange ? (
        <div role="status" className="mb-3 flex shrink-0 items-start gap-2 rounded-lg border border-(--status-warning-br) bg-(--status-warning-0) p-3">
          <AlertCircle size={14} strokeWidth={1.5} className="mt-0.5 shrink-0 text-(--status-warning-1)" aria-hidden />
          <div className="min-w-0 flex-1"><p className="text-xs font-medium">One-time key cleared</p><p className="mt-0.5 text-[11px] text-(--text-secondary)">The organization changed, so the plaintext key was immediately removed from this screen.</p></div>
          <Button variant="ghost" size="sm" onClick={() => dispatch({ type: 'CLEAR_ORGANIZATION_CHANGE_NOTICE' })}>Dismiss</Button>
        </div>
      ) : null}
      {deletedServer?.organizationId === organizationId ? (
        <div role="status" className="mb-3 flex shrink-0 items-start gap-2 rounded-lg border border-(--status-success-br) bg-(--status-success-0) p-3">
          <div className="min-w-0 flex-1"><p className="text-xs font-medium">MCP server deleted</p><p className="mt-0.5 text-[11px] text-(--text-secondary)">{deletedServer.name} was permanently removed and its credentials no longer work.</p></div>
          <Button variant="ghost" size="sm" onClick={() => setDeletedServer(null)}>Dismiss</Button>
        </div>
      ) : null}

      <AnimatePresence initial={false} mode="wait">
        <motion.div
          key={viewKey}
          initial={reduceMotion ? false : { opacity: 0, x: view.type === 'list' ? -8 : 8 }}
          animate={{ opacity: 1, x: 0 }}
          exit={secretView ? { opacity: 0, transition: { duration: 0 } } : reduceMotion ? { opacity: 1 } : { opacity: 0, x: -6 }}
          transition={{ duration: reduceMotion ? 0 : 0.16, ease: 'easeOut' }}
          onAnimationComplete={focusCurrentView}
          className="flex min-h-0 flex-1 flex-col"
          data-mcp-view
          aria-label={viewLabel}
        >
          {view.type === 'list' ? (
            <McpServerList
              organizationId={organizationId}
              enabled={queriesEnabled}
              canManage={canManage}
              onCreate={() => {
                returnFocusServerId.current = null
                returnFocusCreate.current = true
                dispatch({ type: 'START_CREATE' })
              }}
              onOpen={serverId => {
                returnFocusCreate.current = false
                returnFocusServerId.current = serverId
                dispatch({ type: 'OPEN_DETAIL', serverId })
              }}
            />
          ) : null}

          {view.type === 'create' ? (
            <McpServerCreate
              organizationId={organizationId}
              step={view.step}
              onStepChange={step => dispatch({ type: 'SET_CREATE_STEP', step })}
              onCancel={() => dispatch({ type: 'RETURN_TO_LIST' })}
              onCreated={(server, key) => {
                if (!canRevealMcpSecret(organizationId, currentOrganizationId.current)) return
                void invalidateServerCollections(
                  queryClient,
                  organizationId,
                  server.id
                )
                returnFocusServerId.current = server.id
                returnFocusCreate.current = false
                dispatch({ type: 'SHOW_CREATED_SECRET', server, key })
              }}
              onOpenServer={serverId => {
                void invalidateServerCollections(
                  queryClient,
                  organizationId,
                  serverId
                )
                returnFocusServerId.current = serverId
                dispatch({ type: 'OPEN_DETAIL', serverId })
              }}
              onSecretOperationStart={startSecretOperation}
              onSecretOperationEnd={endSecretOperation}
            />
          ) : null}

          {view.type === 'detail' ? (
            <McpServerDetail
              organizationId={organizationId}
              serverId={view.serverId}
              section={view.section}
              enabled={queriesEnabled}
              canManage={canManage}
              onSectionChange={section => dispatch({ type: 'OPEN_DETAIL', serverId: view.serverId, section })}
              onBack={() => dispatch({ type: 'RETURN_TO_LIST' })}
              onDeleted={name => {
                setDeletedServer({ name, organizationId })
                dispatch({ type: 'RETURN_TO_LIST' })
              }}
              onOneTimeKey={(server, key) => {
                if (!canRevealMcpSecret(organizationId, currentOrganizationId.current)) return
                dispatch({ type: 'SHOW_ROTATED_SECRET', server, key })
              }}
              onSecretOperationStart={startSecretOperation}
              onSecretOperationEnd={endSecretOperation}
            />
          ) : null}

          {view.type === 'secret' ? (
            <McpOneTimeKey
              serverName={view.server.name}
              serveUrl={view.server.serve_url}
              keyValue={view.key}
              result="server-created"
              onDone={() => dispatch({ type: 'OPEN_DETAIL', serverId: view.server.id, section: 'overview' })}
            />
          ) : null}

          {view.type === 'rotation-secret' ? (
            <McpOneTimeKey
              serverName={view.server.name}
              serveUrl={view.server.serve_url}
              keyValue={view.key}
              result="key-rotated"
              onDone={() => dispatch({ type: 'OPEN_DETAIL', serverId: view.server.id, section: 'keys' })}
            />
          ) : null}
        </motion.div>
      </AnimatePresence>

      {pendingNavigation?.secretId === navigationGuardId ? (
        <div className="absolute inset-0 z-20 flex items-center justify-center bg-(--bg-surface)/95 p-4 backdrop-blur-sm">
          {pendingSecretOperation ? (
            <McpInlineConfirmation
              title="MCP key creation is still in progress"
              description="Leaving now may create a key that ModuleX cannot show again. You may need to revoke it and create a replacement."
              confirmLabel="Leave and discard result"
              cancelLabel="Keep Settings open"
              destructive
              onCancel={() => setPendingNavigation(null)}
              onConfirm={discardSecretAndNavigate}
            />
          ) : (
            <McpInlineConfirmation
              title="Leave without saving this key? You cannot retrieve it later."
              description="Copy the key to a secure location before leaving, or discard it permanently."
              confirmLabel="Discard key"
              cancelLabel="Keep key open"
              destructive
              onCancel={() => setPendingNavigation(null)}
              onConfirm={discardSecretAndNavigate}
            />
          )}
        </div>
      ) : null}
    </div>
  )
}
