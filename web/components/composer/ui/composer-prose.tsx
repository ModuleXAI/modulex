'use client'

/**
 * Markdown renderer for assistant prose.
 *
 * Centralizes the tailwind-typography rules so every transcript surface that
 * renders markdown picks up the same heading scale, code chrome, table grid,
 * blockquote style, etc.
 *
 * Width contract: this component is sized to fill its parent. Long inline
 * content uses `overflow-wrap: anywhere`. Wide markdown tables are wrapped
 * in a horizontal-scroll container instead of overflowing the panel. Fenced
 * code blocks scroll horizontally only when their content exceeds the panel
 * width (lines still wrap by default — `whitespace-pre-wrap`).
 */

import { memo, useRef, type ComponentPropsWithoutRef } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Check, Copy } from 'lucide-react'
import { useCopyToClipboard } from '@/lib/hooks/use-copy-to-clipboard'
import { cn } from '@/lib/utils'

type ProseTone = 'default' | 'destructive' | 'muted'

interface ComposerProseProps {
  children: string
  tone?: ProseTone
  /**
   * `compact` reduces vertical spacing — used inside tool-result cards.
   * `default` is the full transcript rhythm.
   */
  density?: 'default' | 'compact'
  className?: string
}

// Fenced code/markdown block with a Claude-style copy button. The button is
// pinned to the block's top-right and is `sticky`, so as the transcript
// scrolls it rides down the block's right edge and parks at the block's end —
// a long block can be copied without scrolling back up to its top.
function CodeBlockPre({ children, className, ...props }: ComponentPropsWithoutRef<'pre'>) {
  const preRef = useRef<HTMLPreElement>(null)
  const { isCopied, copyToClipboard } = useCopyToClipboard({ timeout: 2000 })

  return (
    <div className="relative">
      <pre ref={preRef} className={className} {...props}>
        {children}
      </pre>
      {/* Right-aligned rail spanning the block. The button is `sticky`, so it
          rides down the block's right edge as the transcript scrolls and parks
          at the block's end — a long block stays copyable at any scroll depth.
          `pointer-events-none` lets text selection pass through; the button
          re-enables its own events and `z-10` keeps it above sibling content
          so it stays clickable while stuck. */}
      <div className="pointer-events-none absolute inset-0 z-10 flex flex-col items-end">
        <button
          type="button"
          onClick={() => copyToClipboard(preRef.current?.textContent ?? '')}
          aria-label={isCopied ? 'Copied' : 'Copy'}
          className={cn(
            'pointer-events-auto sticky top-2 mr-2 mt-2 inline-flex size-6 shrink-0 items-center justify-center rounded-md',
            'border border-(--border-subtle) bg-(--bg-elevated)/90 text-muted-foreground backdrop-blur-sm transition-colors',
            'hover:bg-(--bg-elevated) hover:text-foreground focus-visible:text-foreground',
            isCopied && 'text-foreground'
          )}
        >
          {isCopied ? (
            <Check size={13} strokeWidth={1.5} aria-hidden="true" />
          ) : (
            <Copy size={13} strokeWidth={1.5} aria-hidden="true" />
          )}
        </button>
      </div>
    </div>
  )
}

// Wrap wide markdown tables in a horizontal scroll container so they never
// push the transcript wider than its viewport. The inner table preserves
// regular table layout so column widths still auto-size.
const PROSE_COMPONENTS: Components = {
  table: ({ node, ...props }) => (
    <div className="my-2.5 w-full max-w-full overflow-x-auto">
      <table {...props} />
    </div>
  ),
  pre: ({ node, ...props }) => <CodeBlockPre {...props} />,
}

export const ComposerProse = memo(function ComposerProse({
  children,
  tone = 'default',
  density = 'default',
  className,
}: ComposerProseProps) {
  return (
    <div
      data-composer-prose=""
      data-tone={tone}
      data-density={density}
      className={cn(
        // Container width contract — never wider than parent, always allow
        // shrinking inside flex/grid contexts. `overflow-x-clip` (not `hidden`)
        // contains horizontal overflow without creating a scroll container, so
        // the code blocks' sticky copy button can still track the transcript
        // scroll instead of being clamped to the message box.
        'min-w-0 max-w-full overflow-x-clip wrap-break-word wrap-anywhere',
        density === 'compact' ? 'text-[12px] leading-[17px]' : 'text-[13px] leading-[19px]',
        'prose prose-sm prose-neutral dark:prose-invert max-w-none',
        // Paragraph + headings — ~8px paragraph rhythm, 12px before new sections
        density === 'compact'
          ? 'prose-p:my-1 prose-p:leading-[17px] prose-p:break-words'
          : 'prose-p:my-1 prose-p:leading-[19px] prose-p:break-words',
        'prose-headings:mt-3 prose-headings:mb-1.5 prose-headings:font-semibold prose-headings:tracking-tight prose-headings:break-words',
        'prose-h1:text-[15px] prose-h2:text-[13.5px] prose-h3:text-[12.5px] prose-h4:text-[12px]',
        // Lists — tight rhythm
        'prose-ul:my-1 prose-ul:pl-5 prose-ol:my-1 prose-ol:pl-5 prose-li:my-0.5 prose-li:marker:text-muted-foreground/60',
        // Inline code (mono token) — plain colored mono, no chip chrome (Figma 2:3017-3042)
        'prose-code:font-mono prose-code:font-bold prose-code:text-[11px] prose-code:text-foreground',
        'prose-code:before:content-none prose-code:after:content-none prose-code:[overflow-wrap:anywhere]',
        // Fenced code — inset card, wraps long lines and scrolls if a line
        // still doesn't fit (e.g. unbreakable JSON dumps).
        'prose-pre:my-2 prose-pre:px-3 prose-pre:py-2.5 prose-pre:rounded-md prose-pre:bg-[var(--bg-elevated)] prose-pre:border prose-pre:border-[var(--border-subtle)]',
        'prose-pre:text-[11px] prose-pre:leading-[1.5] prose-pre:font-mono prose-pre:max-w-full prose-pre:overflow-x-auto prose-pre:whitespace-pre-wrap [&_pre]:wrap-anywhere',
        // Links — wrap aggressively so URLs never push the layout
        'prose-a:text-primary prose-a:no-underline hover:prose-a:underline prose-a:[overflow-wrap:anywhere]',
        // Blockquotes
        'prose-blockquote:border-l-2 prose-blockquote:border-[var(--border-default)] prose-blockquote:pl-3 prose-blockquote:my-2 prose-blockquote:italic prose-blockquote:text-muted-foreground',
        'prose-strong:font-bold prose-em:italic',
        // Tables — styled inside the wrapper added via `components` below.
        '[&_table]:w-full [&_table]:text-[11px] [&_table]:border [&_table]:border-(--border-subtle) [&_table]:rounded-md [&_table]:border-collapse',
        '[&_thead]:bg-(--bg-elevated) [&_thead]:border-b [&_thead]:border-(--border-subtle)',
        '[&_th]:px-2 [&_th]:py-1.5 [&_th]:font-medium [&_th]:text-left [&_th]:text-foreground [&_th]:align-top',
        '[&_td]:px-2 [&_td]:py-1.5 [&_td]:border-t [&_td]:border-(--border-subtle) [&_td]:align-top [&_td]:wrap-anywhere',
        // Horizontal rule
        'prose-hr:my-3 prose-hr:border-[var(--border-subtle)]',
        '**:max-w-full',
        // Tone variants
        tone === 'destructive' && 'text-destructive',
        tone === 'muted' && 'text-muted-foreground',
        className
      )}
    >
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={PROSE_COMPONENTS}>
        {children}
      </ReactMarkdown>
    </div>
  )
})

export default ComposerProse
