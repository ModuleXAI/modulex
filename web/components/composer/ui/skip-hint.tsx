'use client'

import { cn } from '@/lib/utils'

/**
 * Skip affordance for HITL prompts — a muted `[Esc] skip` control where the
 * Esc shortcut reads as a small mono kbd chip rather than inline prose.
 *
 * Shared by `ChoicePromptShell` and the credential popup so the skip control
 * looks identical across every ask-user surface. The actual Esc keypress is
 * wired by each prompt's own keydown handler; this only renders the visual
 * hint + click target, so `label` defaults to "skip" (the chip carries "Esc").
 */
export function SkipHint({
  onClick,
  disabled,
  label = 'skip',
  className,
}: {
  onClick: () => void
  disabled?: boolean
  label?: string
  className?: string
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={cn(
        'group/skip inline-flex items-center gap-1 text-xs',
        'text-muted-foreground hover:text-foreground focus-visible:text-foreground',
        'focus-visible:outline-hidden transition-colors',
        'disabled:opacity-50 disabled:pointer-events-none',
        className
      )}
    >
      <kbd
        aria-hidden="true"
        className={cn(
          'inline-flex h-[15px] min-w-[16px] items-center justify-center rounded-[3px] px-1',
          'border border-(--border-subtle) bg-(--bg-elevated) font-mono text-2xs leading-none',
          'text-muted-foreground transition-colors group-hover/skip:text-foreground'
        )}
      >
        Esc
      </kbd>
      <span>{label}</span>
    </button>
  )
}
