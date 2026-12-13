// Modified for the self-hosted version of ModuleX.
'use client'

import * as React from 'react'
import { Archive, FilePlus, FolderPlus, Plus, Upload } from 'lucide-react'

import { Panel } from '@/components/shell/section-shell'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { FileTree } from '@/components/files/file-tree'
import { StorageUsageMeter } from '@/components/files/storage-usage-meter'
import { useFilesWorkspace } from '@/components/files/files-workspace-provider'

/**
 * Files section panel: the workspace file tree as persistent navigation, in
 * the shell's 240px second panel (⌘B / HeadBar toggle, like every other
 * section). All state is the workspace provider's — this panel is chrome plus
 * the "+" menu, so collapsing it can never strand an upload or a pending save.
 */
export function FilesPanel() {
  const workspace = useFilesWorkspace()
  const addFilesInputRef = React.useRef<HTMLInputElement>(null)
  const targetFolderId = workspace.focusedFolder?.id ?? null

  return (
    <Panel
      title="Files"
      action={
        workspace.canEdit ? (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button
                type="button"
                aria-label="Add"
                title="Add"
                className="surface-trigger flex h-7 w-7 items-center justify-center rounded-md text-foreground"
              >
                <Plus size={14} strokeWidth={2} />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem
                disabled={workspace.uploadsUnavailable}
                onClick={() => addFilesInputRef.current?.click()}
              >
                <Upload size={14} strokeWidth={1.5} aria-hidden="true" />
                Add files…
              </DropdownMenuItem>
              <DropdownMenuItem
                disabled={workspace.uploadsUnavailable}
                onClick={() => workspace.requestNewFile(targetFolderId)}
              >
                <FilePlus size={14} strokeWidth={1.5} aria-hidden="true" />
                New file
              </DropdownMenuItem>
              <DropdownMenuItem onClick={() => workspace.requestNewFolder(targetFolderId)}>
                <FolderPlus size={14} strokeWidth={1.5} aria-hidden="true" />
                New folder
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        ) : undefined
      }
    >
      <input
        ref={addFilesInputRef}
        type="file"
        multiple
        className="hidden"
        onChange={e => {
          const picked = e.target.files ? Array.from(e.target.files) : []
          e.target.value = ''
          if (picked.length > 0) workspace.startUpload(picked, targetFolderId)
        }}
      />

      {workspace.uploadsUnavailable && workspace.canEdit && (
        <p className="mx-2 mb-1 shrink-0 rounded-md border border-dashed border-fill-2 bg-fill-3 px-2 py-1.5 text-xs text-muted-foreground">
          File uploads are unavailable in this environment.
        </p>
      )}

      <FileTree
        canEdit={workspace.canEdit}
        activeFileId={workspace.activeId}
        uploads={workspace.uploads}
        onOpenFile={workspace.openFile}
        onStartUpload={workspace.startUpload}
        onDownloadFile={file => workspace.downloadFile(file.id, file.original_name)}
        onMoveRequest={workspace.requestMove}
        onArchiveRequest={workspace.requestArchive}
        onNewFileRequest={workspace.requestNewFile}
        onNewFolderRequest={workspace.requestNewFolder}
        draft={workspace.draft}
        onDraftCommit={workspace.commitDraft}
        onDraftCancel={workspace.cancelDraft}
        onFocusedFolderChange={workspace.setFocusedFolderId}
        onRetryUpload={workspace.retryUpload}
        onCancelUpload={workspace.dismissUpload}
        onFileRenamed={workspace.handleFileRenamed}
      />

      <button
        type="button"
        onClick={() => workspace.setArchivedOpen(true)}
        className="flex shrink-0 items-center gap-1.5 border-t border-fill-2 px-3 py-2 text-2xs text-muted-foreground transition-colors hover:bg-fill-2 hover:text-(--text-primary)"
      >
        <Archive size={12} strokeWidth={1.5} aria-hidden="true" />
        Archived
      </button>

      <StorageUsageMeter />
    </Panel>
  )
}
