// Modified for the self-hosted version of ModuleX.
'use client'

import Link from 'next/link'
import { Boxes } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Card } from '@/components/ui/card'
import { ProjectLogo } from '@/components/projects/project-logo'
import { domainStatusKind, domainStatusLabel, projectAddressLabel } from '@/lib/projects/status'
import { projectPath } from '@/lib/routes'
import { statusBadgeClass } from '@/lib/status-styles'
import { cn } from '@/lib/utils'
import type { Project } from '@/types/projects'

export function ProjectCard({ project }: { project: Project }) {
  const endpointCount = project.endpoint_count

  return (
    <Card className="p-0 transition-colors hover:border-fill-1">
      <Link
        href={projectPath(project.id)}
        className="flex items-start gap-3 rounded-xl p-4 focus:outline-none focus-visible:shadow-focus"
      >
        <ProjectLogo fileId={project.logo_file_id} name={project.name} size={36} />

        <div className="min-w-0 flex-1 space-y-1.5">
          <div className="flex items-center gap-2">
            <span className="truncate text-sm font-medium text-(--text-primary)">
              {project.name}
            </span>
            <span className="truncate font-mono text-xs text-(--text-tier-3)">{project.slug}</span>
          </div>

          <p className="truncate font-mono text-xs text-(--text-secondary)">
            {projectAddressLabel(project)}
          </p>

          <div className="flex flex-wrap items-center gap-2 pt-0.5">
            <Badge variant="count" className="gap-1">
              <Boxes size={10} strokeWidth={1.5} aria-hidden="true" />
              {endpointCount} {endpointCount === 1 ? 'endpoint' : 'endpoints'}
            </Badge>

            {project.custom_domain_status !== 'none' && (
              <Badge
                className={cn(
                  'before:border-transparent',
                  statusBadgeClass[domainStatusKind[project.custom_domain_status]]
                )}
              >
                {project.custom_domain ?? 'Custom domain'} · {domainStatusLabel[project.custom_domain_status]}
              </Badge>
            )}
          </div>
        </div>
      </Link>
    </Card>
  )
}
