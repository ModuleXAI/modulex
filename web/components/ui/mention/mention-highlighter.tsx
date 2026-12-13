'use client';

// Adapted from @diceui/mention v0.8.0 (MIT © sadmann7) — https://github.com/sadmann7/diceui
// Token spans come from the root's derived mentions and carry
// data-state="valid" | "unknown" so the field can tint known vs dangling
// references differently. Style hooks: `[data-tag]` + `[data-tag][data-state]`.

import { useCallbackRef, useComposedRefs } from '@diceui/shared';
import * as React from 'react';
import { useMentionContext } from './mention-root';

const HIGHLIGHTER_NAME = 'MentionHighlighter';

type HighlighterElement = HTMLDivElement;

const defaultHighlighterStyle: React.CSSProperties = {
  position: 'absolute',
  top: 0,
  left: 0,
  right: 0,
  bottom: 0,
  color: 'transparent',
  whiteSpace: 'pre-wrap',
  wordWrap: 'break-word',
  pointerEvents: 'none',
  userSelect: 'none',
  overflow: 'hidden',
  width: '100%',
};

interface MentionHighlighterProps
  extends React.HTMLAttributes<HighlighterElement> {}

// getComputedStyle returns the SAME live object on every call, so storing it
// in state would make every later setState an Object.is no-op and freeze the
// mirrored style at its first snapshot. Copy the mirrored properties instead.
function snapshotInputStyle(style: CSSStyleDeclaration) {
  return {
    fontStyle: style.fontStyle,
    fontVariant: style.fontVariant,
    fontWeight: style.fontWeight,
    fontSize: style.fontSize,
    lineHeight: style.lineHeight,
    fontFamily: style.fontFamily,
    letterSpacing: style.letterSpacing,
    textTransform: style.textTransform,
    textIndent: style.textIndent,
    padding: style.padding,
    borderWidth: style.borderWidth,
    borderStyle: style.borderStyle,
    borderRadius: style.borderRadius,
    boxSizing: style.boxSizing,
    wordBreak: style.wordBreak,
    overflowWrap: style.overflowWrap,
  };
}

type InputStyleSnapshot = ReturnType<typeof snapshotInputStyle>;

const MentionHighlighter = React.forwardRef<
  HighlighterElement,
  MentionHighlighterProps
>((props, forwardedRef) => {
  const { style, ...highlighterProps } = props;
  const context = useMentionContext(HIGHLIGHTER_NAME);
  const highlighterRef = React.useRef<HighlighterElement>(null);
  const composedRef = useComposedRefs(forwardedRef, highlighterRef);
  const [inputStyle, setInputStyle] = React.useState<InputStyleSnapshot>();
  const onInputStyleChangeCallback = useCallbackRef(setInputStyle);

  const onInputStyleChange = React.useCallback(() => {
    const inputElement = context.inputRef.current;
    if (!inputElement) return;
    onInputStyleChangeCallback(
      snapshotInputStyle(window.getComputedStyle(inputElement))
    );
  }, [context.inputRef, onInputStyleChangeCallback]);

  const onSyncScrollAndResize = React.useCallback(() => {
    const inputElement = context.inputRef.current;
    const highlighterElement = highlighterRef.current;
    if (!inputElement || !highlighterElement) return;

    requestAnimationFrame(() => {
      highlighterElement.scrollTop = inputElement.scrollTop;
      highlighterElement.scrollLeft = inputElement.scrollLeft;
      highlighterElement.style.height = `${inputElement.offsetHeight}px`;
    });
  }, [context.inputRef]);

  React.useEffect(() => {
    const inputElement = context.inputRef.current;
    if (!inputElement) return;

    onInputStyleChange();

    function onResize() {
      onInputStyleChange();
      onSyncScrollAndResize();
    }

    const resizeObserver = new ResizeObserver(onResize);
    const mutationObserver = new MutationObserver((mutations) => {
      if (
        mutations.some(
          (m) => m.type === 'attributes' && m.attributeName === 'class'
        )
      ) {
        onResize();
      }
    });

    inputElement.addEventListener('scroll', onSyncScrollAndResize, {
      passive: true,
    });
    window.addEventListener('resize', onSyncScrollAndResize, {
      passive: true,
    });
    resizeObserver.observe(inputElement);
    mutationObserver.observe(inputElement, {
      attributes: true,
      attributeFilter: ['class'],
    });

    return () => {
      inputElement.removeEventListener('scroll', onSyncScrollAndResize);
      window.removeEventListener('resize', onSyncScrollAndResize);
      resizeObserver.disconnect();
      mutationObserver.disconnect();
    };
  }, [context.inputRef, onInputStyleChange, onSyncScrollAndResize]);

  const highlighterStyle = React.useMemo<React.CSSProperties>(() => {
    if (!inputStyle) return defaultHighlighterStyle;

    const isTextarea = context.inputRef.current?.tagName === 'TEXTAREA';

    return {
      ...defaultHighlighterStyle,
      ...inputStyle,
      textTransform:
        inputStyle.textTransform as React.CSSProperties['textTransform'],
      boxSizing: inputStyle.boxSizing as React.CSSProperties['boxSizing'],
      wordBreak: inputStyle.wordBreak as React.CSSProperties['wordBreak'],
      overflowWrap:
        inputStyle.overflowWrap as React.CSSProperties['overflowWrap'],
      borderColor: 'transparent',
      direction: context.dir,
      // Single-line <input> elements center their text vertically inside the
      // content box natively, which a block-flow div does not reproduce —
      // mirror that with flex centering, and keep `pre` so horizontal scroll
      // sync stays glyph-exact. Textareas use normal wrapped block flow.
      ...(isTextarea
        ? { whiteSpace: 'pre-wrap' as const }
        : {
            display: 'flex',
            alignItems: 'center',
            whiteSpace: 'pre' as const,
          }),
      ...style,
    };
  }, [inputStyle, style, context.dir, context.inputRef]);

  // While tokens exist the input's own text is transparent (see
  // ReferenceField) and the overlay owns ALL glyphs — plain segments paint in
  // the foreground color. A single text layer can never ghost/double.
  const segments = React.useMemo(() => {
    const value = context.inputValue;
    const nodes: React.ReactNode[] = [];
    let lastIndex = 0;

    for (const mention of context.mentions) {
      if (mention.start > lastIndex) {
        nodes.push(
          <span key={`text-${lastIndex}`} style={{ color: 'var(--foreground)' }}>
            {value.slice(lastIndex, mention.start)}
          </span>
        );
      }
      nodes.push(
        <span
          key={`mention-${mention.start}`}
          data-tag=""
          data-state={context.classifyMention?.(mention.value) ?? 'valid'}
        >
          {value.slice(mention.start, mention.end)}
        </span>
      );
      lastIndex = mention.end;
    }

    if (lastIndex < value.length) {
      nodes.push(
        <span key={`text-end-${value.length}`} style={{ color: 'var(--foreground)' }}>
          {value.slice(lastIndex)}
        </span>
      );
    }
    nodes.push(<span key="space">&nbsp;</span>);
    return nodes;
  }, [context.inputValue, context.mentions, context.classifyMention]);

  if (!inputStyle || context.mentions.length === 0) return null;

  return (
    <div
      aria-hidden="true"
      {...highlighterProps}
      ref={composedRef}
      dir={context.dir}
      style={highlighterStyle}
    >
      {segments}
    </div>
  );
});

MentionHighlighter.displayName = HIGHLIGHTER_NAME;

export { MentionHighlighter };
