'use client'

import { memo } from 'react'
import { FileSearch, FileText } from 'lucide-react'
import { cn } from '@/lib/utils'
import {
  sourceDisplayName,
  type SearchView,
} from '@/lib/assistant/tool-presentation'

/**
 * Tier-2 knowledge search — "Searching your knowledge base…" while running,
 * then a Sources row of document chips (Perplexity-style) the assistant's
 * answer can cite. Only `output.matches[].source` is contract-guaranteed, so
 * chips show the basename with the full source on hover.
 */
export const AssistantKnowledgeSearch = memo(function AssistantKnowledgeSearch({
  view,
}: {
  view: SearchView
}) {
  const running = view.status === 'running'
  const failed = view.status === 'failed'

  return (
    <div
      className="flex flex-col gap-1 rounded-md border border-(--border-subtle) bg-(--bg-surface) px-2.5 py-1.5 min-w-0 max-w-full"
      data-assistant-search=""
      data-search-status={view.status}
    >
      <div className="flex items-center gap-1.5 text-xs text-muted-foreground min-w-0">
        <FileSearch
          size={12}
          strokeWidth={1.5}
          className={cn('flex-shrink-0', running && 'text-primary', failed && 'text-destructive')}
          aria-hidden="true"
        />
        <span className="truncate">{view.label}</span>
        {running && (
          <span
            className="inline-block h-1.5 w-1.5 flex-shrink-0 rounded-full bg-primary motion-safe:animate-pulse"
            aria-hidden="true"
          />
        )}
        {!running && view.matchCount > 0 && (
          <span className="flex-shrink-0 text-xs text-muted-foreground/60">
            · {view.matchCount} {view.matchCount === 1 ? 'match' : 'matches'}
          </span>
        )}
      </div>
      {view.sources.length > 0 && (
        <div className="flex flex-wrap items-center gap-1 pl-[18px] min-w-0">
          <span className="select-none text-2xs font-mono uppercase tracking-wider text-muted-foreground">
            Sources
          </span>
          {view.sources.map((source) => (
            <span
              key={source}
              title={source}
              className="inline-flex max-w-full items-center gap-1 rounded-sm border border-(--border-subtle) bg-(--bg-elevated) px-1.5 py-0 text-xs font-mono text-muted-foreground"
            >
              <FileText size={12} strokeWidth={1.5} className="flex-shrink-0" aria-hidden="true" />
              <span className="truncate">{sourceDisplayName(source)}</span>
            </span>
          ))}
        </div>
      )}
    </div>
  )
})

export default AssistantKnowledgeSearch
