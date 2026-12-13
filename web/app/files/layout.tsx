import { FilesWorkspaceProvider } from '@/components/files/files-workspace-provider'
import { ContentScreen } from '@/components/shell/content-screen'
import { FilesPanel } from '@/components/shell/panels/files-panel'
import { SectionShell } from '@/components/shell/section-shell'
import type { Metadata } from 'next'

export const metadata: Metadata = { title: 'Files' }

/**
 * Files needs shared state ABOVE the panel/content split (the tree and the
 * editor are siblings here), so the section is wrapped in the workspace
 * provider. Leaving /files unmounts it — that unmount is what flushes
 * pending saves.
 */
export default function FilesLayout({ children }: { children: React.ReactNode }) {
  return (
    <FilesWorkspaceProvider>
      <SectionShell panel={<FilesPanel />}>
        <ContentScreen>{children}</ContentScreen>
      </SectionShell>
    </FilesWorkspaceProvider>
  )
}
