'use client'

import * as React from 'react'
import { useParams, usePathname, useRouter, useSearchParams } from 'next/navigation'
import { FileText, KeyRound, ScrollText, Settings, Workflow } from 'lucide-react'

import { HeadBar } from '@/components/shell/head-bar'
import { QueryErrorState } from '@/components/ui/query-error-state'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { AuthenticationTab } from '@/components/projects/authentication-tab'
import { EndpointsTab } from '@/components/projects/endpoints-tab'
import { ProjectFilesTab } from '@/components/projects/project-files-tab'
import { LogsTab } from '@/components/projects/logs-tab'
import { ProjectDetailHeader } from '@/components/projects/project-detail-header'
import { SettingsTab } from '@/components/projects/settings-tab'
import { useProject } from '@/hooks/use-projects'

const TABS = [
  { id: 'endpoints', label: 'Endpoints', icon: Workflow },
  { id: 'authentication', label: 'Authentication', icon: KeyRound },
  { id: 'logs', label: 'Logs', icon: ScrollText },
  { id: 'files', label: 'Files', icon: FileText },
  { id: 'settings', label: 'Settings & Domain', icon: Settings },
] as const

type TabId = (typeof TABS)[number]['id']

function isTabId(value: string | null): value is TabId {
  return !!value && TABS.some(tab => tab.id === value)
}

export default function ProjectDetailPage() {
  const params = useParams<{ id: string }>()
  const projectId = params?.id ?? ''
  const router = useRouter()
  const pathname = usePathname() ?? ''
  const searchParams = useSearchParams()

  const tabParam = searchParams.get('tab')
  const activeTab: TabId = isTabId(tabParam) ? tabParam : 'endpoints'

  const projectQuery = useProject(projectId)
  const project = projectQuery.data

  const selectTab = (tab: string) => {
    const next = new URLSearchParams(searchParams.toString())
    next.set('tab', tab)
    router.replace(`${pathname}?${next.toString()}`, { scroll: false })
  }

  return (
    <>
      <HeadBar label={project?.name ?? 'Project'} showPanelButton />

      <div className="min-h-0 flex-1 overflow-y-auto p-4">
        {projectQuery.error ? (
          <QueryErrorState
            description={(projectQuery.error as Error).message}
            onRetry={() => {
              void projectQuery.refetch()
            }}
          />
        ) : !project ? (
          <div className="space-y-4">
            <div className="flex items-start gap-3">
              <Skeleton className="h-10 w-10 rounded-lg" />
              <div className="space-y-2">
                <Skeleton className="h-4 w-48" />
                <Skeleton className="h-3 w-64" />
              </div>
            </div>
            <Skeleton className="h-9 w-full max-w-md rounded-lg" />
            <Skeleton className="h-40 w-full rounded-xl" />
          </div>
        ) : (
          <div className="space-y-5">
            <ProjectDetailHeader project={project} />

            {/* Radix unmounts inactive tab panels by default, so only the open
                tab's queries are ever subscribed. */}
            <Tabs value={activeTab} onValueChange={selectTab}>
              <TabsList className="h-9 w-full justify-start overflow-x-auto sm:w-auto">
                {TABS.map(tab => (
                  <TabsTrigger key={tab.id} value={tab.id} className="gap-1.5">
                    <tab.icon size={14} strokeWidth={1.5} aria-hidden="true" />
                    {tab.label}
                  </TabsTrigger>
                ))}
              </TabsList>

              <TabsContent value="endpoints" className="mt-4">
                <EndpointsTab project={project} />
              </TabsContent>
              <TabsContent value="authentication" className="mt-4">
                <AuthenticationTab project={project} />
              </TabsContent>
              <TabsContent value="logs" className="mt-4">
                <LogsTab project={project} />
              </TabsContent>
              <TabsContent value="files" className="mt-4">
                <ProjectFilesTab project={project} />
              </TabsContent>
              <TabsContent value="settings" className="mt-4">
                <SettingsTab project={project} />
              </TabsContent>
            </Tabs>
          </div>
        )}
      </div>
    </>
  )
}
