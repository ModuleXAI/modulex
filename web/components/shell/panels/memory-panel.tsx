// Modified for the self-hosted version of ModuleX.
'use client'

import { CreateKBDialog } from '@/components/knowledge/create-kb-dialog'
import { Panel, PanelRow, PanelSearch } from '@/components/shell/section-shell'
import { useKnowledgeBases } from '@/hooks/use-knowledge-bases'
import { track } from '@/lib/analytics'
import { Plus } from 'lucide-react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import React from 'react'

/**
 * Memory section panel: the knowledge-base list as persistent navigation
 * (shared useKnowledgeBases cache, selection = the page's ?kb= param).
 * QA round: no Overview row — the page auto-selects the first KB; panel
 * search filters the list (as in the chats panel); shared
 * empty message when nothing exists.
 */
export function MemoryPanel() {
  const router = useRouter()
  const pathname = usePathname() ?? ''
  const searchParams = useSearchParams()
  const selectedParam = searchParams.get('kb')

  const { knowledgeBases, loading, refetch } = useKnowledgeBases()
  // Mirror the page's no-bounce fallback: first KB by list order.
  const selectedId = selectedParam ?? knowledgeBases[0]?.id ?? null
  const [createOpen, setCreateOpen] = React.useState(false)
  const [query, setQuery] = React.useState('')

  const filtered = React.useMemo(() => {
    if (!query.trim()) return knowledgeBases
    const q = query.trim().toLowerCase()
    return knowledgeBases.filter(kb => kb.name.toLowerCase().includes(q))
  }, [knowledgeBases, query])

  const select = (id: string) => {
    const params = new URLSearchParams(searchParams.toString())
    params.set('kb', id)
    router.replace(`${pathname}?${params.toString()}`, { scroll: false })
  }

  const isEmpty = !loading && knowledgeBases.length === 0

  return (
    <Panel
      title="Knowledge"
      action={
        <button
          type="button"
          onClick={() => {
            track('knowledge_base_create_clicked')
            setCreateOpen(true)
          }}
          aria-label="New knowledge base"
          className="surface-trigger flex h-7 w-7 items-center justify-center rounded-md text-foreground"
          title="New knowledge base"
        >
          <Plus size={14} strokeWidth={2} />
        </button>
      }
    >
      <CreateKBDialog open={createOpen} onOpenChange={setCreateOpen} onSuccess={refetch} />

      {knowledgeBases.length > 0 && (
        <PanelSearch value={query} onChange={setQuery} placeholder="Search" />
      )}

      {isEmpty ? (
        // Reference empty pattern (SidebarChats "No chats here")
        <div className="flex h-full items-center p-2">
          <div className="flex w-full flex-col items-center gap-y-3 p-3 text-center">
            <span className="text-base font-semibold text-(--text-tier-3)">No knowledge bases yet</span>
            <span className="text-sm text-(--text-tier-3)">
              Your knowledge bases will be listed here when created.
            </span>
          </div>
        </div>
      ) : (
        <nav
          aria-label="Knowledge bases"
          className="min-h-0 grow overflow-y-auto no-scrollbar p-2 pt-0"
        >
          <div className="flex flex-col gap-y-0.5">
            {loading && knowledgeBases.length === 0 ? (
              <div className="px-2 py-1.5 text-xs text-(--text-tier-3)">Loading…</div>
            ) : (
              filtered.map(kb => (
                <PanelRow
                  key={kb.id}
                  selected={selectedId === kb.id}
                  onClick={() => select(kb.id)}
                  title={kb.name}
                >
                  <span className="min-w-0 flex-1 truncate">{kb.name}</span>
                  <span className="shrink-0 text-xs tabular-nums text-(--text-tier-3)">
                    {kb.document_count}
                  </span>
                </PanelRow>
              ))
            )}
          </div>
        </nav>
      )}
    </Panel>
  )
}
