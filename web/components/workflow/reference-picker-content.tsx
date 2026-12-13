'use client';

import { ChevronRight, Link2 } from 'lucide-react';
import * as React from 'react';
import { MentionItem, useMentionContext } from '@/components/ui/mention';
import { ToolLogo } from '@/components/ui/tool-logo';
import { type NodeCategory, nodeCategoryClass } from '@/lib/node-colors';
import type {
  OutputPath,
  OutputReference,
} from '@/lib/workflow/reference-utils';
import { cn } from '@/lib/utils';

// Sampled type palette (config-tab drawer): only array and boolean carry a
// hue; every other type reads muted. Theme-invariant tokens.
export const referenceTypeColors: Record<string, string> = {
  string: 'text-(--peek-muted)',
  number: 'text-(--peek-muted)',
  integer: 'text-(--peek-muted)',
  boolean: 'text-(--ref-type-boolean)',
  array: 'text-(--ref-type-array)',
  object: 'text-(--peek-muted)',
  any: 'text-(--peek-muted)',
};

export interface HierarchicalPath {
  path: string;
  fullReference: string;
  type: string;
  description?: string;
  children?: HierarchicalPath[];
}

/**
 * Group flat schema paths into a tree: properties of `arr[0]` nest under the
 * `arr` array entry so the list reads as structure, not a path dump.
 */
export function createHierarchicalPaths(
  paths: OutputPath[]
): HierarchicalPath[] {
  const hierarchical: HierarchicalPath[] = [];
  const arrayParents = new Map<string, HierarchicalPath>();
  const arrayParentNames = new Set<string>();

  for (const path of paths) {
    const arrayMatch = path.path.match(/^(.+?)\[0\]/);
    if (arrayMatch) arrayParentNames.add(arrayMatch[1]);
  }

  const ensureArrayParent = (arrayName: string, fallback: OutputPath) => {
    let parent = arrayParents.get(arrayName);
    if (!parent) {
      const arrayPath = paths.find((p) => p.path === arrayName);
      parent = {
        path: arrayName,
        fullReference: arrayPath?.fullReference || fallback.fullReference,
        type: 'array',
        description: arrayPath?.description,
        children: [],
      };
      arrayParents.set(arrayName, parent);
      hierarchical.push(parent);
    }
    return parent;
  };

  for (const path of paths) {
    const arrayMatch = path.path.match(/^(.+?)\[0\](.*)$/);

    if (arrayMatch) {
      const [, arrayName, afterArray] = arrayMatch;
      const parent = ensureArrayParent(arrayName, path);
      if (afterArray) {
        parent.children?.push({
          path: afterArray.replace(/^\./, ''),
          fullReference: path.fullReference,
          type: path.type,
          description: path.description,
        });
      } else if (parent.children?.length === 0) {
        parent.children.push({
          path: '[0]',
          fullReference: path.fullReference,
          type: path.type,
          description: path.description ?? 'First item',
        });
      }
    } else if (path.path !== '' && !arrayParentNames.has(path.path)) {
      hierarchical.push({
        path: path.path,
        fullReference: path.fullReference,
        type: path.type,
        description: path.description,
      });
    }
  }

  return hierarchical;
}

function NodeIcon({ output }: { output: OutputReference }) {
  if (output.nodeType === 'tool' && output.toolInfo?.logo) {
    return (
      <div className="w-4 h-4 rounded flex items-center justify-center bg-muted/50 shrink-0">
        <ToolLogo
          toolName={output.toolInfo.integrationName}
          logo={output.toolInfo.logo}
          alt={output.toolInfo.integrationName}
          customSize={12}
        />
      </div>
    );
  }

  const category = (
    output.nodeType in nodeCategoryClass ? output.nodeType : 'unknown'
  ) as NodeCategory;
  const colors = nodeCategoryClass[category];

  return (
    <div
      aria-hidden="true"
      className={cn(
        'w-4 h-4 rounded flex items-center justify-center shrink-0',
        colors.bg
      )}
    >
      <Link2 size={12} strokeWidth={1.5} className={colors.text} />
    </div>
  );
}

function PathRow({
  path,
  output,
  searching,
  depth = 0,
}: {
  path: HierarchicalPath;
  output: OutputReference;
  searching: boolean;
  depth?: number;
}) {
  return (
    <>
      <MentionItem
        value={path.fullReference}
        label={path.path || output.nodeName}
        className={cn(
          'menu-item flex items-center gap-2 rounded-md px-2 py-1.5 cursor-pointer select-none',
          depth > 0 && 'ml-3'
        )}
        title={path.description}
      >
        {searching && (
          <span className="text-[11px] text-muted-foreground truncate max-w-[96px] shrink-0">
            {output.nodeName}
          </span>
        )}
        <code className="text-[11px] font-mono truncate flex-1">
          {path.path || 'full output'}
        </code>
        <span
          className={cn(
            'text-[11px] shrink-0',
            referenceTypeColors[path.type] ?? referenceTypeColors.any
          )}
        >
          {path.type}
        </span>
      </MentionItem>
      {path.children?.map((child) => (
        <PathRow
          key={`${output.nodeId}-${child.fullReference}`}
          path={child}
          output={output}
          searching={searching}
          depth={depth + 1}
        />
      ))}
    </>
  );
}

export interface ReferencePickerContentProps {
  outputs: OutputReference[];
}

/**
 * Body of the reference mention popover: upstream nodes grouped with their
 * output paths. While a search query is active the group chrome collapses
 * away and matching rows render flat with their node name prefixed.
 */
export function ReferencePickerContent({
  outputs,
}: ReferencePickerContentProps) {
  const context = useMentionContext('ReferencePickerContent');
  const searching = context.filterStore.search.length > 0;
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
      <div className="px-3 py-4 text-[11px] text-muted-foreground text-center">
        No upstream references yet — connect nodes into this one to use their
        outputs here
      </div>
    );
  }

  return (
    <div
      role="presentation"
      className="max-h-64 overflow-y-auto overscroll-contain p-1 space-y-0.5"
    >
      {outputs.map((output) => {
        const hierarchical = createHierarchicalPaths(output.paths);
        const rootPath = output.paths.find((p) => p.path === '');
        const isCollapsed = collapsed.has(output.nodeId) && !searching;
        const fieldCount = hierarchical.length;

        const anyVisible =
          !searching ||
          output.paths.some((p) =>
            p.fullReference ? context.getIsItemVisible(p.fullReference) : false
          );
        if (!anyVisible) return null;

        return (
          <div key={output.nodeId} role="group" aria-label={output.nodeName}>
            {/* Collapse toggle is mouse-only chrome: keyboard users navigate
                options via aria-activedescendant and never need it, and a
                focusable button is not a valid listbox child. */}
            {!searching && (
              <button
                type="button"
                tabIndex={-1}
                aria-hidden="true"
                onClick={() => toggleNode(output.nodeId)}
                className="menu-item w-full flex items-center gap-1.5 rounded-md px-1.5 py-1.5 text-left"
              >
                <ChevronRight
                  aria-hidden="true"
                  size={12}
                  strokeWidth={1.5}
                  className={cn(
                    'text-muted-foreground transition-transform duration-fast shrink-0',
                    !isCollapsed && 'rotate-90',
                    fieldCount === 0 && 'invisible'
                  )}
                />
                <NodeIcon output={output} />
                <span className="text-[11px] font-medium truncate flex-1">
                  {output.nodeName}
                </span>
                <span className="text-[11px] text-muted-foreground tabular-nums shrink-0">
                  {fieldCount > 0
                    ? `${fieldCount} ${fieldCount === 1 ? 'field' : 'fields'}`
                    : 'output'}
                </span>
              </button>
            )}

            {!isCollapsed && (
              <div
                role="presentation"
                className={cn(!searching && 'ml-4 border-l border-fill-2 pl-1.5 py-0.5')}
              >
                {rootPath?.fullReference && (
                  <PathRow
                    path={{
                      path: '',
                      fullReference: rootPath.fullReference,
                      type: rootPath.type,
                      description: rootPath.description,
                    }}
                    output={output}
                    searching={searching}
                  />
                )}
                {hierarchical.map((path) => (
                  <PathRow
                    key={`${output.nodeId}-${path.fullReference}`}
                    path={path}
                    output={output}
                    searching={searching}
                  />
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
