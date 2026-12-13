'use client';

import { AtSign } from 'lucide-react';
import * as React from 'react';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  MentionContent,
  MentionInput,
  MentionPortal,
  MentionRoot,
  useMentionContext,
} from '@/components/ui/mention';
import { Textarea } from '@/components/ui/textarea';
import { useDebouncedCallback } from '@/hooks/use-debounced-callback';
import {
  classifyReference,
  hasUnresolvableMultiReference,
  isPureReference,
  scanReferenceMentions,
} from '@/lib/workflow/reference-mentions';
import type { OutputReference } from '@/lib/workflow/reference-utils';
import { cn } from '@/lib/utils';
import { statusTextClass } from '@/lib/status-styles';
import { ReferencePickerContent } from './reference-picker-content';

export interface ReferenceFieldProps {
  value: string;
  onChange: (value: string) => void;
  outputs: OutputReference[];
  multiline?: boolean;
  rows?: number;
  placeholder?: string;
  disabled?: boolean;
  className?: string;
  id?: string;
  label?: string;
  'aria-label'?: string;
  description?: string;
  /**
   * Pure-reference sites (transformer/guardrails source, loop refs): the
   * backend resolves these with `resolve_reference` only, so anything other
   * than exactly one `{{ref}}` breaks at run time. Renders a validation
   * message and auto-opens the picker on focus when empty.
   */
  singleReference?: boolean;
  required?: boolean;
  /**
   * Warn on brace-bracketed non-pure values (`{{a}}{{b}}`). Only correct for
   * mapping-resolved fields (tool/function input_mapping) — template-resolved
   * fields like prompts handle adjacent references fine.
   */
  warnMultiReference?: boolean;
  autoFocus?: boolean;
  debounceMs?: number;
  /**
   * `composite` (multiline only): field-chrome outer box with a borderless
   * textarea region and a 40px bottom toolbar hosting the @-insert button
   * (Figma Prompt anatomy). `default` keeps the floating corner button.
   */
  variant?: 'default' | 'composite';
}

function OpenAtCaretBridge({
  refObject,
}: {
  refObject: React.MutableRefObject<(() => void) | null>;
}) {
  const context = useMentionContext('OpenAtCaretBridge');
  React.useEffect(() => {
    refObject.current = context.openAtCaret;
    return () => {
      refObject.current = null;
    };
  }, [context.openAtCaret, refObject]);
  return null;
}

function InsertReferenceButton({
  multiline,
  disabled,
  inline = false,
}: {
  multiline: boolean;
  disabled: boolean;
  inline?: boolean;
}) {
  const context = useMentionContext('InsertReferenceButton');

  return (
    <button
      type="button"
      tabIndex={-1}
      aria-label="Insert reference"
      title="Insert reference — or type @ or {{"
      disabled={disabled}
      onClick={() => context.openAtCaret()}
      className={cn(
        'flex items-center justify-center rounded',
        'hover:text-foreground hover:bg-[var(--bg-overlay)]',
        'transition-colors duration-fast disabled:opacity-50 disabled:pointer-events-none',
        inline
          ? 'h-6 w-6 text-(--peek-muted)'
          : cn(
              'absolute right-1.5 w-5 h-5 text-muted-foreground',
              multiline ? 'top-1.5' : 'top-1/2 -translate-y-1/2'
            )
      )}
    >
      <AtSign size={inline ? 16 : 14} strokeWidth={1.5} aria-hidden="true" />
    </button>
  );
}

/**
 * Text field for workflow node parameters that can mention upstream node
 * outputs as `{{nodeId.path}}` tokens. Typing `@` or `{{` (or pressing the
 * field's @ button) opens a caret-anchored picker of connected nodes; tokens
 * highlight in place, delete atomically, and serialize exactly as stored.
 */
export function ReferenceField({
  value,
  onChange,
  outputs,
  multiline = false,
  rows = 3,
  placeholder,
  disabled = false,
  className,
  id,
  label,
  'aria-label': ariaLabel,
  description,
  singleReference = false,
  required = false,
  warnMultiReference = false,
  autoFocus = false,
  debounceMs = 400,
  variant = 'default',
}: ReferenceFieldProps) {
  const isComposite = variant === 'composite' && multiline;
  // Loosely-typed node configs can hand us undefined/null.
  const externalValue = typeof value === 'string' ? value : '';
  const generatedId = React.useId();
  const fieldId = id ?? generatedId;
  const hintId = `${fieldId}-hint`;
  const descriptionId = `${fieldId}-description`;
  const [localValue, setLocalValue] = React.useState(externalValue);
  // Pre-existing problematic values surface immediately; freshly typed ones
  // only after the first blur (validation-on-blur convention).
  const [touched, setTouched] = React.useState(() => externalValue.trim() !== '');
  const [isDragOver, setIsDragOver] = React.useState(false);
  const lastCommittedRef = React.useRef(externalValue);
  const openAtCaretRef = React.useRef<(() => void) | null>(null);
  const inputElementRef = React.useRef<
    HTMLInputElement | HTMLTextAreaElement | null
  >(null);

  const commit = React.useCallback(
    (next: string) => {
      lastCommittedRef.current = next;
      onChange(next);
    },
    [onChange]
  );
  const { debouncedCallback: debouncedCommit, flush, cancel } =
    useDebouncedCallback(commit, debounceMs);

  // Accept external updates (collaboration, programmatic rewrites) but never
  // let our own commit echo clobber newer local typing. A pending commit is
  // canceled — the external write wins.
  React.useEffect(() => {
    if (externalValue !== lastCommittedRef.current) {
      cancel();
      lastCommittedRef.current = externalValue;
      setLocalValue(externalValue);
    }
  }, [externalValue, cancel]);

  // Unmount without blur (node switch remount, inspector close) must not
  // drop the last <debounceMs of typing.
  React.useEffect(() => () => flush(), [flush]);

  const handleLocalChange = React.useCallback(
    (next: string) => {
      setLocalValue(next);
      debouncedCommit(next);
    },
    [debouncedCommit]
  );

  const classifyMention = React.useCallback(
    (reference: string) => classifyReference(reference, outputs),
    [outputs]
  );

  const haystacks = React.useMemo(() => {
    const map = new Map<string, string>();
    for (const output of outputs) {
      for (const path of output.paths) {
        if (!path.fullReference) continue;
        map.set(
          path.fullReference,
          `${output.nodeName} ${output.nodeId} ${path.path} ${path.type}`.toLowerCase()
        );
      }
    }
    return map;
  }, [outputs]);

  const onFilter = React.useCallback(
    (options: string[], term: string) => {
      const tokens = term.toLowerCase().split(/[\s.{]+/).filter(Boolean);
      if (tokens.length === 0) return options;
      return options.filter((option) => {
        const haystack = haystacks.get(option) ?? option.toLowerCase();
        return tokens.every((token) => haystack.includes(token));
      });
    },
    [haystacks]
  );

  const insertAtCaret = React.useCallback(
    (reference: string) => {
      const input = inputElementRef.current;
      const caret = input?.selectionStart ?? localValue.length;
      const next =
        localValue.slice(0, caret) + reference + localValue.slice(caret);
      handleLocalChange(next);
      requestAnimationFrame(() => {
        if (!input) return;
        const pos = caret + reference.length;
        input.focus();
        input.setSelectionRange(pos, pos);
      });
    },
    [localValue, handleLocalChange]
  );

  const handleDrop = React.useCallback(
    (event: React.DragEvent) => {
      setIsDragOver(false);
      if (disabled) return;
      const reference =
        event.dataTransfer.getData('application/x-reference') ||
        event.dataTransfer.getData('text/plain');
      // Plain-text drops fall through to the browser's native handling.
      if (reference?.includes('{{')) {
        event.preventDefault();
        insertAtCaret(reference);
      }
    },
    [disabled, insertAtCaret]
  );

  const handleDragOver = React.useCallback(
    (event: React.DragEvent) => {
      if (disabled) return;
      const types = event.dataTransfer.types;
      if (types.includes('application/x-reference') || types.includes('text/plain')) {
        event.preventDefault();
        event.dataTransfer.dropEffect = 'copy';
        setIsDragOver(true);
      }
    },
    [disabled]
  );

  const handleDragLeave = React.useCallback((event: React.DragEvent) => {
    const related = event.relatedTarget as Node | null;
    if (!related || !event.currentTarget.contains(related)) {
      setIsDragOver(false);
    }
  }, []);

  const trimmed = localValue.trim();
  const singleReferenceProblem =
    singleReference && trimmed !== '' && !isPureReference(trimmed);
  const multiReferenceProblem =
    !singleReference &&
    warnMultiReference &&
    hasUnresolvableMultiReference(trimmed);
  const showHint = touched && (singleReferenceProblem || multiReferenceProblem);

  // With complete tokens present, the highlighter overlay owns every glyph;
  // the input keeps only the caret. One text layer — no ghosting.
  const hasTokens = scanReferenceMentions(localValue).length > 0;

  const inputClassName = cn(
    'font-mono',
    multiline ? 'text-xs' : 'h-8 text-xs',
    isComposite
      ? 'h-[146px] min-h-0 resize-none rounded-none border-0 bg-transparent px-[13px] py-[10px] shadow-none'
      : 'pr-7',
    hasTokens && 'text-transparent caret-foreground',
    // ref-drag-over exempts the control from the inspector density block's
    // !important --field-border override so the primary drag border shows.
    isDragOver && !isComposite && 'ref-drag-over border-primary/60',
    className
  );

  const sharedInputProps = {
    id: fieldId,
    placeholder,
    autoFocus: autoFocus || undefined,
    required: required || undefined,
    'aria-label': !label ? ariaLabel : undefined,
    'aria-invalid': singleReferenceProblem || undefined,
    'aria-describedby':
      [showHint ? hintId : null, description ? descriptionId : null]
        .filter(Boolean)
        .join(' ') || undefined,
    onFocus: () => {
      if (singleReference && localValue.trim() === '' && !disabled) {
        requestAnimationFrame(() => openAtCaretRef.current?.());
      }
    },
    onBlur: () => {
      setTouched(true);
      flush();
    },
    value: localValue,
  } as const;

  return (
    <div className="space-y-2">
      {label && (
        <Label htmlFor={fieldId} className="text-sm font-medium text-foreground">
          {label}
        </Label>
      )}
      <MentionRoot
        inputValue={localValue}
        onInputValueChange={handleLocalChange}
        classifyMention={classifyMention}
        onFilter={onFilter}
        disabled={disabled}
        loop
        className={cn(
          'reference-tokens relative transition-colors duration-fast',
          isComposite
            ? 'overflow-hidden rounded-[10px] border border-(--field-border) bg-(--field-bg)'
            : 'rounded-md',
          isDragOver && 'bg-primary/5',
          isDragOver && isComposite && 'border-primary/60'
        )}
        onDrop={handleDrop}
        onDragOver={handleDragOver}
        onDragEnter={handleDragOver}
        onDragLeave={handleDragLeave}
      >
        {multiline ? (
          <MentionInput asChild>
            <Textarea
              {...sharedInputProps}
              ref={(node) => {
                inputElementRef.current = node;
              }}
              rows={rows}
              className={inputClassName}
            />
          </MentionInput>
        ) : (
          <MentionInput asChild>
            <Input
              {...sharedInputProps}
              ref={(node) => {
                inputElementRef.current = node;
              }}
              className={inputClassName}
            />
          </MentionInput>
        )}
        <OpenAtCaretBridge refObject={openAtCaretRef} />
        {isComposite ? (
          <div className="flex h-10 items-center justify-end gap-3 border-t border-(--field-toolbar-border) bg-(--field-toolbar-bg) px-3">
            <InsertReferenceButton inline multiline={multiline} disabled={disabled} />
          </div>
        ) : (
          <InsertReferenceButton multiline={multiline} disabled={disabled} />
        )}
        <MentionPortal>
          {/* z-[150]: above the right panel and drawer (both z-100, isolated). */}
          <MentionContent
            className="z-[150] w-80 rounded-md border bg-popover text-popover-foreground shadow-popover"
            sideOffset={6}
            fitViewport
          >
            <ReferencePickerContent outputs={outputs} />
          </MentionContent>
        </MentionPortal>
      </MentionRoot>
      {showHint && (
        <p id={hintId} className={cn('text-xs', statusTextClass.warning)}>
          {singleReferenceProblem
            ? 'This field needs exactly one reference and nothing else — pick one with @'
            : 'Back-to-back references resolve to nothing at run time — add text before the first or after the last reference'}
        </p>
      )}
      {description && (
        <p id={descriptionId} className="text-xs text-muted-foreground">
          {description}
        </p>
      )}
    </div>
  );
}
