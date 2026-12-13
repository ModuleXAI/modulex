// Modified for the self-hosted version of ModuleX.
'use client'

import { Badge } from '@/components/ui/badge'
import { CopyButton } from '@/components/projects/copy-button'
import { ProjectLogo } from '@/components/projects/project-logo'
import { VERIFIER_PRESETS } from '@/lib/projects/verifier-presets'
import { domainStatusKind, domainStatusLabel, projectAddressLabel, projectBaseUrl } from '@/lib/projects/status'
import { statusBadgeClass } from '@/lib/status-styles'
import { cn } from '@/lib/utils'
import type { ProjectDetail } from '@/types/projects'

export function ProjectDetailHeader({ project }: { project: ProjectDetail }) {
  const baseUrl = projectBaseUrl(project)

  return (
    <div className="flex items-start gap-3">
      <ProjectLogo fileId={project.logo_file_id} name={project.name} size={40} />

      <div className="min-w-0 flex-1 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="truncate text-base font-medium text-(--text-primary)">{project.name}</h1>
          <span className="font-mono text-xs text-(--text-tier-3)">{project.slug}</span>
          <Badge>{VERIFIER_PRESETS[project.verifier_provider]?.label ?? project.verifier_provider}</Badge>
          {project.custom_domain_status !== 'none' && (
            <Badge
              className={cn(
                'before:border-transparent',
                statusBadgeClass[domainStatusKind[project.custom_domain_status]]
              )}
            >
              {domainStatusLabel[project.custom_domain_status]}
            </Badge>
          )}
        </div>

        <div className="flex items-center gap-1">
          {baseUrl ? (
            <>
              <span className="truncate font-mono text-xs text-(--text-secondary)">{baseUrl}</span>
              <CopyButton value={baseUrl} label="base URL" />
            </>
          ) : (
            <span className="text-xs text-(--text-tier-3)">
              {projectAddressLabel(project)}. See Settings &amp; Domain for setup instructions.
            </span>
          )}
        </div>

        {project.description && (
          <p className="text-xs text-(--text-secondary)">{project.description}</p>
        )}
      </div>
    </div>
  )
}
