'use client'

import * as React from 'react'
import { X } from 'lucide-react'
import { fileTypeIcon } from '@/components/knowledge/document-meta'
import { fileExtension } from '@/lib/files/file-kinds'
import type { OpenTab } from '@/hooks/use-open-tabs'
import { cn } from '@/lib/utils'

interface EditorTabsProps {
  tabs: OpenTab[]
  activeId: string | null
  dirtyIds: ReadonlySet<string>
  onActivate: (fileId: string) => void
  onClose: (fileId: string) => void
}

/**
 * IDE-style tab strip: click activates, × (or middle-click) closes, dirty tabs
 * show a dot that morphs into × on hover. Overflow scrolls horizontally.
 */
export function EditorTabs({ tabs, activeId, dirtyIds, onActivate, onClose }: EditorTabsProps) {
  if (tabs.length === 0) return null

  return (
    <div
      role="tablist"
      aria-label="Open files"
      className="flex shrink-0 items-stretch gap-0.5 overflow-x-auto border-b border-fill-3 px-1 pt-1 no-scrollbar"
    >
      {tabs.map(tab => {
        const active = tab.fileId === activeId
        const dirty = dirtyIds.has(tab.fileId)
        const Icon = fileTypeIcon(fileExtension(tab.name) ?? '')
        return (
          <div
            key={tab.fileId}
            role="tab"
            aria-selected={active}
            tabIndex={0}
            title={tab.name || tab.fileId}
            onClick={() => onActivate(tab.fileId)}
            onKeyDown={e => {
              if (e.target !== e.currentTarget) return
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault()
                onActivate(tab.fileId)
              }
            }}
            onAuxClick={e => {
              if (e.button === 1) {
                e.preventDefault()
                onClose(tab.fileId)
              }
            }}
            className={cn(
              // Same fill ladder as the tree rows (hover fill-2 → active
              // fill-1), so the two halves of the workspace read as one.
              'group flex max-w-48 cursor-pointer select-none items-center gap-1.5 rounded-t-sm px-2.5 py-1.5 text-xs transition-colors focus:outline-none focus-visible:shadow-focus',
              active
                ? 'bg-fill-1 font-medium text-(--text-primary)'
                : 'text-(--text-secondary) hover:bg-fill-2 hover:text-(--text-primary)'
            )}
          >
            <Icon size={13} strokeWidth={1.5} className="shrink-0 text-muted-foreground" aria-hidden="true" />
            <span className="min-w-0 truncate font-mono">{tab.name || '…'}</span>
            <button
              type="button"
              aria-label={`Close ${tab.name || 'tab'}`}
              onClick={e => {
                e.stopPropagation()
                onClose(tab.fileId)
              }}
              className={cn(
                'relative flex h-4 w-4 shrink-0 items-center justify-center rounded-sm transition-opacity hover:bg-fill-1',
                dirty || active ? 'opacity-100' : 'opacity-0 group-hover:opacity-100 focus-visible:opacity-100'
              )}
            >
              {dirty ? (
                <>
                  <span className="h-1.5 w-1.5 rounded-full bg-foreground group-hover:hidden" aria-hidden="true" />
                  <X size={12} strokeWidth={1.5} className="hidden group-hover:block" aria-hidden="true" />
                </>
              ) : (
                <X size={12} strokeWidth={1.5} aria-hidden="true" />
              )}
            </button>
          </div>
        )
      })}
    </div>
  )
}
