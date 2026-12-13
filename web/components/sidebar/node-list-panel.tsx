'use client'

import React, { useCallback, useMemo, useRef, useState } from 'react'
import { Search } from 'lucide-react'
import { panelRowClassName } from '@/components/shell/section-shell'
import { ToolLogo } from '@/components/ui/tool-logo'
import { useBuilderDetails } from '@/hooks/use-builder-details'
import type { ToolDefinition } from '@/lib/drafts/types'
import { createDefaultNodeData, LOCAL_TEMPLATE_TYPES } from '@/lib/workflow/create-node-data'
import { addableNodeTypes, getNodeTypeMeta } from '@/lib/workflow/node-type-meta'
import { cn } from '@/lib/utils'

// Share of the sidebar column the node list takes. Default is the old 50/50
// split grown by 10%; the divider lets the user resize ±20% around it.
const DEFAULT_HEIGHT_PCT = 55
const MIN_HEIGHT_PCT = DEFAULT_HEIGHT_PCT * 0.8
const MAX_HEIGHT_PCT = DEFAULT_HEIGHT_PCT * 1.2
const KEYBOARD_RESIZE_STEP_PCT = 2

const clampHeightPct = (value: number) =>
  Math.min(MAX_HEIGHT_PCT, Math.max(MIN_HEIGHT_PCT, value))

const createToolNodeDataWithIntegration = (tool: ToolDefinition) => ({
  nodeType: 'tool',
  handles: { target: true, source: true },
  tool_config: {
    tool: {
      integration_name: tool.name,
      service_name: '',
    },
    input_mapping: {},
  },
})

interface NodeRow {
  key: string
  type: string
  label: string
  description: string
  icon: React.ReactNode
  ready: boolean
  data: Record<string, unknown> | null
  isTrigger: boolean
}

// Group heading in the node-panel dialog grammar (nodePanelGroupClass):
// 12px regular muted, flush with the list's 11px gutter. The count is a
// panel-only addition the dialogs don't carry.
function SectionHeader({ title, count }: { title: string; count: number }) {
  return (
    <div className="flex items-center gap-1.5 pb-1">
      <span className="text-[12px] font-normal text-(--peek-muted)">{title}</span>
      <span className="ml-auto text-xs text-(--text-tier-3) tabular-nums">{count}</span>
    </div>
  )
}

export function NodeListPanel() {
  const { builderDetails, loading: isLoading } = useBuilderDetails()
  const [query, setQuery] = useState('')
  const [draggedKey, setDraggedKey] = useState<string | null>(null)
  const [heightPct, setHeightPct] = useState(DEFAULT_HEIGHT_PCT)
  const rootRef = useRef<HTMLDivElement>(null)
  const resizeState = useRef<{ startY: number; startPct: number; columnHeight: number } | null>(null)

  const handleResizePointerDown = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    const column = rootRef.current?.parentElement
    if (!column) return
    event.preventDefault()
    event.currentTarget.setPointerCapture(event.pointerId)
    resizeState.current = {
      startY: event.clientY,
      startPct: heightPct,
      columnHeight: column.getBoundingClientRect().height,
    }
  }, [heightPct])

  const handleResizePointerMove = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    const state = resizeState.current
    if (!state || state.columnHeight <= 0) return
    const deltaPct = ((state.startY - event.clientY) / state.columnHeight) * 100
    setHeightPct(clampHeightPct(state.startPct + deltaPct))
  }, [])

  const handleResizePointerEnd = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    resizeState.current = null
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId)
    }
  }, [])

  const handleResizeKeyDown = useCallback((event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
    event.preventDefault()
    const direction = event.key === 'ArrowUp' ? 1 : -1
    setHeightPct(current => clampHeightPct(current + direction * KEYBOARD_RESIZE_STEP_PCT))
  }, [])

  const availableTools = useMemo(() => {
    return (
      builderDetails?.node_types?.tool?.available_tools ||
      builderDetails?.node_types?.agent?.available_tools ||
      []
    )
  }, [builderDetails])

  const nodeRows = useMemo<NodeRow[]>(() => {
    // Tool doesn't appear as a bare node type — its contents (integrations)
    // are listed instead.
    return addableNodeTypes(builderDetails).filter(type => type !== 'tool').map(type => {
      const meta = getNodeTypeMeta(type)
      const Icon = meta.icon
      const definition = (builderDetails?.node_types as unknown as Record<string, { category?: string; label?: string; description?: string }> | undefined)?.[type]
      const hasSchema = Boolean(
        (
          builderDetails?.node_types as
            | Record<string, { default_schema?: Record<string, unknown> }>
            | undefined
        )?.[type]?.default_schema
      )
      // Types with a local template need no backend schema to be creatable;
      // the rest stay drag-inert until builder details arrive.
      const ready = LOCAL_TEMPLATE_TYPES.has(type) || hasSchema
      return {
        key: `node:${type}`,
        type,
        label: definition?.label || meta.label,
        description: definition?.description || meta.description,
        icon: (
          // Panel list is family-color-free (owner ruling 2026-07-18): every
          // type icon wears the panel's neutral ink. Deliberately NOT a
          // family token — the logic family is chromatic now; canvas badges
          // and pickers keep the family treatment.
          <Icon
            size={14}
            strokeWidth={1.5}
            aria-hidden
            className="shrink-0 text-(--text-secondary)"
          />
        ),
        ready,
        data: ready ? createDefaultNodeData(type, builderDetails) : null,
        isTrigger: definition?.category === 'trigger' || type.endsWith('_trigger'),
      }
    })
  }, [builderDetails])

  const needle = query.trim().toLowerCase()

  const filteredNodes = useMemo(() => {
    if (!needle) return nodeRows
    return nodeRows.filter(row => row.label.toLowerCase().includes(needle))
  }, [nodeRows, needle])
  const regularNodes = filteredNodes.filter(row => !row.isTrigger)
  const triggerNodes = filteredNodes.filter(row => row.isTrigger)

  const filteredTools = useMemo(() => {
    if (!needle) return availableTools
    return availableTools.filter(
      tool =>
        tool.name.toLowerCase().includes(needle) ||
        tool.display_name.toLowerCase().includes(needle) ||
        tool.actions?.some(
          action =>
            action.name.toLowerCase().includes(needle) ||
            action.description?.toLowerCase().includes(needle)
        )
    )
  }, [availableTools, needle])

  const handleDragStart = useCallback(
    (
      event: React.DragEvent,
      key: string,
      type: string,
      label: string,
      description: string,
      data: Record<string, unknown>
    ) => {
      setDraggedKey(key)

      const preview = document.createElement('div')
      preview.textContent = label
      preview.style.cssText = `
        position: fixed;
        top: -1000px;
        left: -1000px;
        padding: 6px 12px;
        background: var(--bg-overlay);
        border: 1px solid var(--border);
        border-radius: 6px;
        font-family: var(--font-sans);
        font-size: 12px;
        font-weight: 500;
        color: var(--foreground);
        white-space: nowrap;
        box-shadow: var(--shadow-md);
        z-index: 9999;
      `
      document.body.appendChild(preview)
      event.dataTransfer.setDragImage(preview, preview.offsetWidth / 2, preview.offsetHeight / 2)
      requestAnimationFrame(() => {
        document.body.removeChild(preview)
      })

      event.dataTransfer.setData(
        'application/reactflow',
        JSON.stringify({ type, label, description, ...data })
      )
      event.dataTransfer.effectAllowed = 'move'
    },
    []
  )

  const handleDragEnd = useCallback(() => {
    setDraggedKey(null)
  }, [])

  const renderRow = (
    key: string,
    type: string,
    label: string,
    description: string,
    icon: React.ReactNode,
    data: Record<string, unknown> | null,
    ready = true
  ) => (
    <div
      key={key}
      role="button"
      tabIndex={ready ? 0 : -1}
      aria-label={`Drag to add ${label}`}
      draggable={ready}
      onDragStart={e => {
        if (!ready || !data) {
          e.preventDefault()
          return
        }
        handleDragStart(e, key, type, label, description, data)
      }}
      onDragEnd={handleDragEnd}
      title={label}
      style={{ opacity: draggedKey === key ? 0.4 : 1 }}
      className={cn(
        panelRowClassName(false, 'cursor-grab select-none active:cursor-grabbing'),
        !ready && 'pointer-events-none text-(--text-tier-3)'
      )}
    >
      {icon}
      <span className="min-w-0 flex-1 truncate">{label}</span>
    </div>
  )

  const isEmpty = filteredNodes.length === 0 && filteredTools.length === 0

  return (
    <div
      ref={rootRef}
      className="flex min-h-0 shrink-0 grow-0 flex-col"
      style={{ flexBasis: `${heightPct}%` }}
    >
      <div
        role="separator"
        aria-orientation="horizontal"
        aria-label="Resize node list"
        aria-valuenow={Math.round(heightPct)}
        aria-valuemin={Math.round(MIN_HEIGHT_PCT)}
        aria-valuemax={Math.round(MAX_HEIGHT_PCT)}
        tabIndex={0}
        onPointerDown={handleResizePointerDown}
        onPointerMove={handleResizePointerMove}
        onPointerUp={handleResizePointerEnd}
        onPointerCancel={handleResizePointerEnd}
        onKeyDown={handleResizeKeyDown}
        className="group flex h-2 shrink-0 cursor-row-resize touch-none items-center justify-center focus:outline-none focus-visible:shadow-focus"
      >
        <div className="h-0.5 w-8 rounded-full bg-fill-2 transition-colors group-hover:bg-fill-1 group-focus-visible:bg-fill-1" />
      </div>
      {/* Header in the node-panel dialog grammar (NodePanelShell / Replace):
          the COMPLETE capsule shell — uniform 17px radius, closing at the
          bottom exactly like the dialog (the card's bottom corners are
          clipped by the shell's own radius) — holds the 37px title row and
          the flush content card (top border + top radius only) with the
          search as a soft rounded fill inside the card. Its 17px bottom arc
          clears the tier-2 wrapper's 8px arc through the column's 4px
          inset. Unlike the floating dialogs the panel sits IN-FLOW on the
          wrapper, where the dialogs' --panel-shell veil is tone-on-tone
          invisible (no blur/shadow body), so as a persistent surface it
          paints the opaque --peek-base floor with shell-tier shadow-xs —
          the side-peek's chrome grammar. */}



        <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-t-[13px] rounded-b-[8px] border border-(--panel-border) bg-(--bg-surface)">
        <div className="m-2 flex shrink-0 items-center gap-2 rounded-[11px] bg-(--panel-field) px-[11px]">
          {/* 16px / stroke-2 search glyph — the dialogs' approved exception
              to the icon-system 16+2 prohibition (nodePanelCommandClass) */}
          <Search size={16} strokeWidth={2} aria-hidden className="shrink-0 text-(--peek-muted)" />
          <input
            type="search"
            value={query}
            placeholder="Search nodes"
            aria-label="Search nodes"
            autoComplete="off"
            spellCheck={false}
            onChange={e => setQuery(e.target.value)}
            className="h-9 w-full min-w-0 bg-transparent text-[13px] text-foreground outline-none placeholder:text-(--panel-placeholder)"
          />
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto no-scrollbar px-[11px] pb-5">
        {isEmpty ? (
          <div className="px-2 py-8 text-center text-xs text-(--text-tier-3)">
            No matching nodes
          </div>
        ) : (
          <div className="space-y-[13px]">
            {regularNodes.length > 0 && (
              <div>
                <SectionHeader title="Nodes" count={regularNodes.length} />
                {regularNodes.map(row =>
                  renderRow(row.key, row.type, row.label, row.description, row.icon, row.data, row.ready)
                )}
              </div>
            )}

            {triggerNodes.length > 0 && (
              <div>
                <SectionHeader title="Triggers" count={triggerNodes.length} />
                {triggerNodes.map(row =>
                  renderRow(row.key, row.type, row.label, row.description, row.icon, row.data, row.ready)
                )}
              </div>
            )}

            {(filteredTools.length > 0 || (isLoading && !needle)) && (
              <div>
                <SectionHeader title="Tools" count={filteredTools.length} />
                {isLoading && filteredTools.length === 0 ? (
                  <div className="px-2 py-3 text-center text-xs text-(--text-tier-3)">
                    Loading tools…
                  </div>
                ) : (
                  filteredTools.map(tool =>
                    renderRow(
                      `tool:${tool.name}`,
                      'tool',
                      tool.display_name,
                      `${tool.display_name} integration - select action in inspector`,
                      <ToolLogo toolName={tool.name} logo={tool.logo} alt={tool.display_name} size="md" />,
                      createToolNodeDataWithIntegration(tool)
                    )
                  )
                )}
              </div>
            )}
          </div>
        )}
        </div>
        </div>
      </div>

  )
}
