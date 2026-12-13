// Modified for the self-hosted version of ModuleX.
'use client'

import * as React from 'react'
import { usePathname, useRouter } from 'next/navigation'
import { Plus } from 'lucide-react'

import { Panel, PanelRow, PanelSearch } from '@/components/shell/section-shell'
import { CreateProjectDialog } from '@/components/projects/create-project-dialog'
import { ProjectLogo } from '@/components/projects/project-logo'
import { useProjects } from '@/hooks/use-projects'
import { projectPath, ROUTES } from '@/lib/routes'

/**
 * Projects section panel: the project list as persistent navigation. Selection
 * is the route's own project id, so the panel needs no state of its own beyond
 * its search box.
 */
export function ProjectsPanel() {
  const router = useRouter()
  const pathname = usePathname() ?? ''
  const selectedId = pathname.startsWith(`${ROUTES.PROJECTS}/`)
    ? pathname.split('/')[2] || null
    : null

  const { projects, hosting, loading } = useProjects()
  const [createOpen, setCreateOpen] = React.useState(false)
  const [query, setQuery] = React.useState('')

  const filtered = React.useMemo(() => {
    const term = query.trim().toLowerCase()
    if (!term) return projects
    return projects.filter(
      project =>
        project.name.toLowerCase().includes(term) || project.slug.toLowerCase().includes(term)
    )
  }, [projects, query])

  const isEmpty = !loading && projects.length === 0

  return (
    <Panel
      title="Projects"
      action={
        <button
          type="button"
          onClick={() => setCreateOpen(true)}
          aria-label="New project"
          title="New project"
          className="surface-trigger flex h-7 w-7 items-center justify-center rounded-md text-foreground"
        >
          <Plus size={14} strokeWidth={2} />
        </button>
      }
    >
      <CreateProjectDialog open={createOpen} onOpenChange={setCreateOpen} hosting={hosting} />

      {projects.length > 0 && (
        <PanelSearch value={query} onChange={setQuery} placeholder="Search" />
      )}

      {isEmpty ? (
        <div className="flex h-full items-center p-2">
          <div className="flex w-full flex-col items-center gap-y-3 p-3 text-center">
            <span className="text-base font-semibold text-(--text-tier-3)">No projects yet</span>
            <span className="text-sm text-(--text-tier-3)">
              Create a project when you want to give an app access to a workflow or assistant.
            </span>
          </div>
        </div>
      ) : (
        <nav aria-label="Projects" className="min-h-0 grow overflow-y-auto no-scrollbar p-2 pt-0">
          <div className="flex flex-col gap-y-0.5">
            {loading && projects.length === 0 ? (
              <div className="px-2 py-1.5 text-xs text-(--text-tier-3)">Loading…</div>
            ) : (
              filtered.map(project => (
                <PanelRow
                  key={project.id}
                  selected={selectedId === project.id}
                  onClick={() => router.push(projectPath(project.id))}
                >
                  <ProjectLogo fileId={project.logo_file_id} name={project.name} size={20} />
                  <span className="truncate">{project.name}</span>
                </PanelRow>
              ))
            )}
          </div>
        </nav>
      )}
    </Panel>
  )
}
