'use client'

import { memo } from 'react'
import { Check, CheckCircle2 } from 'lucide-react'
import { cn } from '@/lib/utils'
import type {
  UserInputRequest,
  UserInputResponseContentBlock,
} from '@/lib/types/composer'

interface Props {
  block: UserInputResponseContentBlock
  // Looked up by composer-message.tsx via request_id back-reference. May be
  // missing if the matching request block was somehow lost (rare); the echo
  // falls back to raw values in that case.
  request?: UserInputRequest
}

type EchoTone = 'success' | 'skipped' | 'failure'

// ----------------------------------------------------------------------------
// Component
// ----------------------------------------------------------------------------

export const ComposerUserInputResponse = memo(function ComposerUserInputResponse({
  block,
  request,
}: Props) {
  const r = block.response

  // Multi-select reply is rendered as a vertical checklist of ✓ items,
  // matching reference event 19. All other replies are rendered as an
  // inline pill.
  if (r.kind === 'multi_choice') {
    return (
      <MultiChoiceReply
        selectedValues={r.selected_values}
        request={
          request?.kind === 'multi_choice' ? request : undefined
        }
      />
    )
  }

  const { display, tone } = renderResponse(block, request)

  // Borderless echo chip (Figma 2:3069/2:3740): 6px status dot + 10px text.
  // min-h instead of the mock's fixed 22.5px so long free-text echoes can wrap.
  return (
    <div
      role="status"
      aria-live="polite"
      data-composer-echo={tone}
      className={cn(
        'inline-flex items-center gap-1 rounded-[5px] min-h-[22.5px] px-1.5 py-1 text-xs',
        'min-w-0 max-w-full',
        tone === 'failure'
          ? 'text-destructive bg-destructive/10'
          : tone === 'skipped'
            ? 'text-muted-foreground bg-(--bg-elevated)'
            : 'text-(--composer-echo-fg) bg-(--composer-echo-bg)'
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          'h-1.5 w-1.5 rounded-full flex-shrink-0',
          tone === 'success' && 'bg-(--composer-dot-success)',
          tone === 'failure' && 'bg-destructive',
          tone === 'skipped' && 'bg-muted-foreground/40'
        )}
      />
      <span className="wrap-break-word wrap-anywhere">{display}</span>
    </div>
  )
})

// ----------------------------------------------------------------------------
// Multi-choice checklist — reference event 19
// ----------------------------------------------------------------------------

/**
 * Compact checklist for multi-select replies. When the request is present,
 * also lists *unselected* options dimmed below the chosen ones so the user
 * can see what they didn't pick — matches the reference's "compact checklist
 * rendered" pattern from event 19.
 */
function MultiChoiceReply({
  selectedValues,
  request,
}: {
  selectedValues: string[]
  request?: Extract<UserInputRequest, { kind: 'multi_choice' }>
}) {
  const items = request
    ? request.options.map((opt) => ({
        value: opt.value,
        label: opt.label,
        description: opt.description ?? null,
        selected: selectedValues.includes(opt.value),
      }))
    : selectedValues.map((v) => ({
        value: v,
        label: v,
        description: null,
        selected: true,
      }))

  // If the request isn't around, show only the picks. Otherwise show all
  // options with selected ones marked and unselected dimmed.
  const showAll = !!request
  const visibleItems = showAll
    ? items
    : items.filter((i) => i.selected)
  const selectedCount = items.filter((i) => i.selected).length

  return (
    <div
      role="status"
      aria-live="polite"
      data-composer-echo="success"
      className={cn(
        'rounded-md border border-(--border-subtle) bg-(--bg-surface) -ml-1 p-2 space-y-1.5',
        'min-w-0 max-w-full'
      )}
    >
      <div className="flex items-center gap-1.5 text-xs text-muted-foreground/80">
        <CheckCircle2
          size={11}
          strokeWidth={1.75}
          className="text-(--composer-dot-success) flex-shrink-0"
          aria-hidden="true"
        />
        <span>
          Selected {selectedCount} option{selectedCount === 1 ? '' : 's'}
        </span>
      </div>
      <ul className="space-y-0.5 min-w-0">
        {visibleItems.map((item) => (
          <li
            key={item.value}
            className={cn(
              'flex items-start gap-1.5 min-w-0',
              !item.selected && 'opacity-50'
            )}
          >
            {item.selected ? (
              <Check
                size={12}
                strokeWidth={2}
                className="mt-[3px] flex-shrink-0 text-(--composer-dot-success)"
                aria-hidden="true"
              />
            ) : (
              <span
                aria-hidden="true"
                className="mt-[6px] flex-shrink-0 h-[3px] w-[3px] rounded-full bg-muted-foreground/40"
              />
            )}
            <span
              className={cn(
                'text-xs wrap-anywhere',
                item.selected ? 'text-foreground/85' : 'text-muted-foreground'
              )}
            >
              {item.label}
              {item.description && (
                <span className="ml-1 text-muted-foreground/80">
                  — {item.description}
                </span>
              )}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

// ----------------------------------------------------------------------------
// Non-multi reply renderer
// ----------------------------------------------------------------------------

function renderResponse(
  block: UserInputResponseContentBlock,
  request?: UserInputRequest
): { display: string; tone: EchoTone } {
  const r = block.response

  if (r.kind === 'skipped') {
    return { display: 'Skipped', tone: 'skipped' }
  }

  if (r.kind === 'single_choice') {
    if (r.free_text) {
      return { display: `Custom: "${r.free_text}"`, tone: 'success' }
    }
    let label = r.selected_value ?? ''
    if (request?.kind === 'single_choice' && r.selected_value) {
      const opt = request.options.find((o) => o.value === r.selected_value)
      if (opt) label = opt.label
    }
    return { display: `Selected: ${label}`, tone: 'success' }
  }

  if (r.kind === 'yes_no') {
    return { display: r.answer ? 'Yes' : 'No', tone: 'success' }
  }

  if (r.kind === 'free_text') {
    return { display: `"${r.text}"`, tone: 'success' }
  }

  if (r.kind === 'credential_added') {
    return { display: `Connected: ${r.integration_name}`, tone: 'success' }
  }

  if (r.kind === 'credential_failed') {
    return { display: `Connection failed: ${r.error_message}`, tone: 'failure' }
  }

  return { display: 'Answered', tone: 'success' }
}

export default ComposerUserInputResponse
