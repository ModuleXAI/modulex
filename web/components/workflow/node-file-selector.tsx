'use client';

import * as React from 'react';
import { Check, ChevronDown, File, Files, Folder, Loader2, Search } from 'lucide-react';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Input } from '@/components/ui/input';
import { buildFolderTree } from '@/components/files/folder-tree';
import { isPendingId, useFileFolders, useFilesIndex } from '@/hooks/use-files';
import { cn } from '@/lib/utils';
import type { FileRecord } from '@/types/files';

// QA 2026-07-15: node-config dropdowns share ONE trigger standard — h-9
// surface-trigger chrome with a ChevronDown 14 at opacity-50.
const fieldTriggerClass = cn(
  'surface-trigger flex h-9 w-full min-w-0 items-center justify-between gap-2 overflow-hidden',
  'rounded-[10px] px-3 text-left text-sm'
);

const rowClass = 'menu-item flex w-full items-center gap-2 rounded-md px-2 py-2 text-left';

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const units = ['KB', 'MB', 'GB'];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value < 10 ? value.toFixed(1) : Math.round(value)} ${units[unit]}`;
}

export interface NodeFileSelectorProps {
  value?: string | null;
  onChange: (fileId: string) => void;
  disabled?: boolean;
  id?: string;
  required?: boolean;
  /** Renders the field's invalid state to assistive tech. */
  invalid?: boolean;
  'aria-describedby'?: string;
}

/**
 * File picker for node config, reading the Files product's own org-scoped
 * listing. Stores the file's id; the panel's advanced mode swaps this control
 * for a reference field when the id has to come from an upstream node instead.
 */
export function NodeFileSelector({
  value,
  onChange,
  disabled = false,
  id,
  required = false,
  invalid = false,
  'aria-describedby': describedBy,
}: NodeFileSelectorProps) {
  const [open, setOpen] = React.useState(false);
  const [query, setQuery] = React.useState('');
  const popoverId = React.useId();

  const { files, isLoading } = useFilesIndex(open || !!value);
  const foldersQuery = useFileFolders('active', open);

  const folderNameById = React.useMemo(() => {
    const map = new Map<string, string>();
    for (const folder of foldersQuery.data ?? []) map.set(folder.id, folder.path || folder.name);
    return map;
  }, [foldersQuery.data]);

  const selected = files.find(file => file.id === value);

  const matches = React.useMemo(() => {
    const term = query.trim().toLowerCase();
    if (!term) return files;
    return files.filter(file => file.original_name.toLowerCase().includes(term));
  }, [files, query]);

  const secondaryLine = (file: FileRecord) => {
    const folder = file.folder_id ? folderNameById.get(file.folder_id) : null;
    return [formatSize(file.size), folder].filter(Boolean).join(' · ');
  };

  // A picked file whose row has not been paged in yet still has to read as
  // configured — the stored id is the truth, the name is a nicety.
  const triggerLabel = selected?.original_name ?? (value ? value : 'Select file');

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild onPointerDown={event => event.stopPropagation()}>
        <button
          type="button"
          id={id}
          role="combobox"
          aria-expanded={open}
          aria-controls={popoverId}
          aria-describedby={describedBy}
          aria-required={required || undefined}
          aria-invalid={invalid || undefined}
          disabled={disabled}
          className={fieldTriggerClass}
        >
          <span className="flex min-w-0 flex-1 items-center gap-2 overflow-hidden">
            <File size={17} strokeWidth={1.5} className="shrink-0 text-(--peek-muted)" aria-hidden="true" />
            <span className={cn('min-w-0 truncate', !selected && !value && 'text-(--peek-muted)')} title={triggerLabel}>
              {triggerLabel}
            </span>
          </span>
          <ChevronDown size={14} strokeWidth={1.5} className="shrink-0 opacity-50" aria-hidden="true" />
        </button>
      </PopoverTrigger>
      {/* Focus is deliberately allowed into the panel on open (it lands on the
          search field), so the list is reachable without a pointer. */}
      <PopoverContent id={popoverId} className="w-80 p-0" align="start">
        <div className="border-b border-fill-2 px-3 py-2">
          <div className="text-sm font-medium">Select file</div>
          <div className="mt-0.5 text-xs text-muted-foreground">
            Files from your organization&apos;s storage
          </div>
        </div>

        <div className="border-b border-fill-2 p-2">
          <div className="relative">
            <Search
              size={14}
              strokeWidth={1.5}
              aria-hidden="true"
              className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground"
            />
            <Input
              value={query}
              onChange={event => setQuery(event.target.value)}
              placeholder="Search files"
              aria-label="Search files"
              className="h-8 pl-8 text-xs"
            />
          </div>
        </div>

        <div className="max-h-[280px] overflow-y-auto p-2" onWheel={event => event.stopPropagation()}>
          {isLoading && files.length === 0 ? (
            <div className="flex items-center gap-2 px-2 py-3 text-xs text-muted-foreground" role="status" aria-live="polite">
              <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden="true" />
              Loading…
            </div>
          ) : matches.length === 0 ? (
            <p className="px-2 py-3 text-xs text-muted-foreground">
              {files.length === 0
                ? 'No files in this organization yet'
                : 'No files match that search'}
            </p>
          ) : (
            matches.map(file => {
              const isSelected = file.id === value;
              return (
                <button
                  key={file.id}
                  type="button"
                  aria-pressed={isSelected}
                  data-selected={isSelected || undefined}
                  onClick={() => {
                    onChange(file.id);
                    setOpen(false);
                  }}
                  className={cn(rowClass, 'justify-between')}
                >
                  <span className="flex min-w-0 flex-1 items-center gap-2">
                    <File size={14} strokeWidth={1.5} className="shrink-0 text-muted-foreground" aria-hidden="true" />
                    <span className="flex min-w-0 flex-col items-start">
                      <span className="max-w-full truncate text-xs font-medium" title={file.original_name}>
                        {file.original_name}
                      </span>
                      <span className="max-w-full truncate text-xs text-muted-foreground">
                        {secondaryLine(file)}
                      </span>
                    </span>
                  </span>
                  {isSelected && <Check size={14} strokeWidth={1.5} className="shrink-0 text-primary" aria-hidden="true" />}
                </button>
              );
            })
          )}
        </div>

      </PopoverContent>
    </Popover>
  );
}

export interface NodeFolderSelectorProps {
  value?: string | null;
  onChange: (folderId: string | null) => void;
  disabled?: boolean;
  id?: string;
}

/** Folder picker for node config. Null means the organization root. */
export function NodeFolderSelector({
  value,
  onChange,
  disabled = false,
  id,
}: NodeFolderSelectorProps) {
  const [open, setOpen] = React.useState(false);
  const popoverId = React.useId();
  const foldersQuery = useFileFolders('active', open || !!value);

  // Provisional rows (optimistic create awaiting a server id) are excluded —
  // persisting a placeholder id into node config would outlive the create.
  const folders = React.useMemo(
    () => (foldersQuery.data ?? []).filter(folder => !isPendingId(folder.id)),
    [foldersQuery.data]
  );
  const rows = React.useMemo(() => buildFolderTree(folders), [folders]);
  const selected = folders.find(folder => folder.id === value);

  // A set folder_id that is not (yet) in the active list must never read as the
  // root — the run would write somewhere other than what the field claims.
  const triggerLabel = selected
    ? selected.path || selected.name
    : !value
      ? 'All files (root)'
      : foldersQuery.isLoading
        ? 'Loading…'
        : value;

  const select = (folderId: string | null) => {
    onChange(folderId);
    setOpen(false);
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild onPointerDown={event => event.stopPropagation()}>
        <button
          type="button"
          id={id}
          role="combobox"
          aria-expanded={open}
          aria-controls={popoverId}
          disabled={disabled}
          className={fieldTriggerClass}
        >
          <span className="flex min-w-0 flex-1 items-center gap-2 overflow-hidden">
            {value ? (
              <Folder size={17} strokeWidth={1.5} className="shrink-0 text-(--peek-muted)" aria-hidden="true" />
            ) : (
              <Files size={17} strokeWidth={1.5} className="shrink-0 text-(--peek-muted)" aria-hidden="true" />
            )}
            <span className={cn('min-w-0 truncate', !selected && 'text-(--peek-muted)')} title={triggerLabel}>
              {triggerLabel}
            </span>
          </span>
          <ChevronDown size={14} strokeWidth={1.5} className="shrink-0 opacity-50" aria-hidden="true" />
        </button>
      </PopoverTrigger>
      <PopoverContent id={popoverId} className="w-72 p-0" align="start">
        <div className="max-h-[280px] overflow-y-auto p-2" onWheel={event => event.stopPropagation()}>
          <button
            type="button"
            aria-pressed={!value}
            data-selected={!value || undefined}
            onClick={() => select(null)}
            className={cn(rowClass, 'justify-between')}
          >
            <span className="flex min-w-0 items-center gap-2">
              <Files size={14} strokeWidth={1.5} className="shrink-0 text-muted-foreground" aria-hidden="true" />
              <span className="truncate text-xs">All files (root)</span>
            </span>
            {!value && <Check size={14} strokeWidth={1.5} className="shrink-0 text-primary" aria-hidden="true" />}
          </button>
          {rows.map(({ folder, depth }) => {
            const isSelected = folder.id === value;
            return (
              <button
                key={folder.id}
                type="button"
                aria-pressed={isSelected}
                data-selected={isSelected || undefined}
                onClick={() => select(folder.id)}
                style={{ paddingLeft: `${8 + (depth + 1) * 14}px` }}
                className={cn(rowClass, 'justify-between')}
              >
                <span className="flex min-w-0 items-center gap-2">
                  <Folder size={14} strokeWidth={1.5} className="shrink-0 text-muted-foreground" aria-hidden="true" />
                  <span className="truncate text-xs" title={folder.path || folder.name}>
                    {folder.name}
                  </span>
                </span>
                {isSelected && <Check size={14} strokeWidth={1.5} className="shrink-0 text-primary" aria-hidden="true" />}
              </button>
            );
          })}
        </div>
      </PopoverContent>
    </Popover>
  );
}
