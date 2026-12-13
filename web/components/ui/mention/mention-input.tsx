'use client';

// Adapted from @diceui/mention v0.8.0 (MIT © sadmann7) — https://github.com/sadmann7/diceui
// Caret-anchor math is kept verbatim; trigger detection is rewritten around the
// `{{` / `@` workflow grammar, and the stateful mention-offset bookkeeping is
// gone (spans derive from the text in the root). Tokens are atomic: Backspace/
// Delete at a boundary (or inside) removes the whole token, plain arrows skip
// over it, and clicking inside opens the picker in replace mode instead of
// placing the caret mid-token. Only explicit shift-selection or word-jump
// chords can still reach inside (deliberate power-user escape hatch).

import {
  composeEventHandlers,
  Primitive,
  useComposedRefs,
} from '@diceui/shared';
import * as React from 'react';
import {
  findMentionAt,
  findTriggerMatch,
  setSpreadReference,
} from '@/lib/workflow/reference-mentions';
import { MentionHighlighter } from './mention-highlighter';
import { useMentionContext } from './mention-root';

const INPUT_NAME = 'MentionInput';

type InputElement = React.ElementRef<typeof Primitive.input>;

interface MentionInputProps
  extends React.ComponentPropsWithoutRef<typeof Primitive.input> {}

const MentionInput = React.forwardRef<InputElement, MentionInputProps>(
  (props, forwardedRef) => {
    const context = useMentionContext(INPUT_NAME);
    const composedRef = useComposedRefs(forwardedRef, context.inputRef);
    // Escape dismissal is sticky for the trigger it closed: caret movement
    // alone must not reopen the menu; typing (query change) re-engages it.
    const dismissedTriggerRef = React.useRef<{
      kind: string;
      index: number;
      query: string;
    } | null>(null);

    const getTextWidth = React.useCallback(
      (text: string, input: InputElement) => {
        const style = window.getComputedStyle(input);
        const measureSpan = document.createElement('span');
        measureSpan.style.cssText = `
        position: absolute;
        visibility: hidden;
        white-space: pre;
        font: ${style.font};
        letter-spacing: ${style.letterSpacing};
        text-transform: ${style.textTransform};
      `;
        measureSpan.textContent = text;
        document.body.appendChild(measureSpan);
        const width = measureSpan.offsetWidth;
        document.body.removeChild(measureSpan);
        return width;
      },
      []
    );

    const getLineHeight = React.useCallback((input: InputElement) => {
      const style = window.getComputedStyle(input);
      const parsed = Number.parseInt(style.lineHeight, 10);
      return Number.isNaN(parsed) ? input.offsetHeight : parsed;
    }, []);

    const calculatePosition = React.useCallback(
      (input: InputElement, cursorPosition: number) => {
        const rect = input.getBoundingClientRect();
        const textBeforeCursor = input.value.slice(0, cursorPosition);
        const lines = textBeforeCursor.split('\n');
        const currentLine = lines.length - 1;
        const currentLineText = lines[currentLine] ?? '';
        const textWidth = getTextWidth(currentLineText, input);

        const style = window.getComputedStyle(input);
        const lineHeight = getLineHeight(input);
        const paddingLeft = Number.parseFloat(
          style.getPropertyValue('padding-left') ?? '0'
        );
        const paddingRight = Number.parseFloat(
          style.getPropertyValue('padding-right') ?? '0'
        );
        const paddingTop = Number.parseFloat(
          style.getPropertyValue('padding-top') ?? '0'
        );

        const containerWidth = input.clientWidth - paddingLeft - paddingRight;
        const wrappedLines =
          containerWidth > 0 ? Math.floor(textWidth / containerWidth) : 0;
        const totalLines = currentLine + wrappedLines;

        const scrollTop = input.scrollTop;
        const scrollLeft = input.scrollLeft;

        const effectiveTextWidth =
          containerWidth > 0 ? textWidth % containerWidth : textWidth;
        const isRTL = context.dir === 'rtl';
        const x = isRTL
          ? Math.min(
              rect.right - paddingRight - effectiveTextWidth + scrollLeft,
              rect.right - 10
            )
          : Math.min(
              rect.left + paddingLeft + effectiveTextWidth - scrollLeft,
              rect.right - 10
            );

        const y = rect.top + paddingTop + (totalLines * lineHeight - scrollTop);

        return {
          width: 0,
          height: lineHeight,
          x,
          y,
          top: y,
          right: x,
          bottom: y + lineHeight,
          left: x,
          toJSON() {
            return this;
          },
        } satisfies DOMRect;
      },
      [getTextWidth, getLineHeight, context.dir]
    );

    const createVirtualElement = React.useCallback(
      (element: InputElement, cursorPosition: number) => {
        const virtualElement = {
          getBoundingClientRect() {
            return calculatePosition(element, cursorPosition);
          },
          getClientRects() {
            const rect = this.getBoundingClientRect();
            const rects = [rect];
            Object.defineProperty(rects, 'item', {
              value: function (index: number) {
                return this[index];
              },
            });
            return rects;
          },
        };

        context.onVirtualAnchorChange(virtualElement);
      },
      [context.onVirtualAnchorChange, calculatePosition]
    );

    const onMentionUpdate = React.useCallback(
      (element: InputElement) => {
        if (context.disabled || context.readonly) return false;

        const caret = element.selectionStart;
        if (caret === null) return false;
        const text = element.value;

        // Programmatic (@ button) and replace (token click) triggers are
        // sticky: their start is fixed, the query is whatever the user types
        // after it (after the token, for replace).
        const sticky =
          context.activeTrigger?.kind === 'programmatic' ||
          context.activeTrigger?.kind === 'replace'
            ? context.activeTrigger
            : null;
        if (sticky && caret >= sticky.index + sticky.length) {
          const query = text.slice(sticky.index + sticky.length, caret);
          if (!/[\n{}]/.test(query)) {
            // The select event queued by our own setSelectionRange would
            // otherwise re-open and schedule a second highlight pass that
            // clobbers the click-to-replace preselect with items[0].
            if (context.open && query === sticky.query) return true;
            createVirtualElement(element, sticky.index);
            context.onActiveTriggerChange({ ...sticky, query });
            context.filterStore.search = query;
            context.onItemsFilter();
            context.onOpenChange(true);
            return true;
          }
        }

        const match = findTriggerMatch(text, caret, context.mentions);
        if (match) {
          const dismissed = dismissedTriggerRef.current;
          if (
            dismissed &&
            dismissed.kind === match.kind &&
            dismissed.index === match.index &&
            dismissed.query === match.query
          ) {
            return false;
          }
          dismissedTriggerRef.current = null;
          createVirtualElement(element, match.index);
          context.onActiveTriggerChange(match);
          // Filter BEFORE opening: onOpenChange refuses to open while the
          // previous pass left a non-empty search with zero matches.
          context.filterStore.search = match.query;
          context.onItemsFilter();
          context.onOpenChange(true);
          return true;
        }
        dismissedTriggerRef.current = null;

        if (context.open) {
          context.onMenuClose();
        } else if (context.activeTrigger) {
          context.onActiveTriggerChange(null);
        }
        return false;
      },
      [
        context.open,
        context.onOpenChange,
        context.onMenuClose,
        context.mentions,
        context.activeTrigger,
        context.onActiveTriggerChange,
        context.filterStore,
        context.onItemsFilter,
        context.disabled,
        context.readonly,
        createVirtualElement,
      ]
    );

    const onChange = React.useCallback(
      (event: React.ChangeEvent<InputElement>) => {
        if (context.disabled || context.readonly) return;
        const input = event.target;
        context.onInputValueChange(input.value);
        onMentionUpdate(input);
      },
      [
        context.onInputValueChange,
        context.disabled,
        context.readonly,
        onMentionUpdate,
      ]
    );

    // Clicking inside a token never leaves the caret mid-token: the caret
    // snaps to the token's end and the picker opens in replace mode with the
    // clicked reference highlighted. Selecting an item swaps the whole token.
    const openReplaceForMention = React.useCallback(
      (
        input: InputElement,
        mention: { value: string; start: number; end: number }
      ) => {
        input.setSelectionRange(mention.end, mention.end);
        context.pendingHighlightRef.current = setSpreadReference(
          mention.value,
          false
        );
        createVirtualElement(input, mention.start);
        context.onActiveTriggerChange({
          kind: 'replace',
          index: mention.start,
          length: mention.end - mention.start,
          query: '',
        });
        context.filterStore.search = '';
        context.onItemsFilter();
        context.onOpenChange(true);
      },
      [
        context.pendingHighlightRef,
        context.onActiveTriggerChange,
        context.filterStore,
        context.onItemsFilter,
        context.onOpenChange,
        createVirtualElement,
      ]
    );

    const onClick = React.useCallback(
      (event: React.MouseEvent<InputElement>) => {
        const input = event.currentTarget;
        const caret = input.selectionStart;
        const selectionEnd = input.selectionEnd ?? caret;
        const collapsed = caret !== null && caret === selectionEnd;

        // A sticky trigger is bounded by its token + typed query: clicking
        // past that span must not keep a destructive replace range armed.
        const trig = context.activeTrigger;
        if (
          collapsed &&
          trig &&
          (trig.kind === 'replace' || trig.kind === 'programmatic') &&
          caret > trig.index + trig.length + trig.query.length
        ) {
          context.onMenuClose();
        }

        if (collapsed && !context.disabled && !context.readonly) {
          const inside = findMentionAt(context.mentions, caret);
          if (inside) {
            openReplaceForMention(input, inside);
            return;
          }
        }
        onMentionUpdate(input);
      },
      [
        context.disabled,
        context.readonly,
        context.mentions,
        context.activeTrigger,
        context.onMenuClose,
        openReplaceForMention,
        onMentionUpdate,
      ]
    );

    const onFocus = React.useCallback(
      (event: React.FocusEvent<InputElement>) => {
        onMentionUpdate(event.currentTarget);
      },
      [onMentionUpdate]
    );

    const onSelect = React.useCallback(() => {
      if (context.disabled || context.readonly) return;
      const inputElement = context.inputRef.current;
      if (!inputElement) return;
      onMentionUpdate(inputElement);
    }, [context.disabled, context.readonly, context.inputRef, onMentionUpdate]);

    const removeRange = React.useCallback(
      (input: InputElement, start: number, end: number) => {
        const newValue = input.value.slice(0, start) + input.value.slice(end);
        input.value = newValue;
        context.onInputValueChange(newValue);
        input.setSelectionRange(start, start);
      },
      [context.onInputValueChange]
    );

    const onKeyDown = React.useCallback(
      (event: React.KeyboardEvent<InputElement>) => {
        const input = event.currentTarget;
        const caret = input.selectionStart ?? 0;
        const selectionEnd = input.selectionEnd ?? caret;
        const hasSelection = caret !== selectionEnd;

        // Skip over whole tokens with plain arrows (shift-selection untouched).
        if (
          (event.key === 'ArrowLeft' || event.key === 'ArrowRight') &&
          !hasSelection &&
          !event.shiftKey &&
          !event.metaKey &&
          !event.ctrlKey &&
          !event.altKey
        ) {
          const isLeft = event.key === 'ArrowLeft';
          const adjacent = context.mentions.find((m) =>
            isLeft ? caret === m.end : caret === m.start
          );
          if (adjacent) {
            event.preventDefault();
            const pos = isLeft ? adjacent.start : adjacent.end;
            input.setSelectionRange(pos, pos);
            return;
          }
        }

        // Atomic token deletion: a token is all-or-nothing. Backspace at the
        // end (or anywhere inside), and Delete at the start (or inside),
        // remove the whole token — also while the picker is open (caret at a
        // boundary means the token itself is being deleted, not a search
        // query character). Modifier chords (Cmd/Ctrl/Alt = delete word/line)
        // keep native behavior; tokens re-derive from whatever remains.
        const hasDeleteModifier = event.metaKey || event.ctrlKey || event.altKey;
        if (
          (event.key === 'Backspace' || event.key === 'Delete') &&
          !hasSelection &&
          !hasDeleteModifier &&
          !context.disabled &&
          !context.readonly
        ) {
          const target =
            event.key === 'Backspace'
              ? context.mentions.find(
                  (m) => m.end === caret || (caret > m.start && caret < m.end)
                )
              : context.mentions.find(
                  (m) => m.start === caret || (caret > m.start && caret < m.end)
                );
          if (target) {
            event.preventDefault();
            removeRange(input, target.start, target.end);
            // Close only a menu whose trigger span is invalidated by the
            // removal — a normal @ menu before the token survives.
            const trig = context.activeTrigger;
            if (
              context.open &&
              trig &&
              trig.index + trig.length > target.start
            ) {
              context.onMenuClose();
            }
            return;
          }
        }

        if (!context.open) return;

        // Home/End deliberately excluded: per the APG combobox pattern they
        // keep moving the text caret; only arrows drive the listbox.
        const isNavigationKey = ['ArrowDown', 'ArrowUp', 'Enter', 'Escape', 'Tab'].includes(
          event.key
        );

        if (isNavigationKey && event.key !== 'Tab') {
          event.preventDefault();
        }

        function onItemSelect() {
          if (context.disabled || context.readonly || !context.highlightedItem)
            return;
          const value = context.highlightedItem.value;
          if (!value) return;
          context.onMentionAdd(value);
        }

        switch (event.key) {
          case 'Enter': {
            if (!context.highlightedItem) {
              context.onMenuClose();
              return;
            }
            onItemSelect();
            break;
          }
          case 'Tab': {
            if (context.modal) {
              event.preventDefault();
              onItemSelect();
              return;
            }
            context.onMenuClose();
            break;
          }
          case 'ArrowDown': {
            if (context.readonly) return;
            context.onHighlightMove(context.highlightedItem ? 'next' : 'first');
            break;
          }
          case 'ArrowUp': {
            if (context.readonly) return;
            context.onHighlightMove(context.highlightedItem ? 'prev' : 'last');
            break;
          }
          case 'Escape': {
            const trig = context.activeTrigger;
            if (trig) {
              dismissedTriggerRef.current = {
                kind: trig.kind,
                index: trig.index,
                query: trig.query,
              };
            }
            context.onMenuClose();
            break;
          }
        }
      },
      [
        context.open,
        context.mentions,
        context.highlightedItem,
        context.onHighlightMove,
        context.onMentionAdd,
        context.onMenuClose,
        context.activeTrigger,
        context.disabled,
        context.readonly,
        context.modal,
        removeRange,
      ]
    );

    React.useEffect(() => {
      context.openAtCaretRef.current = () => {
        const input = context.inputRef.current;
        if (!input || context.disabled || context.readonly) return;
        input.focus();
        const caret = input.selectionStart ?? input.value.length;
        createVirtualElement(input, caret);
        context.onActiveTriggerChange({
          kind: 'programmatic',
          index: caret,
          length: 0,
          query: '',
        });
        context.filterStore.search = '';
        context.onItemsFilter();
        context.onOpenChange(true);
      };
      return () => {
        context.openAtCaretRef.current = null;
      };
    }, [
      context.openAtCaretRef,
      context.inputRef,
      context.disabled,
      context.readonly,
      context.onActiveTriggerChange,
      context.onOpenChange,
      context.filterStore,
      context.onItemsFilter,
      createVirtualElement,
    ]);

    return (
      <div style={{ position: 'relative' }}>
        <MentionHighlighter />
        <Primitive.input
          role="combobox"
          id={context.inputId}
          autoComplete="off"
          aria-expanded={context.open}
          aria-controls={context.listId}
          aria-autocomplete="list"
          aria-activedescendant={context.highlightedItem?.ref.current?.id}
          aria-disabled={context.disabled}
          aria-readonly={context.readonly}
          disabled={context.disabled}
          readOnly={context.readonly}
          dir={context.dir}
          {...props}
          ref={composedRef}
          onChange={composeEventHandlers(props.onChange, onChange)}
          onClick={composeEventHandlers(props.onClick, onClick)}
          onFocus={composeEventHandlers(props.onFocus, onFocus)}
          onKeyDown={composeEventHandlers(props.onKeyDown, onKeyDown)}
          onSelect={composeEventHandlers(props.onSelect, onSelect)}
        />
      </div>
    );
  }
);

MentionInput.displayName = INPUT_NAME;

const Input = MentionInput;

export type { InputElement, MentionInputProps };
export { Input, MentionInput };
