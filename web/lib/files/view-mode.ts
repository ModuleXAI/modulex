/**
 * Source/Preview resolution for the Files editor.
 *
 * The toggle used to live inside EditorPane, where `key={activeTab.fileId}`
 * remounted it per file and local state reset for free. It now renders in the
 * HeadBar, so the choice lives in FilesWorkspaceProvider and outlives every
 * tab switch — which makes "what does this file open on" an explicit decision
 * rather than a side effect of mounting.
 */

export type FileView = 'source' | 'preview'

/** Explicit user choices, keyed by file id. Absent = never toggled this file. */
export type FileViewChoices = Readonly<Record<string, FileView>>

export interface ViewResolutionInput {
  /** The user's explicit pick for this file, or undefined if they never toggled. */
  choice: FileView | undefined
  /** False for read-only files: no `canEdit`, oversize, or a non-text kind. */
  editable: boolean
  /** False when the kind has no rendered form — the toggle is hidden entirely. */
  toggleable: boolean
}

/**
 * Which view a file opens on: an explicit pick always wins, and otherwise
 * content the user cannot edit opens on its rendered form — reading is the only
 * thing left to do with it.
 */
export function resolveFileView({ choice, editable, toggleable }: ViewResolutionInput): FileView {
  if (choice) return choice
  return !editable && toggleable ? 'preview' : 'source'
}
