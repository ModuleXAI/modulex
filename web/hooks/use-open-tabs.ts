'use client'

import * as React from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { useAppOrganization } from '@/hooks/use-app-organization'
import type { FileRecord } from '@/types/files'

/**
 * A tab carries its own metadata snapshot: there is no GET /files/{id}, so a
 * tab restored from persistence (or a ?file= deep link) cannot look its file
 * up — the snapshot renders the label immediately and the content fetch's
 * X-File-Name corrects any drift.
 */
export interface OpenTab {
  fileId: string
  name: string
  contentType: string | null
  size: number
  /** Home folder, so a folder archive can close its files' tabs. Unknown on deep-link tabs. */
  folderId?: string | null
}

interface PersistedTabs {
  tabs: OpenTab[]
  active: string | null
}

// Org-scoped key (lib/utils/storage.ts idiom) — cross-tenant leakage through a
// shared key is a known past bug class here.
const storageKey = (orgId: string) => `modulex_files_tabs_${orgId}`

function loadPersistedTabs(orgId: string): PersistedTabs {
  if (typeof window === 'undefined') return { tabs: [], active: null }
  try {
    const raw = localStorage.getItem(storageKey(orgId))
    if (!raw) return { tabs: [], active: null }
    const parsed = JSON.parse(raw) as PersistedTabs
    const tabs = Array.isArray(parsed.tabs)
      ? parsed.tabs.filter(
          (tab): tab is OpenTab => !!tab && typeof tab.fileId === 'string' && typeof tab.name === 'string'
        )
      : []
    const active =
      typeof parsed.active === 'string' && tabs.some(tab => tab.fileId === parsed.active)
        ? parsed.active
        : (tabs[0]?.fileId ?? null)
    return { tabs, active }
  } catch {
    localStorage.removeItem(storageKey(orgId))
    return { tabs: [], active: null }
  }
}

function persistTabs(orgId: string, tabs: OpenTab[], active: string | null): void {
  if (typeof window === 'undefined') return
  try {
    // Placeholder tabs (deep links whose content never resolved — 404, foreign
    // org) are deliberately not persisted: a dead tab must not reopen forever.
    const durable = tabs.filter(tab => tab.name !== '')
    localStorage.setItem(
      storageKey(orgId),
      JSON.stringify({ tabs: durable, active: durable.some(t => t.fileId === active) ? active : null })
    )
  } catch {
    // Quota/private-mode failures degrade to session-only tabs.
  }
}

const placeholderTab = (fileId: string): OpenTab => ({
  fileId,
  name: '',
  contentType: null,
  size: 0,
})

/**
 * The open-tab set for the Files workspace. Mount ONCE per page. Tabs persist
 * per org; the ACTIVE file also rides the URL (?file=id) so refresh and deep
 * links restore it. Dirty-close confirmation is the caller's job — closeTab
 * here just removes and re-targets.
 *
 * URL sync is echo-guarded: `lastUrlFileRef` records the ?file= value this
 * hook last wrote or consumed, so the URL→state effect can tell a genuine
 * external change (back/forward, pasted link) from the async echo of its own
 * router.replace. Without that distinction the two effects each "correct" the
 * other's stale read and oscillate forever.
 */
export function useOpenTabs() {
  const router = useRouter()
  const pathname = usePathname() ?? ''
  const searchParams = useSearchParams()
  const { organizationId } = useAppOrganization()

  const [tabs, setTabs] = React.useState<OpenTab[]>([])
  const [activeId, setActiveId] = React.useState<string | null>(null)
  // Which org the CURRENT tabs/activeId belong to. State (not a ref) so the
  // persist effect can never fire with the previous org's tabs under the new
  // org's key — it flips in the same commit as setTabs.
  const [tabsOrgId, setTabsOrgId] = React.useState<string | null>(null)
  const hydratedOrgRef = React.useRef<string | null>(null)
  const lastUrlFileRef = React.useRef<string | null>(null)

  // Rehydrate per org. A ?file= deep link is honored only on the FIRST
  // hydration — after an org switch the param still names the PREVIOUS org's
  // file, which must never be adopted into the new tenant's tab set.
  React.useEffect(() => {
    if (!organizationId || hydratedOrgRef.current === organizationId) return
    const isOrgSwitch = hydratedOrgRef.current !== null
    hydratedOrgRef.current = organizationId

    const persisted = loadPersistedTabs(organizationId)
    const urlFileId = searchParams.get('file')

    if (isOrgSwitch) {
      lastUrlFileRef.current = persisted.active
      setTabs(persisted.tabs)
      setActiveId(persisted.active)
    } else {
      if (urlFileId && !persisted.tabs.some(tab => tab.fileId === urlFileId)) {
        persisted.tabs = [...persisted.tabs, placeholderTab(urlFileId)]
      }
      lastUrlFileRef.current = urlFileId ?? persisted.active
      setTabs(persisted.tabs)
      setActiveId(urlFileId ?? persisted.active)
    }
    setTabsOrgId(organizationId)
    // searchParams deliberately excluded: hydration is a per-org one-shot.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [organizationId])

  React.useEffect(() => {
    if (!organizationId || tabsOrgId !== organizationId) return
    persistTabs(organizationId, tabs, activeId)
  }, [organizationId, tabsOrgId, tabs, activeId])

  // activeId → URL. Writing marks the ref first so the echo is recognized.
  React.useEffect(() => {
    if (!organizationId || tabsOrgId !== organizationId) return
    if (lastUrlFileRef.current === activeId) return
    lastUrlFileRef.current = activeId
    const params = new URLSearchParams(searchParams.toString())
    if (activeId) params.set('file', activeId)
    else params.delete('file')
    const queryString = params.toString()
    router.replace(queryString ? `${pathname}?${queryString}` : pathname, { scroll: false })
  }, [activeId, organizationId, tabsOrgId, pathname, router, searchParams])

  // URL → activeId, for GENUINE external changes only (back/forward, links).
  React.useEffect(() => {
    if (!organizationId || tabsOrgId !== organizationId) return
    const urlFileId = searchParams.get('file')
    if (urlFileId === lastUrlFileRef.current) return
    lastUrlFileRef.current = urlFileId
    if (!urlFileId) return
    setTabs(prev =>
      prev.some(tab => tab.fileId === urlFileId) ? prev : [...prev, placeholderTab(urlFileId)]
    )
    setActiveId(urlFileId)
  }, [searchParams, organizationId, tabsOrgId])

  const openTab = React.useCallback((file: FileRecord) => {
    setTabs(prev => {
      const existing = prev.find(tab => tab.fileId === file.id)
      if (existing) {
        return prev.map(tab =>
          tab.fileId === file.id
            ? {
                ...tab,
                name: file.original_name,
                contentType: file.content_type,
                size: file.size,
                folderId: file.folder_id,
              }
            : tab
        )
      }
      return [
        ...prev,
        {
          fileId: file.id,
          name: file.original_name,
          contentType: file.content_type,
          size: file.size,
          folderId: file.folder_id,
        },
      ]
    })
    setActiveId(file.id)
  }, [])

  const activateTab = React.useCallback((fileId: string) => {
    setActiveId(fileId)
  }, [])

  const closeTab = React.useCallback(
    (fileId: string) => {
      const index = tabs.findIndex(tab => tab.fileId === fileId)
      if (index === -1) return
      const next = tabs.filter(tab => tab.fileId !== fileId)
      setTabs(next)
      if (activeId === fileId) {
        setActiveId(next[index]?.fileId ?? next[index - 1]?.fileId ?? null)
      }
    },
    [tabs, activeId]
  )

  const closeTabs = React.useCallback((fileIds: string[]) => {
    if (fileIds.length === 0) return
    const doomed = new Set(fileIds)
    setTabs(prev => {
      const next = prev.filter(tab => !doomed.has(tab.fileId))
      setActiveId(current => (current && doomed.has(current) ? (next[0]?.fileId ?? null) : current))
      return next
    })
  }, [])

  const updateTabMeta = React.useCallback((record: FileRecord) => {
    setTabs(prev =>
      prev.map(tab =>
        tab.fileId === record.id
          ? {
              ...tab,
              name: record.original_name,
              contentType: record.content_type,
              size: record.size,
              folderId: record.folder_id,
            }
          : tab
      )
    )
  }, [])

  /** Patch just the display name (content fetch header correction). */
  const updateTabName = React.useCallback((fileId: string, name: string) => {
    setTabs(prev =>
      prev.map(tab => (tab.fileId === fileId && tab.name !== name ? { ...tab, name } : tab))
    )
  }, [])

  const activeTab = tabs.find(tab => tab.fileId === activeId) ?? null

  return {
    tabs,
    activeId,
    activeTab,
    openTab,
    activateTab,
    closeTab,
    closeTabs,
    updateTabMeta,
    updateTabName,
  }
}
