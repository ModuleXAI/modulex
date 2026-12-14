// Modified for the self-hosted version of ModuleX.
'use client'

/**
 * Card-style composer surface.
 *
 * Renders the bordered "composer chrome" with three named slots:
 *   - `chips`: top row, model selector / context chips
 *   - `field`: the textarea (transparent, no border)
 *   - `actions`: bottom row with helpers (left) and send/stop (right)
 *
 * Provides one source of truth for the composer's outer card so the running /
 * focused / disabled state coloring stays consistent.
 */

import { forwardRef, type ReactNode } from 'react'
import { cn } from '@/lib/utils'
import { AttachmentDropOverlay } from '../attachments/drop-overlay'

interface ComposerSurfaceProps {
  /** Attachment strip: full-bleed row above the field. */
  attachments?: ReactNode
  chips?: ReactNode
  field: ReactNode
  actions: ReactNode
  /** Helper line above the surface (e.g. HITL "Reply to question above"). */
  helper?: ReactNode
  state?: 'idle' | 'focus' | 'running' | 'awaiting' | 'disabled'
  /**
   * Card chrome variant — both wear the shared chat styles
   * (fill-3 surface, rounded-16, inset hairline fill-3 → fill-1 on focus).
   * `docked` (assistant chat) sits on the opaque tier-3 screen, so the
   * translucent fill-3 alone is safe. `floating` (side-peek) hovers over
   * scrolling transcript, so it keeps the opaque compose: --peek-bg base
   * color under a fill-3 gradient tint (the QA opacity fix) + drop shadow;
   * the caller owns the absolute positioning.
   */
  variant?: 'docked' | 'floating'
  /** File being dragged over the box: in-box overlay + primary hairline. */
  dropActive?: boolean
  className?: string
}

export const ComposerSurface = forwardRef<HTMLDivElement, ComposerSurfaceProps>(
  function ComposerSurface(
    {
      attachments,
      chips,
      field,
      actions,
      helper,
      state = 'idle',
      variant = 'docked',
      dropActive = false,
      className,
    },
    ref
  ) {
    const floating = variant === 'floating'
    return (
      <div
        className={cn('relative w-full min-w-0 max-w-full', className)}
        data-composer-surface={state}
        data-composer-surface-variant={variant}
      >
        {/* Live region stays mounted (sr-only + empty when idle) so a hint that
            appears mid-session — e.g. "select a model" — is announced as a text
            change in an existing region, which screen readers report reliably. */}
        <div
          className={cn(
            'px-1 text-xs text-muted-foreground wrap-anywhere',
            helper ? 'mb-1' : 'sr-only'
          )}
          role="status"
          aria-live="polite"
        >
          {helper}
        </div>
        <div
          ref={ref}
          className={cn(
            // Reference chat-box treatment: fill-3 surface, rounded-16,
            // inset hairline (fill-3 rest → fill-1 while the field has
            // focus). The card clips its children so the full-bleed
            // attachment strip honors the corner radius.
            'group/composer relative overflow-hidden rounded-2xl transition-colors min-w-0 max-w-full',
            'before:inside-border before:border-fill-3 focus-within:before:border-fill-1',
            floating
              ? // Opaque compose (QA fix — do not regress): fill-3 is a
                // 2%-alpha ink, so alone the card lets the transcript scroll
                // through it. Paint the opaque peek floor (--peek-base; in
                // the default dark --peek-bg itself is a veil) as the base
                // color and layer the fill tint above it as a gradient
                // image — same tone, fully solid.
                'bg-(--peek-base) bg-[linear-gradient(var(--fill-3),var(--fill-3))] drop-shadow-lg pt-[9px] px-[9px] pb-[5px]'
              : // Docked sits on the opaque tier-3 screen — plain fill-3 reads solid.
                'bg-fill-3',
            state === 'awaiting' &&
              'before:border-(--composer-interrupt-border) bg-(--composer-interrupt-bg)/50',
            state === 'disabled' && 'opacity-60',
            // Active drop treatment: the hairline shifts to the accent while
            // the in-box overlay (below) announces the target.
            dropActive && 'before:border-primary'
          )}
        >
          <AttachmentDropOverlay active={dropActive} />
          {attachments}
          {chips && (
            <div
              className={cn(
                'flex items-center gap-1.5 flex-wrap min-w-0',
                !floating && 'px-2 pt-1.5'
              )}
            >
              {chips}
            </div>
          )}
          <div className={cn('min-w-0', floating ? 'pt-2' : 'px-2 pt-1')}>
            {field}
          </div>
          <div
            className={cn(
              'flex items-center justify-between gap-2 min-w-0 flex-wrap',
              floating ? 'pt-1' : 'px-2 py-1.5'
            )}
          >
            {actions}
          </div>
        </div>
      </div>
    )
  }
)
