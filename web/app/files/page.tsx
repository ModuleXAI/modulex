"use client"

import { FileText, Plus } from 'lucide-react'

import { HeadBar } from '@/components/shell/head-bar'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { SegmentedControl } from '@/components/ui/segmented-control'
import { EditorTabs } from '@/components/files/editor-tabs'
import { EditorPane } from '@/components/files/editor-pane'
import { useFilesWorkspace } from '@/components/files/files-workspace-provider'
import { classifyFile, isEditable, tabHasPreviewToggle } from '@/lib/files/file-kinds'
import { resolveFileView, type FileView } from '@/lib/files/view-mode'

/**
 * The Files content screen: editor tabs over a kind-dispatched editor/preview
 * pane, full-bleed inside the frame. The file tree is the shell's second panel
 * (FilesPanel); everything they share comes from FilesWorkspaceProvider. The
 * archive is a dialog off the panel footer, not a view of this screen.
 */
export default function FilesPage() {
  const workspace = useFilesWorkspace()
  const { activeTab } = workspace

  // The toggle sits above EditorPane, so its enablement is decided from tab
  // metadata alone — the pane's own guard still gates what actually renders.
  const toggleable = activeTab
    ? tabHasPreviewToggle(activeTab.name, activeTab.contentType, activeTab.size)
    : false
  const editable =
    !!activeTab &&
    workspace.canEdit &&
    isEditable(classifyFile(activeTab.name, activeTab.contentType), activeTab.size)
  const view = resolveFileView({
    choice: activeTab ? workspace.viewChoices[activeTab.fileId] : undefined,
    editable,
    toggleable,
  })

  return (
    <>
      <HeadBar
        label="Files"
        showPanelButton
        right={
          activeTab && toggleable ? (
            <SegmentedControl
              size="sm"
              value={view}
              onValueChange={value => workspace.setViewChoice(activeTab.fileId, value as FileView)}
              options={[
                { value: 'source', label: 'Source' },
                { value: 'preview', label: 'Preview' },
              ]}
              aria-label="Editor view"
            />
          ) : undefined
        }
      />

      <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
        <EditorTabs
          tabs={workspace.tabs}
          activeId={workspace.activeId}
          dirtyIds={workspace.dirtyIds}
          onActivate={workspace.activateTab}
          onClose={workspace.requestCloseTab}
        />
        {activeTab ? (
          <div className="min-h-0 flex-1">
            <EditorPane
              key={activeTab.fileId}
              tab={activeTab}
              canEdit={workspace.canEdit}
              saver={workspace.saver}
              view={view}
              onDownload={() => workspace.downloadFile(activeTab.fileId, activeTab.name)}
              onNameResolved={workspace.updateTabName}
              autoFocus={workspace.autoFocusFileId === activeTab.fileId}
            />
          </div>
        ) : (
          <div className="flex min-h-[50vh] items-center justify-center">
            <EmptyState
              icon={FileText}
              title="No file open"
              className="border-none"
              description={
                workspace.canEdit
                  ? 'Select a file in the tree, drop files to upload, or create a new one'
                  : 'Select a file in the tree to view it'
              }
              action={
                workspace.canEdit ? (
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    className="mt-1 gap-1.5"
                    onClick={() => workspace.requestNewFile(workspace.focusedFolder?.id ?? null)}
                  >
                    <Plus size={14} strokeWidth={2} aria-hidden="true" />
                    New file
                  </Button>
                ) : undefined
              }
            />
          </div>
        )}
      </div>
    </>
  )
}
