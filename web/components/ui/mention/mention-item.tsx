'use client';

// Adapted from @diceui/mention v0.8.0 (MIT © sadmann7) — https://github.com/sadmann7/diceui
// Selection goes through the root's onMentionAdd (which knows the active
// trigger range) instead of re-scanning the input for the trigger character.

import {
  composeEventHandlers,
  composeRefs,
  createContext,
  DATA_ITEM_ATTR,
  Primitive,
  useId,
  useIsomorphicLayoutEffect,
} from '@diceui/shared';
import * as React from 'react';
import { type ItemData, useMentionContext } from './mention-root';

const ITEM_NAME = 'MentionItem';

type ItemElement = React.ElementRef<typeof Primitive.div>;

interface MentionItemContext extends ItemData {}

const [MentionItemProvider, useMentionItemContext] =
  createContext<MentionItemContext>(ITEM_NAME);

interface MentionItemProps
  extends React.ComponentPropsWithoutRef<typeof Primitive.div> {
  /** The canonical reference inserted on select (e.g. `{{nodeId.path}}`). */
  value: string;
  /** Human-readable label used for display; defaults to the value. */
  label?: string;
  disabled?: boolean;
}

const MentionItem = React.forwardRef<ItemElement, MentionItemProps>(
  (props, forwardedRef) => {
    const { value, label: labelProp, disabled = false, ...itemProps } = props;
    const context = useMentionContext(ITEM_NAME);
    const [itemNode, setItemNode] = React.useState<ItemElement | null>(null);
    const composedRef = composeRefs(forwardedRef, (node) => setItemNode(node));
    const id = useId();

    const label = labelProp ?? value;
    const isDisabled = disabled || context.disabled;
    const isSelected = context.mentionValues.includes(value);

    useIsomorphicLayoutEffect(() => {
      if (value === '') {
        throw new Error(`\`${ITEM_NAME}\` value cannot be an empty string`);
      }

      return context.onItemRegister({
        ref: { current: itemNode },
        value,
        label,
        disabled: isDisabled,
      });
    }, [label, value, isDisabled, itemNode, context.onItemRegister]);

    const isVisible = context.getIsItemVisible(value);

    if (!isVisible) return null;

    return (
      <MentionItemProvider label={label} value={value} disabled={isDisabled}>
        <Primitive.div
          role="option"
          id={id}
          aria-selected={isSelected}
          {...{ [DATA_ITEM_ATTR]: '' }}
          data-selected={isSelected ? '' : undefined}
          data-highlighted={
            context.highlightedItem?.ref.current?.id === id ? '' : undefined
          }
          data-disabled={isDisabled ? '' : undefined}
          {...itemProps}
          ref={composedRef}
          onClick={composeEventHandlers(itemProps.onClick, () => {
            if (isDisabled) return;
            context.onMentionAdd(value);
            context.inputRef.current?.focus();
          })}
          onPointerDown={composeEventHandlers(
            itemProps.onPointerDown,
            (event) => {
              if (isDisabled) return;

              const target = event.target;
              if (!(target instanceof HTMLElement)) return;
              if (target.hasPointerCapture(event.pointerId)) {
                target.releasePointerCapture(event.pointerId);
              }

              if (event.button === 0 && event.ctrlKey === false) {
                event.preventDefault();
              }
            }
          )}
          onPointerMove={composeEventHandlers(itemProps.onPointerMove, () => {
            if (isDisabled || !itemNode) return;
            context.onHighlightedItemChange({
              ref: { current: itemNode },
              label,
              value,
              disabled: isDisabled,
            });
          })}
        />
      </MentionItemProvider>
    );
  }
);

MentionItem.displayName = ITEM_NAME;

const Item = MentionItem;

export type { ItemElement, MentionItemProps };
export { Item, MentionItem, useMentionItemContext };
