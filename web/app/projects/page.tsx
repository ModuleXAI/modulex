'use client'

import * as React from 'react'
import { Boxes, Plus } from 'lucide-react'

import { HeadBar } from '@/components/shell/head-bar'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { QueryErrorState } from '@/components/ui/query-error-state'
import { Skeleton } from '@/components/ui/skeleton'
import { CreateProjectDialog } from '@/components/projects/create-project-dialog'
import { ProjectCard } from '@/components/projects/project-card'
import { useProjects } from '@/hooks/use-projects'

export default function ProjectsPage() {
  const { projects, loading, error, refetch } = useProjects()
  const [createOpen, setCreateOpen] = React.useState(false)

  return (
    <>
      <HeadBar
        label="Projects"
        showPanelButton
        right={
          <Button size="sm" onClick={() => setCreateOpen(true)}>
            <Plus size={14} strokeWidth={2} aria-hidden="true" />
            New project
          </Button>
        }
      />

      <CreateProjectDialog open={createOpen} onOpenChange={setCreateOpen} />

      <div className="min-h-0 flex-1 overflow-y-auto p-4">
        {error ? (
          <QueryErrorState
            description={error.message}
            onRetry={() => {
              void refetch()
            }}
          />
        ) : loading ? (
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {[...Array(3)].map((_, index) => (
              <Skeleton key={index} className="h-[104px] rounded-xl" />
            ))}
          </div>
        ) : projects.length === 0 ? (
          <EmptyState
            icon={Boxes}
            title="No projects yet"
            description="A project is an externally-callable backend for your own end-users — they call it at its own hostname with a token from your identity provider, and never sign in to ModuleX."
            action={
              <Button size="sm" onClick={() => setCreateOpen(true)}>
                <Plus size={14} strokeWidth={2} aria-hidden="true" />
                New project
              </Button>
            }
          />
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {projects.map(project => (
              <ProjectCard key={project.id} project={project} />
            ))}
          </div>
        )}
      </div>
    </>
  )
}
