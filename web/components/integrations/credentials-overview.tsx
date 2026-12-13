'use client'

import { SkeletonCard } from '@/components/animated/animated-skeleton'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { QueryErrorState } from '@/components/ui/query-error-state'
import { ToolCredentialCard } from '@/components/credentials/tool-credential-card'
import type { IntegrationGroup } from '@/types/credentials'
import { KeyRound, Plus, Search } from 'lucide-react'

interface CredentialsOverviewProps {
  /** Groups already filtered by the surface-level search query. */
  groups: IntegrationGroup[]
  /** Whether any groups exist before filtering (steers the two empty states). */
  hasAnyGroups: boolean
  loading: boolean
  error: string | null
  query: string
  onRetry: () => void
  onClearQuery: () => void
  onSelectIntegration: (group: IntegrationGroup) => void
  onAddCredential: () => void
}

/**
 * The credentials view of the integrations surface: one card per integration
 * that has credentials configured, drilling into the unified integration
 * detail. Presentational — data, filtering, and dialogs live on the parent.
 */
export function CredentialsOverview({
  groups,
  hasAnyGroups,
  loading,
  error,
  query,
  onRetry,
  onClearQuery,
  onSelectIntegration,
  onAddCredential,
}: CredentialsOverviewProps) {
  if (loading) {
    return (
      <div className="tool-card-grid-container">
        <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-4 xl:grid-cols-5 2xl:grid-cols-6 gap-2.5 md:gap-3 lg:gap-3 xl:gap-4">
          {Array.from({ length: 6 }).map((_, i) => (
            <div
              key={i}
              className="opacity-0 animate-fade-in"
              style={{ animationDelay: `${i * 30}ms`, animationFillMode: 'forwards' }}
            >
              <SkeletonCard />
            </div>
          ))}
        </div>
      </div>
    )
  }

  if (error) {
    return (
      <QueryErrorState
        title="Failed to load credentials"
        description={error}
        onRetry={onRetry}
      />
    )
  }

  if (groups.length === 0) {
    if (!hasAnyGroups) {
      return (
        <EmptyState
          icon={KeyRound}
          title="No credentials found"
          description="Add credentials to connect your tools."
          className="p-6 sm:p-8 md:p-12"
          action={
            <Button
              variant="outline"
              size="sm"
              onClick={onAddCredential}
              className="text-xs px-3 h-9 sm:h-8"
            >
              <Plus size={14} strokeWidth={1.5} className="mr-0.5 sm:mr-1" aria-hidden="true" />
              <span className="hidden sm:inline">Add your first credential</span>
              <span className="sm:hidden">Add credential</span>
            </Button>
          }
        />
      )
    }
    return (
      <EmptyState
        icon={Search}
        title={`No tools match "${query}"`}
        className="p-6 sm:p-8 md:p-12"
        action={
          <Button
            variant="ghost"
            size="sm"
            onClick={onClearQuery}
            className="text-xs px-3 h-9 sm:h-8"
          >
            Clear search
          </Button>
        }
      />
    )
  }

  return (
    <div className="tool-card-grid-container">
      <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-4 xl:grid-cols-5 2xl:grid-cols-6 gap-2.5 md:gap-3 lg:gap-3 xl:gap-4">
        {groups.map((toolGroup, index) => (
          <div
            key={toolGroup.integration_name}
            className="opacity-0 animate-fade-in"
            style={{ animationDelay: `${index * 30}ms`, animationFillMode: 'forwards' }}
          >
            <ToolCredentialCard
              toolGroup={toolGroup}
              onClick={() => onSelectIntegration(toolGroup)}
            />
          </div>
        ))}
      </div>
    </div>
  )
}
