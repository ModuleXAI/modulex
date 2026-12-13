'use client'

/**
 * Data block primitive — the inset code/output panel used inside every tool
 * card and prompt-error surface. Carries a small uppercase label, a bordered
 * monospace body, optional tone (default / error), and an optional copy
 * affordance.
 */

import { useCallback, useState } from 'react'
import { Check, Copy } from 'lucide-react'
import { cn } from '@/lib/utils'

interface ComposerDataBlockProps {
  label: string
  children: React.ReactNode
  /** Source text used by the copy affordance; falls back to children if string. */
  copyText?: string
  tone?: 'default' | 'error' | 'success'
  /** Cap max height so a long body doesn't blow up the chat. */
  maxHeightClass?: string
  className?: string
  /** Whether the data should be rendered as monospace. */
  mono?: boolean
}

export function ComposerDataBlock({
  label,
  children,
  copyText,
  tone = 'default',
  maxHeightClass = 'max-h-40',
  className,
  mono = true,
}: ComposerDataBlockProps) {
  const [copied, setCopied] = useState(false)

  const text =
    copyText ?? (typeof children === 'string' ? children : undefined)

  const onCopy = useCallback(async () => {
    if (!text) return
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1400)
    } catch {
      // Clipboard may be unavailable in non-secure contexts; ignore.
    }
  }, [text])

  return (
    <div
      className={cn('group/data-block min-w-0 max-w-full', className)}
      data-tone={tone}
    >
      <div className="flex items-center justify-between gap-2 h-4 min-w-0">
        <span
          className={cn(
            'text-2xs uppercase tracking-wider font-mono select-none',
            tone === 'error'
              ? 'text-destructive/80'
              : tone === 'success'
                ? 'text-(--status-success-1)'
                : 'text-muted-foreground'
          )}
        >
          {label}
        </span>
        {text && (
          <button
            type="button"
            onClick={onCopy}
            aria-label={copied ? 'Copied' : `Copy ${label.toLowerCase()}`}
            className={cn(
              'opacity-0 group-hover/data-block:opacity-100 focus-visible:opacity-100',
              'inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground',
              'transition-opacity'
            )}
          >
            {copied ? (
              <>
                <Check size={10} strokeWidth={2} aria-hidden="true" />
                Copied
              </>
            ) : (
              <>
                <Copy size={10} strokeWidth={1.5} aria-hidden="true" />
                Copy
              </>
            )}
          </button>
        )}
      </div>
      <pre
        className={cn(
          'mt-0.5 rounded-sm border p-1.5 text-xs',
          'whitespace-pre-wrap wrap-break-word wrap-anywhere',
          'min-w-0 max-w-full overflow-y-auto overflow-x-auto',
          mono && 'font-mono',
          maxHeightClass,
          tone === 'error'
            ? 'text-destructive border-destructive/30 bg-destructive/5'
            : tone === 'success'
              ? 'text-(--status-success-1) border-(--status-success-br) bg-(--status-success-0)'
              : 'text-foreground/90 border-(--peek-card-border) bg-(--peek-chip-bg)'
        )}
      >
        {children}
      </pre>
    </div>
  )
}
