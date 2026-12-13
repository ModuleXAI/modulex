'use client';

import { Merge, Plus, X } from 'lucide-react';
import * as React from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  isPureReference,
  isSpreadReference,
  setSpreadReference,
} from '@/lib/workflow/reference-mentions';
import type { ParamFieldType } from '@/lib/workflow/param-schema';
import type { OutputReference } from '@/lib/workflow/reference-utils';
import { useBuilderDetails } from '@/hooks/use-builder-details';
import { cn } from '@/lib/utils';
import { statusTextClass } from '@/lib/status-styles';
import { ReferenceField } from './reference-field';

type ListItem = string | number | boolean;

/**
 * Whether a stored array can be edited row-by-row. Arrays holding objects or
 * nested arrays need the JSON editor.
 */
export function isListEditableArray(value: unknown): value is ListItem[] {
  return (
    Array.isArray(value) &&
    value.every(
      (item) =>
        typeof item === 'string' ||
        typeof item === 'number' ||
        typeof item === 'boolean'
    )
  );
}

function coerceItem(text: string, itemsType?: ParamFieldType): ListItem {
  // References stay strings — the engine resolves them in place per item.
  if (text.includes('{{')) return text;
  if (itemsType === 'number' || itemsType === 'integer') {
    const parsed = Number(text);
    if (text.trim() !== '' && Number.isFinite(parsed)) return parsed;
  }
  if (itemsType === 'boolean') {
    if (text === 'true') return true;
    if (text === 'false') return false;
  }
  return text;
}

function referenceResolvesToArray(
  item: string,
  outputs: OutputReference[]
): boolean {
  if (!isPureReference(item)) return false;
  const plain = setSpreadReference(item, false);
  for (const output of outputs) {
    const path = output.paths.find((p) => p.fullReference === plain);
    if (path) return path.type === 'array';
    if (plain === `{{${output.nodeId}}}`) {
      const root = output.paths.find((p) => p.path === '');
      return root?.type === 'array';
    }
  }
  return false;
}

export interface ArrayParamEditorProps {
  value: unknown;
  onChange: (value: unknown) => void;
  outputs: OutputReference[];
  disabled?: boolean;
  itemsType?: ParamFieldType;
  allowReferences?: boolean;
  name: string;
}

/**
 * Row-by-row editor for array params: each row is a literal or an upstream
 * reference (the engine resolves pure `{{ref}}` items in place, preserving
 * their native type). Empty rows are never committed — the engine raises on
 * `''` list items.
 */
export function ArrayParamEditor({
  value,
  onChange,
  outputs,
  disabled,
  itemsType,
  allowReferences = true,
  name,
}: ArrayParamEditorProps) {
  const toRows = React.useCallback((input: unknown): string[] => {
    let parsed = input;
    // Legacy values may hold the array as a JSON string.
    if (typeof parsed === 'string' && parsed.trim() !== '') {
      try {
        parsed = JSON.parse(parsed);
      } catch {
        return [];
      }
    }
    return isListEditableArray(parsed) ? parsed.map((item) => String(item)) : [];
  }, []);

  const [rows, setRows] = React.useState<string[]>(() => toRows(value));
  const lastCommittedRef = React.useRef<string>(JSON.stringify(toRows(value)));

  React.useEffect(() => {
    const incoming = JSON.stringify(toRows(value));
    if (incoming !== lastCommittedRef.current) {
      lastCommittedRef.current = incoming;
      setRows(toRows(value));
    }
  }, [value, toRows]);

  const commit = React.useCallback(
    (nextRows: string[]) => {
      const items = nextRows
        .filter((row) => row.trim() !== '')
        .map((row) => coerceItem(row, itemsType));
      lastCommittedRef.current = JSON.stringify(items.map(String));
      onChange(items);
    },
    [itemsType, onChange]
  );

  const updateRow = (index: number, next: string) => {
    const nextRows = rows.map((row, i) => (i === index ? next : row));
    setRows(nextRows);
    commit(nextRows);
  };

  const removeRow = (index: number) => {
    const nextRows = rows.filter((_, i) => i !== index);
    setRows(nextRows);
    commit(nextRows);
  };

  const addRow = () => setRows((prev) => [...prev, '']);

  // Backend capability: `{{...ref}}` list items splice the referenced array
  // in place. Without it, array references nest — keep warning instead.
  const spreadSupported =
    useBuilderDetails().builderDetails?.features?.array_spread === true;

  const toggleSpread = (index: number) => {
    const row = rows[index]?.trim() ?? '';
    updateRow(index, setSpreadReference(row, !isSpreadReference(row)));
  };

  const hasArrayReferenceItem =
    allowReferences &&
    !spreadSupported &&
    rows.some((row) => referenceResolvesToArray(row.trim(), outputs));

  return (
    <div className="space-y-1.5">
      {rows.map((row, index) => {
        const trimmed = row.trim();
        const isSpread = isSpreadReference(trimmed);
        const showSpreadToggle =
          allowReferences && spreadSupported && isPureReference(trimmed);

        return (
          <div key={index} className="flex items-center gap-1">
            <div className="flex-1 min-w-0">
              {allowReferences ? (
                <ReferenceField
                  value={row}
                  onChange={(next) => updateRow(index, next)}
                  outputs={outputs}
                  disabled={disabled}
                  placeholder={`Item ${index + 1}`}
                  aria-label={`${name} item ${index + 1}`}
                  debounceMs={250}
                />
              ) : (
                <Input
                  value={row}
                  onChange={(event) => updateRow(index, event.target.value)}
                  placeholder={`Item ${index + 1}`}
                  aria-label={`${name} item ${index + 1}`}
                  disabled={disabled}
                  className="h-8 text-xs font-mono"
                />
              )}
            </div>
            {showSpreadToggle && (
              <button
                type="button"
                aria-pressed={isSpread}
                aria-label={`Merge referenced array into ${name}`}
                title={
                  isSpread
                    ? 'Merging — the referenced array’s elements join this list. Click to nest as one item'
                    : 'Nesting — the reference lands as one item. Click to merge its elements into this list'
                }
                onClick={() => toggleSpread(index)}
                disabled={disabled}
                className={cn(
                  'flex items-center justify-center w-6 h-6 rounded shrink-0 transition-colors duration-fast',
                  'disabled:opacity-50 disabled:pointer-events-none',
                  isSpread
                    ? 'text-primary bg-primary/10'
                    : 'text-muted-foreground hover:text-foreground hover:bg-[var(--bg-overlay)] focus-visible:text-foreground focus-visible:bg-[var(--bg-overlay)]'
                )}
              >
                <Merge size={14} strokeWidth={1.5} aria-hidden="true" />
              </button>
            )}
            <Button
              variant="ghost"
              size="icon"
              aria-label={`Remove item ${index + 1}`}
              className="h-6 w-6 shrink-0 text-muted-foreground hover:text-destructive"
              onClick={() => removeRow(index)}
              disabled={disabled}
            >
              <X size={14} strokeWidth={1.5} aria-hidden="true" />
            </Button>
          </div>
        );
      })}

      <Button
        variant="outline"
        size="sm"
        className="w-full h-7 text-xs"
        onClick={addRow}
        disabled={disabled}
      >
        <Plus size={14} strokeWidth={2} className="mr-1.5" />
        Add item
      </Button>

      {hasArrayReferenceItem && (
        <p className={cn('text-xs', statusTextClass.warning)}>
          An item references a whole array — it nests as a single element at
          run time instead of merging its contents
        </p>
      )}
    </div>
  );
}
