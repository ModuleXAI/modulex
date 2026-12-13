'use client'

import * as React from 'react'
import { useMutation } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'motion/react'
import { Loader2, Search } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { QueryErrorState } from '@/components/ui/query-error-state'
import { Skeleton } from '@/components/ui/skeleton'
import { Slider } from '@/components/ui/slider'
import { knowledgeBasesAPI } from '@/lib/api/knowledge-bases'
import { getErrorMessage } from '@/lib/utils/get-error-message'
import { statusBadgeClass, statusDotClass } from '@/lib/status-styles'
import { searchScoreKind } from '@/components/knowledge/status'
import { fileTypeIcon } from '@/components/knowledge/document-meta'
import { cn } from '@/lib/utils'
import type { SearchMatch, SearchResult } from '@/types/knowledge-bases'

function ScoreIndicator({ score }: { score: number }) {
  const kind = searchScoreKind(score)
  return (
    <div className="flex shrink-0 items-center gap-2">
      <div className="h-1 w-16 overflow-hidden rounded-full bg-fill-2" aria-hidden="true">
        <div
          className={cn('h-full rounded-full', statusDotClass[kind])}
          style={{ width: `${Math.round(score * 100)}%` }}
        />
      </div>
      <Badge className={cn('tabular-nums', statusBadgeClass[kind])}>
        {(score * 100).toFixed(1)}%
      </Badge>
    </div>
  )
}

function ResultCard({
  match,
  rank,
  onOpenDocument,
}: {
  match: SearchMatch
  rank: number
  onOpenDocument?: (docId: string) => void
}) {
  const [expanded, setExpanded] = React.useState(false)
  const Icon = fileTypeIcon(match.document_filename.split('.').pop() ?? '')
  const isLong = (match.content?.length ?? 0) > 360

  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.15, ease: [0.6, 0.6, 0, 1] }}
      className="space-y-2 rounded-lg border border-fill-2 bg-card p-3"
    >
      <div className="flex items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2">
          <span className="shrink-0 font-mono text-2xs tabular-nums text-(--text-tier-3)">
            #{rank}
          </span>
          {onOpenDocument ? (
            <button
              type="button"
              onClick={() => onOpenDocument(match.document_id)}
              title={`Open ${match.document_filename}`}
              className="flex min-w-0 items-center gap-1.5 rounded-sm text-muted-foreground transition-colors hover:text-foreground focus:outline-none focus-visible:shadow-focus"
            >
              <Icon size={14} strokeWidth={1.5} className="shrink-0" aria-hidden="true" />
              <span className="truncate font-mono text-xs">{match.document_filename}</span>
            </button>
          ) : (
            <span className="flex min-w-0 items-center gap-1.5 text-muted-foreground">
              <Icon size={14} strokeWidth={1.5} className="shrink-0" aria-hidden="true" />
              <span className="truncate font-mono text-xs">{match.document_filename}</span>
            </span>
          )}
        </div>
        <ScoreIndicator score={match.score} />
      </div>

      {match.content && (
        <div>
          <p
            className={cn(
              'whitespace-pre-wrap rounded-md bg-fill-3 p-2 font-mono text-xs leading-relaxed text-(--text-secondary)',
              !expanded && 'line-clamp-4'
            )}
          >
            {match.content}
          </p>
          {isLong && (
            <button
              type="button"
              className="mt-1 rounded-sm text-2xs font-medium text-muted-foreground transition-colors hover:text-foreground focus:outline-none focus-visible:shadow-focus"
              onClick={() => setExpanded(v => !v)}
            >
              {expanded ? 'Show less' : 'Show more'}
            </button>
          )}
        </div>
      )}

      <p className="font-mono text-2xs text-(--text-tier-3)">
        Chunk {match.chunk_index}
        {match.metadata && Object.keys(match.metadata).length > 0
          ? ` · ${Object.keys(match.metadata).length} metadata fields`
          : ''}
      </p>
    </motion.div>
  )
}

function ResultsSkeleton() {
  return (
    <div className="space-y-3">
      {[...Array(3)].map((_, i) => (
        <div key={i} className="space-y-2 rounded-lg border border-fill-2 bg-card p-3">
          <div className="flex items-center justify-between">
            <Skeleton className="h-3.5 w-40" />
            <Skeleton className="h-5 w-24 rounded-full" />
          </div>
          <Skeleton className="h-16 w-full rounded-md" />
        </div>
      ))}
    </div>
  )
}

export function SearchTest({
  knowledgeBaseId,
  onOpenDocument,
}: {
  knowledgeBaseId: string
  onOpenDocument?: (docId: string) => void
}) {
  const [query, setQuery] = React.useState('')
  const [topK, setTopK] = React.useState(5)
  const [minScore, setMinScore] = React.useState(0.3)

  const search = useMutation<SearchResult, Error, string>({
    mutationFn: q =>
      knowledgeBasesAPI.search(knowledgeBaseId, {
        query: q,
        top_k: topK,
        min_score: minScore,
        include_content: true,
        include_metadata: true,
      }),
  })

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    const q = query.trim()
    if (q && !search.isPending) search.mutate(q)
  }

  const matches = search.data?.matches ?? []

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <form onSubmit={handleSubmit} className="flex shrink-0 flex-col gap-2 sm:flex-row">
        <Input
          type="search"
          name="kbSearchQuery"
          autoComplete="off"
          spellCheck={false}
          aria-label="Search query"
          value={query}
          onChange={e => setQuery(e.target.value)}
          placeholder="Ask something your documents should know…"
          className="h-9 flex-1 text-xs"
        />
        <Button
          type="submit"
          disabled={search.isPending || !query.trim()}
          className="h-9 px-4 text-xs"
        >
          {search.isPending ? (
            <Loader2
              size={14}
              strokeWidth={1.5}
              className="motion-safe:animate-spin"
              aria-hidden="true"
            />
          ) : (
            <Search size={14} strokeWidth={2} aria-hidden="true" />
          )}
          Search
        </Button>
      </form>

      <div className="grid shrink-0 grid-cols-1 gap-3 rounded-lg bg-fill-3 p-3 sm:grid-cols-2 sm:gap-4">
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <Label className="text-xs text-muted-foreground">Results (top K)</Label>
            <span className="text-xs font-medium tabular-nums">{topK}</span>
          </div>
          <Slider
            value={[topK]}
            onValueChange={([v]) => setTopK(v)}
            min={1}
            max={20}
            step={1}
            aria-label="Number of results"
            className="h-4"
          />
        </div>
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <Label className="text-xs text-muted-foreground">Minimum score</Label>
            <span className="text-xs font-medium tabular-nums">{minScore.toFixed(1)}</span>
          </div>
          <Slider
            value={[minScore]}
            onValueChange={([v]) => setMinScore(v)}
            min={0}
            max={1}
            step={0.1}
            aria-label="Minimum match score"
            className="h-4"
          />
        </div>
      </div>

      {/* Only the result list scrolls — the query bar and tuning row stay pinned. */}
      <div className="min-h-0 flex-1 overflow-y-auto pb-6 pr-1">
        {search.isPending ? (
          <ResultsSkeleton />
        ) : search.isError ? (
          <QueryErrorState
            title="Search failed"
            description={getErrorMessage(search.error, 'Please try again')}
            onRetry={() => search.variables && search.mutate(search.variables)}
          />
        ) : search.isSuccess ? (
          matches.length === 0 ? (
            <EmptyState
              icon={Search}
              title="No matches"
              description="Try a broader query or lower the minimum score"
            />
          ) : (
            <div className="space-y-3">
              <p className="text-xs text-muted-foreground">
                {search.data.total_matches} {search.data.total_matches === 1 ? 'match' : 'matches'} for{' '}
                <span className="font-medium text-foreground">“{search.data.query}”</span>
              </p>
              <AnimatePresence initial={false}>
                {matches.map((match, index) => (
                  <ResultCard
                    key={match.chunk_id}
                    match={match}
                    rank={index + 1}
                    onOpenDocument={onOpenDocument}
                  />
                ))}
              </AnimatePresence>
            </div>
          )
        ) : (
          <EmptyState
            icon={Search}
            title="Test retrieval"
            description="Run a query to see which chunks this knowledge base returns, with their similarity scores"
          />
        )}
      </div>
    </div>
  )
}
