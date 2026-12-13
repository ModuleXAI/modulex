'use client';

// Adapted from @diceui/mention v0.8.0 (MIT © sadmann7) — https://github.com/sadmann7/diceui

import {
  type Align,
  type AnchorPositionerProps,
  createContext,
  type PointerDownOutsideEvent,
  Presence,
  Primitive,
  type Side,
  useAnchorPositioner,
  useComposedRefs,
  useDismiss,
  useScrollLock,
} from '@diceui/shared';
import { FloatingFocusManager } from '@floating-ui/react';
import * as React from 'react';
import { getDataState, useMentionContext } from './mention-root';

const CONTENT_NAME = 'MentionContent';

type ContentElement = React.ElementRef<typeof Primitive.div>;

interface MentionContentContextValue {
  side: Side;
  align: Align;
  onArrowChange: (arrow: HTMLElement | null) => void;
  arrowStyles: React.CSSProperties;
  arrowDisplaced: boolean;
  forceMount: boolean;
}

const [MentionContentProvider, useMentionContentContext] =
  createContext<MentionContentContextValue>(CONTENT_NAME);

interface MentionContentProps
  extends AnchorPositionerProps,
    React.ComponentPropsWithoutRef<typeof Primitive.div> {
  onEscapeKeyDown?: (event: KeyboardEvent) => void;
  onPointerDownOutside?: (event: PointerDownOutsideEvent) => void;
}

/**
 * Whether any mention menu is currently open. Dialog/drawer hosts use this in
 * `onEscapeKeyDown` to keep Escape scoped to the menu: Radix dismisses on a
 * document capture-phase listener, which fires before the input's own bubble
 * handler can preventDefault.
 */
function isMentionMenuOpen() {
  return (
    typeof document !== 'undefined' &&
    document.querySelector('[data-mention-menu][data-state="open"]') !== null
  );
}

const MentionContent = React.forwardRef<ContentElement, MentionContentProps>(
  (props, forwardedRef) => {
    const {
      side = 'bottom',
      sideOffset = 4,
      align = 'start',
      alignOffset = 0,
      arrowPadding = 0,
      collisionBoundary,
      collisionPadding,
      sticky = 'partial',
      strategy = 'absolute',
      avoidCollisions = true,
      fitViewport = false,
      forceMount = false,
      hideWhenDetached = false,
      trackAnchor = true,
      onEscapeKeyDown,
      onPointerDownOutside,
      style,
      ...contentProps
    } = props;

    const context = useMentionContext(CONTENT_NAME);

    const rtlAwareAlign = React.useMemo(() => {
      if (context.dir !== 'rtl') return align;
      return align === 'start' ? 'end' : align === 'end' ? 'start' : align;
    }, [align, context.dir]);

    const positionerContext = useAnchorPositioner({
      open: context.open,
      onOpenChange: context.onOpenChange,
      anchorRef: context.virtualAnchor,
      side,
      sideOffset,
      align: rtlAwareAlign,
      alignOffset,
      arrowPadding,
      collisionBoundary,
      collisionPadding,
      sticky,
      strategy,
      avoidCollisions,
      disableArrow: true,
      fitViewport,
      hideWhenDetached,
      trackAnchor,
    });

    const composedRef = useComposedRefs(
      forwardedRef,
      (node) => positionerContext.refs.setFloating(node),
      context.listRef
    );
    const composedStyle = React.useMemo<React.CSSProperties>(() => {
      return {
        ...style,
        ...positionerContext.floatingStyles,
        ...(!context.open && forceMount ? { visibility: 'hidden' } : {}),
      };
    }, [style, positionerContext.floatingStyles, forceMount, context.open]);

    useDismiss({
      enabled: context.open,
      // Full close (clears the active trigger) — a plain onOpenChange(false)
      // would leave a stale programmatic trigger that re-arms on next focus.
      onDismiss: () => context.onMenuClose(),
      refs: [context.listRef, context.inputRef],
      onFocusOutside: (event) => event.preventDefault(),
      onEscapeKeyDown,
      onPointerDownOutside,
      disableOutsidePointerEvents: context.open && context.modal,
      preventScrollDismiss: context.open,
    });

    useScrollLock({
      referenceElement: context.inputRef.current,
      enabled: context.open && context.modal,
    });

    return (
      <MentionContentProvider
        side={side}
        align={rtlAwareAlign}
        arrowStyles={positionerContext.arrowStyles}
        arrowDisplaced={positionerContext.arrowDisplaced}
        onArrowChange={positionerContext.onArrowChange}
        forceMount={forceMount}
      >
        <FloatingFocusManager
          context={positionerContext.context}
          modal={false}
          initialFocus={context.inputRef}
          returnFocus={false}
          disabled={!context.open}
          visuallyHiddenDismiss
        >
          <Presence present={forceMount || context.open}>
            <Primitive.div
              ref={composedRef}
              role="listbox"
              id={context.listId}
              aria-orientation="vertical"
              data-mention-menu=""
              data-state={getDataState(context.open)}
              dir={context.dir}
              {...positionerContext.getFloatingProps(contentProps)}
              style={composedStyle}
            />
          </Presence>
        </FloatingFocusManager>
      </MentionContentProvider>
    );
  }
);

MentionContent.displayName = CONTENT_NAME;

const Content = MentionContent;

export type { ContentElement, MentionContentProps };
export { Content, isMentionMenuOpen, MentionContent, useMentionContentContext };
