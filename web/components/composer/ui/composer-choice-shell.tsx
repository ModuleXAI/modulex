'use client'

/**
 * Choice-prompt card chrome — intentionally lightweight.
 *
 * Renders an inline decision prompt that lives inside the transcript without
 * dominating it. No category chip, no left accent stripe, no full-width
 * primary fill — the prompt reads as part of the chat stream, not as a
 * heavy form card. The visual contract:
 *
 *   ┌──────────────────────────────────────┐
 *   │ Question text                        │  ← 11.5px / medium / foreground
 *   │ <options>                            │  ← compact rows
 *   │ <helper>                             │  ← optional 10.5px muted
 *   │ [Esc] skip            [Submit ↵]     │  ← compact action row, kbd chips
 *   └──────────────────────────────────────┘
 *
 * Outer chrome: `rounded-lg border border-(--border-subtle) bg-card`.
 * Padding: `px-2.5 py-2 space-y-1.5`. Reads as a quiet card, not a form.
 *
 * State accents (error / stale / forbidden) keep the same chrome and only
 * shift the border color. There is no amber/orange treatment in any state —
 * the project palette is monochrome and the prompt obeys it.
 */

import { forwardRef, type ReactNode } from 'react'
import { Loader2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { SkipHint } from '@/components/composer/ui/skip-hint'
import { cn } from '@/lib/utils'

type Accent = 'default' | 'stale' | 'forbidden' | 'concurrency' | 'error'

const ACCENT_BORDER: Record<Accent, string> = {
  default:     'border-(--border-subtle)',
  concurrency: 'border-(--border-default)',
  stale:       'border-(--border-subtle)',
  forbidden:   'border-destructive/40',
  error:       'border-destructive/40',
}

export interface ChoicePromptShellProps {
  /** Primary question text — top of the card. */
  message: ReactNode
  /** Options / fields slot. */
  children?: ReactNode
  /** Optional helper text (constraint hints, character counts). */
  helper?: ReactNode

  /** Submit button label. Renders a compact, right-aligned action. */
  submitLabel?: string
  submitting?: boolean
  submittingLabel?: string
  canSubmit?: boolean
  onSubmit?: () => void
  /** When true, hide the Submit button (yes/no uses a split slot instead). */
  hideSubmit?: boolean
  /**
   * Optional slot for an action row that owns its own buttons (used by
   * yes/no to render Yes + No side by side). Replaces Submit when given.
   */
  actions?: ReactNode

  /** Skip control — small text link at the bottom-left. */
  onSkip?: () => void
  skipLabel?: string

  accent?: Accent
  answered?: boolean
  ariaLabel?: string
  /** Form wrapper — set when children need native submit semantics. */
  formProps?: React.FormHTMLAttributes<HTMLFormElement>

  className?: string
}

export const ChoicePromptShell = forwardRef<HTMLDivElement, ChoicePromptShellProps>(
  function ChoicePromptShell(
    {
      message,
      children,
      helper,
      submitLabel = 'Submit',
      submitting = false,
      submittingLabel = 'Submitting…',
      canSubmit = true,
      onSubmit,
      hideSubmit = false,
      actions,
      onSkip,
      skipLabel = 'skip',
      accent = 'default',
      answered = false,
      ariaLabel,
      formProps,
      className,
    },
    ref
  ) {
    // Action row — always rendered when the prompt is unanswered and either
    // a Submit, Skip, or custom `actions` slot is configured. flex-wrap so a
    // long Skip + Submit pair stack on narrow widths instead of overflowing.
    const showActionRow = !answered && (actions || !hideSubmit || onSkip)
    const actionRow = showActionRow && (
      <div className="flex flex-wrap items-center justify-end gap-x-2 gap-y-1 pt-0.5 min-w-0">
        {onSkip && (
          <SkipHint
            onClick={onSkip}
            disabled={submitting}
            label={skipLabel}
            className="mr-auto"
          />
        )}
        {actions ? (
          actions
        ) : !hideSubmit ? (
          <Button
            type={formProps ? 'submit' : 'button'}
            variant="default"
            size="sm"
            disabled={!canSubmit || submitting}
            onClick={formProps ? undefined : onSubmit}
            className="h-6 px-2.5 text-xs gap-1 flex-shrink-0"
          >
            {submitting ? (
              <>
                <Loader2
                  size={11}
                  strokeWidth={1.5}
                  className="motion-safe:animate-spin flex-shrink-0"
                  aria-hidden="true"
                />
                <span className="truncate max-w-40">{submittingLabel}</span>
              </>
            ) : (
              <>
                <span className="truncate max-w-48">{submitLabel}</span>
                <kbd
                  aria-hidden="true"
                  className="font-mono text-2xs leading-none text-primary-foreground/55"
                >
                  ↵
                </kbd>
              </>
            )}
          </Button>
        ) : null}
      </div>
    )

    const body = (
      <div className="min-w-0 max-w-full px-2.5 py-2 space-y-1.5">
        <div
          className={cn(
            'text-xs font-medium wrap-break-word wrap-anywhere',
            answered && 'text-muted-foreground'
          )}
        >
          {message}
        </div>
        {children}
        {helper && (
          <div className="text-xs text-muted-foreground wrap-anywhere">
            {helper}
          </div>
        )}
        {actionRow}
      </div>
    )

    // Esc handler — bubbles up from any focused descendant (option, input,
    // textarea) and triggers the same skip flow as clicking the Esc-to-skip
    // link. Only fires when a skip target is configured and we're not
    // mid-submit; otherwise Esc is left to native browser behavior (e.g.
    // closing a popover the prompt may be inside).
    const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
      if (e.key !== 'Escape') return
      if (!onSkip) return
      if (submitting) return
      e.preventDefault()
      e.stopPropagation()
      onSkip()
    }

    const root = (
      <div
        ref={ref}
        role={ariaLabel ? 'region' : undefined}
        aria-label={ariaLabel}
        data-composer-prompt={accent}
        data-answered={answered || undefined}
        onKeyDown={onKeyDown}
        className={cn(
          'rounded-lg border bg-card text-card-foreground overflow-hidden',
          'min-w-0 max-w-full',
          ACCENT_BORDER[accent],
          answered && 'opacity-60',
          className
        )}
      >
        {body}
      </div>
    )

    if (formProps) {
      return (
        <form
          {...formProps}
          className={cn('min-w-0 max-w-full', formProps.className)}
        >
          {root}
        </form>
      )
    }
    return root
  }
)
