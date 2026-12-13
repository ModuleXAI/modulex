'use client';

import { ChevronRight, GripVertical } from 'lucide-react';
import * as React from 'react';
import type { OutputReference } from '@/lib/workflow/reference-utils';
import { cn } from '@/lib/utils';
import {
  createHierarchicalPaths,
  type HierarchicalPath,
  referenceTypeColors,
} from './reference-picker-content';

function setReferenceDragData(event: React.DragEvent, reference: string) {
  event.dataTransfer.setData('text/plain', reference);
  event.dataTransfer.setData('application/x-reference', reference);
  event.dataTransfer.effectAllowed = 'copyMove';
}

function DraggableRow({
  path,
  depth = 0,
  onDragStart,
}: {
  path: HierarchicalPath;
  depth?: number;
  onDragStart?: (reference: string) => void;
}) {
  return (
    <>
      <div
        draggable
        onDragStart={(event) => {
          setReferenceDragData(event, path.fullReference);
          onDragStart?.(path.fullReference);
        }}
        title={path.description}
        className={cn(
          'flex h-5 items-center gap-1.5 rounded px-1 cursor-grab text-2xs group',
          'hover:bg-primary/10 active:cursor-grabbing active:bg-primary/15',
          'transition-colors duration-fast',
          depth > 0 && 'ml-3'
        )}
      >
        <GripVertical
          size={10}
          strokeWidth={1.5}
          className="text-muted-foreground/40 group-hover:text-primary/60 shrink-0 transition-colors duration-fast"
        />
        <code className="font-mono text-2xs text-foreground group-hover:text-primary truncate flex-1 transition-colors duration-fast">
          {path.path || 'full output'}
        </code>
        <span
          className={cn(
            'shrink-0 text-right text-2xs',
            referenceTypeColors[path.type] ?? referenceTypeColors.any
          )}
        >
          {path.type}
        </span>
      </div>
      {path.children?.map((child) => (
        <DraggableRow
          key={child.fullReference}
          path={child}
          depth={depth + 1}
          onDragStart={onDragStart}
        />
      ))}
    </>
  );
}

export interface ReferencesPanelProps {
  outputs: OutputReference[];
  onDragStart?: (reference: string) => void;
  className?: string;
  maxHeight?: number;
}

/**
 * Upstream output references grouped by node, draggable into any reference
 * field. Lives in the inspector's bottom "Connections" drawer.
 */
export function ReferencesPanel({
  outputs,
  onDragStart,
  className,
  maxHeight = 160,
}: ReferencesPanelProps) {
  const [collapsed, setCollapsed] = React.useState<Set<string>>(
    () => new Set()
  );

  const toggleNode = (nodeId: string) => {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(nodeId)) next.delete(nodeId);
      else next.add(nodeId);
      return next;
    });
  };

  if (outputs.length === 0) {
    return (
      <div className={cn('text-xs text-muted-foreground text-center py-2', className)}>
        No connected nodes
      </div>
    );
  }

  return (
    <div
      className={cn('overflow-y-auto overscroll-contain', className)}
      style={{ maxHeight }}
    >
      <div className="space-y-2 pr-1">
        {outputs.map((output) => {
          const hierarchical = createHierarchicalPaths(output.paths);
          const rootPath = output.paths.find((p) => p.path === '');
          const isCollapsed = collapsed.has(output.nodeId);

          return (
            <div
              key={output.nodeId}
              className="overflow-hidden rounded-[7px] border border-(--run-card-border) bg-(--field-section-bg)"
            >
              <div className="flex h-8 items-center gap-0.5 px-2">
                {hierarchical.length > 0 && (
                  <button
                    type="button"
                    onClick={() => toggleNode(output.nodeId)}
                    aria-label={`${isCollapsed ? 'Expand' : 'Collapse'} ${output.nodeName}`}
                    aria-expanded={!isCollapsed}
                    className="p-1 rounded transition-colors duration-fast hover:bg-fill-2 focus-visible:bg-fill-2"
                  >
                    <ChevronRight
                      aria-hidden="true"
                      size={12}
                      strokeWidth={1.5}
                      className={cn(
                        'text-muted-foreground transition-transform duration-fast shrink-0',
                        !isCollapsed && 'rotate-90'
                      )}
                    />
                  </button>
                )}
                <div
                  draggable={!!rootPath?.fullReference}
                  onDragStart={(event) => {
                    if (!rootPath?.fullReference) return;
                    setReferenceDragData(event, rootPath.fullReference);
                    onDragStart?.(rootPath.fullReference);
                  }}
                  className={cn(
                    'flex-1 flex h-full items-center gap-1.5 px-1 transition-colors duration-fast min-w-0',
                    rootPath?.fullReference &&
                      'cursor-grab active:cursor-grabbing hover:bg-fill-2',
                    hierarchical.length === 0 && 'pl-2'
                  )}
                >
                  <span className="text-xs font-normal text-foreground truncate flex-1 text-left">
                    {output.nodeName}
                  </span>
                  {rootPath?.fullReference && (
                    <span className="text-xs text-(--peek-muted) shrink-0">
                      full output
                    </span>
                  )}
                  {hierarchical.length > 0 && (
                    <span className="text-xs text-(--peek-muted) tabular-nums shrink-0">
                      {hierarchical.length}{' '}
                      {hierarchical.length === 1 ? 'field' : 'fields'}
                    </span>
                  )}
                </div>
              </div>

              {!isCollapsed && hierarchical.length > 0 && (
                <div className="border-t border-(--field-toolbar-border) px-3 pt-1 pb-1">
                  {hierarchical.map((path) => (
                    <DraggableRow
                      key={path.fullReference}
                      path={path}
                      onDragStart={onDragStart}
                    />
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
