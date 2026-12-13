'use client';

// Adapted from @diceui/mention v0.8.0 (MIT © sadmann7) — https://github.com/sadmann7/diceui
// Specialized for the workflow reference grammar: selecting an item inserts the
// canonical `{{nodeId.path}}` token verbatim, and mention spans are DERIVED from
// the input text via scanReferenceMentions instead of tracked as parallel state,
// so collaboration echoes / programmatic writes / reloads can never desync them.

import {
  type CollectionItem,
  composeRefs,
  createContext,
  type Direction,
  type HighlightingDirection,
  Primitive,
  useCollection,
  useControllableState,
  useDirection,
  useFilterStore,
  useId,
  useListHighlighting,
} from '@diceui/shared';
import type { VirtualElement } from '@floating-ui/react';
import * as React from 'react';
import {
  type MentionTokenState,
  type ReferenceMention,
  scanReferenceMentions,
  setSpreadReference,
  type TriggerMatch,
} from '@/lib/workflow/reference-mentions';
import type { ContentElement } from './mention-content';
import type { InputElement } from './mention-input';
import type { ItemElement } from './mention-item';

function getDataState(open: boolean) {
  return open ? 'open' : 'closed';
}

const ROOT_NAME = 'MentionRoot';

type RootElement = React.ElementRef<typeof Primitive.div>;

interface ItemData {
  label: string;
  value: string;
  disabled: boolean;
}

interface ActiveTrigger extends Omit<TriggerMatch, 'kind'> {
  /**
   * `programmatic` = opened via the @ button at the caret;
   * `replace` = opened by clicking an existing token — `index`/`length`
   * span the token, and selection replaces it wholesale.
   */
  kind: TriggerMatch['kind'] | 'programmatic' | 'replace';
}

interface MentionContextValue {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  inputValue: string;
  onInputValueChange: (value: string) => void;
  mentions: ReferenceMention[];
  mentionValues: string[];
  classifyMention?: (reference: string) => MentionTokenState;
  activeTrigger: ActiveTrigger | null;
  onActiveTriggerChange: (trigger: ActiveTrigger | null) => void;
  virtualAnchor: VirtualElement | null;
  onVirtualAnchorChange: (element: VirtualElement | null) => void;
  getEnabledItems: () => CollectionItem<ItemElement, ItemData>[];
  onItemRegister: (item: CollectionItem<ItemElement, ItemData>) => void;
  filterStore: {
    search: string;
    itemCount: number;
    items: Map<string, number>;
  };
  onItemsFilter: () => void;
  getIsItemVisible: (value: string) => boolean;
  highlightedItem: CollectionItem<ItemElement, ItemData> | null;
  onHighlightedItemChange: (
    item: CollectionItem<ItemElement, ItemData> | null
  ) => void;
  onHighlightMove: (direction: HighlightingDirection) => void;
  onMentionAdd: (value: string) => void;
  onMenuClose: () => void;
  openAtCaretRef: React.RefObject<(() => void) | null>;
  openAtCaret: () => void;
  /** Item value to highlight when the menu opens (token click-to-replace). */
  pendingHighlightRef: React.MutableRefObject<string | null>;
  dir: Direction;
  disabled: boolean;
  loop: boolean;
  modal: boolean;
  readonly: boolean;
  inputRef: React.RefObject<InputElement | null>;
  listRef: React.RefObject<ContentElement | null>;
  inputId: string;
  labelId: string;
  listId: string;
}

const [MentionProvider, useMentionContext] =
  createContext<MentionContextValue>(ROOT_NAME);

interface MentionRootProps
  extends Omit<
    React.ComponentPropsWithoutRef<typeof Primitive.div>,
    'value' | 'defaultValue'
  > {
  /** Whether the mention menu is open. */
  open?: boolean;
  defaultOpen?: boolean;
  onOpenChange?: (open: boolean) => void;
  /** The current input text (the canonical template string). */
  inputValue?: string;
  onInputValueChange?: (value: string) => void;
  /** Classify a `{{...}}` token for highlight styling. */
  classifyMention?: (reference: string) => MentionTokenState;
  /** Map item values to a searchable haystack for filtering. */
  onFilter?: (options: string[], term: string) => string[];
  exactMatch?: boolean;
  loop?: boolean;
  modal?: boolean;
  readonly?: boolean;
  dir?: Direction;
  disabled?: boolean;
}

const MentionRoot = React.forwardRef<RootElement, MentionRootProps>(
  (props, forwardedRef) => {
    const {
      children,
      open: openProp,
      defaultOpen = false,
      onOpenChange: onOpenChangeProp,
      inputValue: inputValueProp,
      onInputValueChange,
      classifyMention,
      onFilter,
      exactMatch = false,
      loop = false,
      modal = false,
      readonly = false,
      dir: dirProp,
      disabled = false,
      ...rootProps
    } = props;

    const listRef = React.useRef<ContentElement | null>(null);
    const inputRef = React.useRef<InputElement | null>(null);
    const openAtCaretRef = React.useRef<(() => void) | null>(null);
    const pendingHighlightRef = React.useRef<string | null>(null);

    const inputId = useId();
    const labelId = useId();
    const listId = useId();

    const { collectionRef, itemMap, getItems, onItemRegister } = useCollection<
      ItemElement,
      ItemData
    >();
    const composedRef = composeRefs(forwardedRef, collectionRef);

    const dir = useDirection(dirProp);
    const [open = false, setOpen] = useControllableState({
      prop: openProp,
      defaultProp: defaultOpen,
      onChange: onOpenChangeProp,
    });
    const [inputValue = '', setInputValue] = useControllableState({
      prop: inputValueProp,
      defaultProp: '',
      onChange: onInputValueChange,
    });
    const [activeTrigger, setActiveTrigger] =
      React.useState<ActiveTrigger | null>(null);
    const [virtualAnchor, setVirtualAnchor] =
      React.useState<VirtualElement | null>(null);
    const [highlightedItem, setHighlightedItem] = React.useState<CollectionItem<
      ItemElement,
      ItemData
    > | null>(null);

    const mentions = React.useMemo(
      () => scanReferenceMentions(inputValue),
      [inputValue]
    );
    // Plain forms — spread tokens ({{...ref}}) count as the same selection.
    const mentionValues = React.useMemo(
      () => mentions.map((m) => setSpreadReference(m.value, false)),
      [mentions]
    );

    const { filterStore, onItemsFilter, getIsItemVisible } = useFilterStore({
      itemMap,
      onFilter,
      exactMatch,
      onCallback: (itemCount) => {
        if (itemCount === 0) {
          setOpen(false);
          setHighlightedItem(null);
          setVirtualAnchor(null);
          // Sticky triggers (programmatic/replace) must die with the close,
          // or any later caret movement past their index re-arms the menu.
          setActiveTrigger(null);
        }
      },
    });

    const getEnabledItems = React.useCallback(() => {
      return getItems().filter((item) => !item.disabled);
    }, [getItems]);

    const onOpenChange = React.useCallback(
      (nextOpen: boolean) => {
        if (nextOpen && filterStore.search && filterStore.itemCount === 0) {
          return;
        }
        setOpen(nextOpen);
        if (nextOpen) {
          requestAnimationFrame(() => {
            const items = getEnabledItems().filter((item) =>
              getIsItemVisible(item.value)
            );
            const pending = pendingHighlightRef.current;
            pendingHighlightRef.current = null;
            const target =
              (pending && items.find((item) => item.value === pending)) ||
              items[0] ||
              null;
            setHighlightedItem(target);
            if (pending && target?.ref.current) {
              target.ref.current.scrollIntoView({ block: 'nearest' });
            }
          });
        } else {
          setHighlightedItem(null);
          setVirtualAnchor(null);
        }
      },
      [setOpen, getEnabledItems, getIsItemVisible, filterStore]
    );

    const onMenuClose = React.useCallback(() => {
      onOpenChange(false);
      setActiveTrigger(null);
      filterStore.search = '';
    }, [onOpenChange, filterStore]);

    // A replace trigger trusts its stored token span. External text writes
    // (collaboration echoes, programmatic rewrites) can shift it — when no
    // mention occupies exactly that span anymore, the menu must die rather
    // than replace the wrong range.
    React.useEffect(() => {
      if (activeTrigger?.kind !== 'replace') return;
      const intact = mentions.some(
        (m) =>
          m.start === activeTrigger.index &&
          m.end === activeTrigger.index + activeTrigger.length
      );
      if (!intact) onMenuClose();
    }, [mentions, activeTrigger, onMenuClose]);

    const { onHighlightMove } = useListHighlighting({
      highlightedItem,
      onHighlightedItemChange: setHighlightedItem,
      getItems: React.useCallback(() => {
        return getItems().filter(
          (item) => !item.disabled && getIsItemVisible(item.value)
        );
      }, [getItems, getIsItemVisible]),
      getIsItemSelected: (item) => mentionValues.includes(item.value),
      loop,
    });

    const onMentionAdd = React.useCallback(
      (payloadValue: string) => {
        const input = inputRef.current;
        const trig = activeTrigger;
        if (!input || !trig) return;

        const caret = input.selectionStart ?? trig.index + trig.length;
        const before = input.value.slice(0, trig.index);
        let after = input.value.slice(Math.max(caret, trig.index));
        // Typing `{{` directly before an orphaned `}}` would otherwise yield
        // `{{ref}}}}` after insertion.
        if (trig.kind === 'braces' && after.startsWith('}}')) {
          after = after.slice(2);
        }

        // Replacing a spread token keeps its spread form.
        let payload = payloadValue;
        if (
          trig.kind === 'replace' &&
          input.value.slice(trig.index, trig.index + trig.length).startsWith('{{...')
        ) {
          payload = setSpreadReference(payloadValue, true);
        }

        const newValue = `${before}${payload}${after}`;
        input.value = newValue;
        setInputValue(newValue);

        const newCaret = trig.index + payload.length;
        input.setSelectionRange(newCaret, newCaret);

        setOpen(false);
        setHighlightedItem(null);
        setActiveTrigger(null);
        setVirtualAnchor(null);
        filterStore.search = '';
      },
      [activeTrigger, setInputValue, setOpen, filterStore]
    );

    const openAtCaret = React.useCallback(() => {
      openAtCaretRef.current?.();
    }, []);

    return (
      <MentionProvider
        open={open}
        onOpenChange={onOpenChange}
        inputValue={inputValue}
        onInputValueChange={setInputValue}
        mentions={mentions}
        mentionValues={mentionValues}
        classifyMention={classifyMention}
        activeTrigger={activeTrigger}
        onActiveTriggerChange={setActiveTrigger}
        virtualAnchor={virtualAnchor}
        onVirtualAnchorChange={setVirtualAnchor}
        getEnabledItems={getEnabledItems}
        onItemRegister={onItemRegister}
        filterStore={filterStore}
        onItemsFilter={onItemsFilter}
        getIsItemVisible={getIsItemVisible}
        highlightedItem={highlightedItem}
        onHighlightedItemChange={setHighlightedItem}
        onHighlightMove={onHighlightMove}
        onMentionAdd={onMentionAdd}
        onMenuClose={onMenuClose}
        openAtCaretRef={openAtCaretRef}
        openAtCaret={openAtCaret}
        pendingHighlightRef={pendingHighlightRef}
        dir={dir}
        disabled={disabled}
        loop={loop}
        modal={modal}
        readonly={readonly}
        inputRef={inputRef}
        listRef={listRef}
        inputId={inputId}
        labelId={labelId}
        listId={listId}
      >
        <Primitive.div ref={composedRef} {...rootProps}>
          {children}
        </Primitive.div>
      </MentionProvider>
    );
  }
);

MentionRoot.displayName = ROOT_NAME;

const Root = MentionRoot;

export type { ActiveTrigger, ItemData, MentionRootProps };
export { getDataState, MentionRoot, Root, useMentionContext };
