'use client'

import { memo, useCallback, useEffect, useRef, useState } from 'react'
import type { Ref } from 'react'
import { motion } from 'motion/react'
import {
  AlertCircle,
  Clock,
  Loader2,
  ShieldAlert,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'
import { useChatStore } from '@/components/composer/chat-store-context'
import { CredentialPopup } from '@/components/composer/credential-popup'
import { ChoicePromptShell } from '@/components/composer/ui'
import type {
  ChoiceOption,
  FreeTextRequest,
  MultiChoiceRequest,
  SingleChoiceRequest,
  UserInputRequestContentBlock,
  YesNoRequest,
} from '@/lib/types/composer'

// ----------------------------------------------------------------------------
// Dispatcher
// ----------------------------------------------------------------------------

interface Props {
  block: UserInputRequestContentBlock
}

export const ComposerUserInputWidget = memo(function ComposerUserInputWidget({
  block,
}: Props) {
  if (block.request.kind === 'single_choice') {
    return (
      <SingleChoiceWidget request={block.request} answered={block.answered} />
    )
  }
  if (block.request.kind === 'yes_no') {
    return <YesNoWidget request={block.request} answered={block.answered} />
  }
  if (block.request.kind === 'free_text') {
    return <FreeTextWidget request={block.request} answered={block.answered} />
  }
  if (block.request.kind === 'multi_choice') {
    return (
      <MultiChoiceWidget request={block.request} answered={block.answered} />
    )
  }
  if (block.request.kind === 'credential_request') {
    return <CredentialPopup request={block.request} answered={block.answered} />
  }
  const unknown = block.request as unknown as { kind: string; message: string }
  return <UnsupportedKindWidget kind={unknown.kind} message={unknown.message} />
})

// ----------------------------------------------------------------------------
// Common HITL hooks
// ----------------------------------------------------------------------------

export function useHitlState(requestId: string) {
  const useStore = useChatStore()
  const submittingUserInput = useStore((s) => s.submittingUserInput)
  const userInputError = useStore((s) => s.userInputError)
  const pendingRequestId = useStore((s) => s.pendingRequestId)
  const submit = useStore((s) => s.submitUserInputResponse)
  const clearError = useStore((s) => s.clearUserInputError)

  const isActive = pendingRequestId === requestId
  const error = isActive ? userInputError : null

  useEffect(() => {
    if (error?.status === 409) {
      const handle = setTimeout(() => clearError(), 2000)
      return () => clearTimeout(handle)
    }
  }, [error?.status, clearError])

  return { submittingUserInput, error, isActive, submit, clearError }
}

/**
 * Roving-tabindex keyboard navigation for groups of focusable items.
 *  - Radix RadioGroup already handles this internally for single-choice.
 *  - Used here for multi-select checkboxes so users get the same arrow-key
 *    navigation across rows.
 */
function useRovingFocus<T extends HTMLElement>(count: number) {
  const refs = useRef<(T | null)[]>([])
  refs.current = refs.current.slice(0, count)

  const setRef = useCallback(
    (index: number) => (el: T | null) => {
      refs.current[index] = el
    },
    []
  )

  const focusAt = useCallback((index: number) => {
    const target = refs.current[index]
    if (target) target.focus()
  }, [])

  const onKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      const active = refs.current.findIndex(
        (r) => r === document.activeElement
      )
      if (active === -1) return
      let next = active
      if (e.key === 'ArrowDown' || e.key === 'ArrowRight') {
        next = (active + 1) % count
      } else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') {
        next = (active - 1 + count) % count
      } else if (e.key === 'Home') {
        next = 0
      } else if (e.key === 'End') {
        next = count - 1
      } else {
        return
      }
      e.preventDefault()
      focusAt(next)
    },
    [count, focusAt]
  )

  return { setRef, focusAt, onKeyDown }
}

// ----------------------------------------------------------------------------
// Indicator sizing — Composer Chat's choice rows use a smaller mark than the
// default shadcn `h-4 w-4` so the rows feel inline with chat density. We
// override the outer dim AND the inner SVG so the indicator scales with the
// outer ring (otherwise the inner ~10px dot would overflow the 12px outer).
// ----------------------------------------------------------------------------

const RADIO_INDICATOR = 'h-3 w-3 [&_svg]:size-1.5'
const CHECKBOX_INDICATOR = 'h-3 w-3 [&_svg]:size-2.5'

// Sentinel value used by the single-choice widget to mark the free-text row
// inside the underlying RadioGroup.
const FREE_TEXT_VALUE = '__free_text__'

// ----------------------------------------------------------------------------
// Accent + error helpers
// ----------------------------------------------------------------------------

export type ShellAccent = 'default' | 'stale' | 'forbidden' | 'concurrency' | 'error'

export function errorVariantFor(status: number): {
  accent: ShellAccent
  retryable: boolean
} {
  if (status === 410) return { accent: 'stale', retryable: false }
  if (status === 403) return { accent: 'forbidden', retryable: false }
  if (status === 409) return { accent: 'concurrency', retryable: false }
  if (status === 400 || status === 0 || status >= 500) {
    return { accent: 'error', retryable: true }
  }
  return { accent: 'error', retryable: true }
}

// ----------------------------------------------------------------------------
// Single-choice widget
// ----------------------------------------------------------------------------

interface SingleChoiceWidgetProps {
  request: SingleChoiceRequest
  answered: boolean
}

export function SingleChoiceWidget({ request, answered }: SingleChoiceWidgetProps) {
  const [selectedValue, setSelectedValue] = useState<string | null>(null)
  const [freeText, setFreeText] = useState('')

  const { submittingUserInput, error, isActive, submit, clearError } =
    useHitlState(request.request_id)

  const firstRadioRef = useRef<HTMLButtonElement | null>(null)
  const freeTextInputRef = useRef<HTMLInputElement | null>(null)

  useEffect(() => {
    if (isActive && !answered && !error && firstRadioRef.current) {
      firstRadioRef.current.focus()
    }
  }, [isActive, answered, error])

  if (answered) {
    return (
      <ChoicePromptShell accent="default" message={request.message} answered />
    )
  }

  if (error) {
    const variant = errorVariantFor(error.status)
    return (
      <ChoicePromptShell
        accent={variant.accent}
        message={request.message}
        hideSubmit
      >
        <ErrorBody
          status={error.status}
          message={error.message}
          onRetry={
            variant.retryable
              ? async () => {
                  clearError()
                  const hasFreeText =
                    request.allow_free_text && freeText.trim().length > 0
                  if (selectedValue !== null || hasFreeText) {
                    await submit({
                      kind: 'single_choice',
                      selected_value: hasFreeText ? null : selectedValue,
                      free_text: hasFreeText ? freeText.trim() : null,
                    })
                  }
                }
              : undefined
          }
        />
      </ChoicePromptShell>
    )
  }

  // The free-text row is modelled as an additional radio with value
  // `FREE_TEXT_VALUE`. Its label area is an inline text input — typing into
  // it auto-selects the radio so users don't have to click twice.
  const freeTextSelected =
    request.allow_free_text && selectedValue === FREE_TEXT_VALUE
  const freeTextHasContent =
    request.allow_free_text && freeText.trim().length > 0
  const canSubmit =
    !submittingUserInput &&
    ((selectedValue !== null &&
      selectedValue !== FREE_TEXT_VALUE) ||
      (freeTextSelected && freeTextHasContent))

  const onSubmit = async () => {
    if (!canSubmit) return
    await submit({
      kind: 'single_choice',
      selected_value: freeTextSelected ? null : selectedValue,
      free_text: freeTextSelected ? freeText.trim() : null,
    })
  }

  const onSkip = !request.required
    ? async () => {
        await submit({ kind: 'skipped', reason: 'user closed widget' })
      }
    : undefined

  return (
    <motion.div
      initial={{ opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.15 }}
      className="min-w-0 max-w-full"
    >
      <ChoicePromptShell
        ariaLabel={`Composer asks: ${request.message}`}
        message={request.message}
        canSubmit={canSubmit}
        submitting={submittingUserInput}
        submitLabel="Submit"
        onSkip={onSkip}
        formProps={{
          onSubmit: (e) => {
            e.preventDefault()
            if (canSubmit) void onSubmit()
          },
        }}
      >
        <RadioGroup
          value={selectedValue ?? ''}
          onValueChange={(v) => {
            setSelectedValue(v)
            // Picking a non-free-text option clears any stale custom answer.
            if (v !== FREE_TEXT_VALUE) setFreeText('')
            // Picking the free-text radio moves focus to its input so the
            // user can start typing immediately.
            if (v === FREE_TEXT_VALUE) {
              requestAnimationFrame(() => freeTextInputRef.current?.focus())
            }
          }}
          className="grid gap-0.5"
          disabled={submittingUserInput}
          onKeyDown={(e) => {
            // Enter on a focused radio doesn't natively submit the parent
            // form (RadioGroupItem is a button). Forward it here.
            if (e.key === 'Enter' && !e.shiftKey && canSubmit) {
              e.preventDefault()
              void onSubmit()
            }
          }}
        >
          {(request.options ?? []).map((opt, idx) => (
            <OptionRow
              key={opt.value}
              option={opt}
              radioRef={idx === 0 ? firstRadioRef : undefined}
              disabled={submittingUserInput}
              requestId={request.request_id}
              selected={selectedValue === opt.value}
            />
          ))}
          {request.allow_free_text && (
            <FreeTextOptionRow
              requestId={request.request_id}
              value={freeText}
              onValueChange={(next) => {
                setFreeText(next)
                // Typing implies the free-text radio is selected.
                if (next.length > 0 && selectedValue !== FREE_TEXT_VALUE) {
                  setSelectedValue(FREE_TEXT_VALUE)
                }
              }}
              onInputFocus={() => {
                if (selectedValue !== FREE_TEXT_VALUE) {
                  setSelectedValue(FREE_TEXT_VALUE)
                }
              }}
              inputRef={freeTextInputRef}
              disabled={submittingUserInput}
              selected={freeTextSelected}
            />
          )}
        </RadioGroup>
      </ChoicePromptShell>
    </motion.div>
  )
}

// ----------------------------------------------------------------------------
// Yes / no widget
// ----------------------------------------------------------------------------

interface YesNoWidgetProps {
  request: YesNoRequest
  answered: boolean
}

export function YesNoWidget({ request, answered }: YesNoWidgetProps) {
  const { submittingUserInput, error, isActive, submit, clearError } =
    useHitlState(request.request_id)

  const yesButtonRef = useRef<HTMLButtonElement | null>(null)
  const noButtonRef = useRef<HTMLButtonElement | null>(null)

  useEffect(() => {
    if (isActive && !answered && !error && yesButtonRef.current) {
      yesButtonRef.current.focus()
    }
  }, [isActive, answered, error])

  const onAnswer = async (answer: boolean) => {
    if (submittingUserInput) return
    await submit({ kind: 'yes_no', answer })
  }

  const onSkip = !request.required
    ? async () => {
        await submit({ kind: 'skipped', reason: 'user closed widget' })
      }
    : undefined

  if (answered) {
    return (
      <ChoicePromptShell accent="default" message={request.message} answered />
    )
  }

  if (error) {
    const variant = errorVariantFor(error.status)
    return (
      <ChoicePromptShell
        accent={variant.accent}
        message={request.message}
        hideSubmit
      >
        <ErrorBody
          status={error.status}
          message={error.message}
          onRetry={variant.retryable ? () => clearError() : undefined}
        />
      </ChoicePromptShell>
    )
  }

  const onArrow = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') {
      e.preventDefault()
      noButtonRef.current?.focus()
    } else if (e.key === 'ArrowRight' || e.key === 'ArrowDown') {
      e.preventDefault()
      yesButtonRef.current?.focus()
    }
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.15 }}
      className="min-w-0 max-w-full"
    >
      <ChoicePromptShell
        ariaLabel={`Composer asks: ${request.message}`}
        message={request.message}
        hideSubmit
        onSkip={onSkip}
        actions={
          <div
            role="group"
            aria-label="Yes / no"
            className="flex items-center gap-1.5 flex-shrink-0"
            onKeyDown={onArrow}
          >
            <Button
              ref={noButtonRef}
              type="button"
              variant="outline"
              size="sm"
              onClick={() => onAnswer(false)}
              disabled={submittingUserInput}
              className="h-6 px-2.5 text-xs"
            >
              <span className="truncate max-w-32">{request.no_label}</span>
            </Button>
            <Button
              ref={yesButtonRef}
              type="button"
              variant="default"
              size="sm"
              onClick={() => onAnswer(true)}
              disabled={submittingUserInput}
              className="h-6 px-2.5 text-xs"
            >
              {submittingUserInput ? (
                <>
                  <Loader2
                    size={11}
                    strokeWidth={1.5}
                    className="motion-safe:animate-spin flex-shrink-0"
                    aria-hidden="true"
                  />
                  <span className="truncate max-w-32">Submitting…</span>
                </>
              ) : (
                <span className="truncate max-w-32">{request.yes_label}</span>
              )}
            </Button>
          </div>
        }
      />
    </motion.div>
  )
}

// ----------------------------------------------------------------------------
// Free-text widget
// ----------------------------------------------------------------------------

interface FreeTextWidgetProps {
  request: FreeTextRequest
  answered: boolean
}

export function FreeTextWidget({ request, answered }: FreeTextWidgetProps) {
  const [text, setText] = useState('')
  const { submittingUserInput, error, isActive, submit, clearError } =
    useHitlState(request.request_id)

  const inputRef = useRef<HTMLInputElement | HTMLTextAreaElement | null>(null)

  useEffect(() => {
    if (isActive && !answered && !error && inputRef.current) {
      inputRef.current.focus()
    }
  }, [isActive, answered, error])

  const trimmedLength = text.trim().length
  const overMax =
    request.max_length != null && text.length > request.max_length
  const meetsMin = trimmedLength >= request.min_length
  const canSubmit = !submittingUserInput && meetsMin && !overMax

  const onSubmit = async () => {
    if (!canSubmit) return
    await submit({ kind: 'free_text', text: text.trim() })
  }

  const onSkip = !request.required
    ? async () => {
        await submit({ kind: 'skipped', reason: 'user closed widget' })
      }
    : undefined

  if (answered) {
    return (
      <ChoicePromptShell accent="default" message={request.message} answered />
    )
  }

  if (error) {
    const variant = errorVariantFor(error.status)
    return (
      <ChoicePromptShell
        accent={variant.accent}
        message={request.message}
        hideSubmit
      >
        <ErrorBody
          status={error.status}
          message={error.message}
          onRetry={
            variant.retryable
              ? async () => {
                  clearError()
                  if (meetsMin && !overMax) {
                    await submit({ kind: 'free_text', text: text.trim() })
                  }
                }
              : undefined
          }
        />
      </ChoicePromptShell>
    )
  }

  const fieldId = `${request.request_id}-freetext-input`
  const placeholder = request.placeholder ?? undefined

  const helperLeft =
    request.min_length > 0 && !meetsMin
      ? `Minimum ${request.min_length} character${request.min_length === 1 ? '' : 's'}`
      : null

  return (
    <motion.div
      initial={{ opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.15 }}
      className="min-w-0 max-w-full"
    >
      <ChoicePromptShell
        ariaLabel={`Composer asks: ${request.message}`}
        message={request.message}
        canSubmit={canSubmit}
        submitting={submittingUserInput}
        submitLabel="Submit"
        onSkip={onSkip}
        helper={
          helperLeft || request.max_length != null ? (
            <div className="flex items-center justify-between gap-2 min-w-0">
              <span className="truncate">{helperLeft ?? ''}</span>
              {request.max_length != null && (
                <span
                  className={cn(
                    'font-mono tabular-nums flex-shrink-0',
                    overMax && 'text-destructive'
                  )}
                >
                  {text.length}/{request.max_length}
                </span>
              )}
            </div>
          ) : null
        }
        formProps={{
          onSubmit: (e) => {
            e.preventDefault()
            if (canSubmit) void onSubmit()
          },
        }}
      >
        {request.multiline ? (
          <Textarea
            ref={inputRef as Ref<HTMLTextAreaElement>}
            id={fieldId}
            value={text}
            onChange={(e) => setText(e.target.value)}
            disabled={submittingUserInput}
            placeholder={placeholder}
            rows={3}
            maxLength={request.max_length ?? undefined}
            className="text-xs"
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && canSubmit) {
                e.preventDefault()
                void onSubmit()
              }
            }}
          />
        ) : (
          <Input
            ref={inputRef as Ref<HTMLInputElement>}
            id={fieldId}
            value={text}
            onChange={(e) => setText(e.target.value)}
            disabled={submittingUserInput}
            placeholder={placeholder}
            maxLength={request.max_length ?? undefined}
            className="text-xs h-7"
          />
        )}
      </ChoicePromptShell>
    </motion.div>
  )
}

// ----------------------------------------------------------------------------
// Multi-select widget
// ----------------------------------------------------------------------------

interface MultiChoiceWidgetProps {
  request: MultiChoiceRequest
  answered: boolean
}

export function MultiChoiceWidget({ request, answered }: MultiChoiceWidgetProps) {
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const { submittingUserInput, error, isActive, submit, clearError } =
    useHitlState(request.request_id)

  // options arrives from unvalidated SSE/JSON; a malformed or legacy-persisted
  // request can omit it. Default to [] so a missing array degrades to an empty
  // group instead of throwing on .length/.map during render.
  const options = request.options ?? []

  // Roving focus across the checkboxes (Radix Checkbox is independent).
  const { setRef, onKeyDown } = useRovingFocus<HTMLButtonElement>(
    options.length
  )

  useEffect(() => {
    if (isActive && !answered && !error) {
      requestAnimationFrame(() => {
        const first = document.querySelector(
          `[data-multi-checkbox="${request.request_id}-0"]`
        ) as HTMLButtonElement | null
        first?.focus()
      })
    }
  }, [isActive, answered, error, request.request_id])

  const count = selected.size
  const meetsMin = count >= request.min_selections
  const overMax =
    request.max_selections != null && count > request.max_selections
  const canSubmit = !submittingUserInput && meetsMin && !overMax

  const toggle = (value: string) => {
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(value)) {
        next.delete(value)
      } else if (
        request.max_selections == null ||
        next.size < request.max_selections
      ) {
        next.add(value)
      }
      return next
    })
  }

  const submitValues = async () => {
    if (!canSubmit) return
    await submit({
      kind: 'multi_choice',
      selected_values: Array.from(selected),
    })
  }

  const onSkip = !request.required
    ? async () => {
        await submit({ kind: 'skipped', reason: 'user closed widget' })
      }
    : undefined

  if (answered) {
    return (
      <ChoicePromptShell accent="default" message={request.message} answered />
    )
  }

  if (error) {
    const variant = errorVariantFor(error.status)
    return (
      <ChoicePromptShell
        accent={variant.accent}
        message={request.message}
        hideSubmit
      >
        <ErrorBody
          status={error.status}
          message={error.message}
          onRetry={
            variant.retryable
              ? async () => {
                  clearError()
                  if (meetsMin && !overMax) await submitValues()
                }
              : undefined
          }
        />
      </ChoicePromptShell>
    )
  }

  const constraintHint = (() => {
    if (request.max_selections != null) {
      if (request.min_selections === request.max_selections) {
        return `Pick exactly ${request.min_selections}`
      }
      if (request.min_selections > 0) {
        return `Pick ${request.min_selections}–${request.max_selections}`
      }
      return `Pick up to ${request.max_selections}`
    }
    if (request.min_selections > 0) {
      return `Pick at least ${request.min_selections}`
    }
    return null
  })()

  return (
    <motion.div
      initial={{ opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.15 }}
      className="min-w-0 max-w-full"
    >
      <ChoicePromptShell
        ariaLabel={`Composer asks: ${request.message}`}
        message={request.message}
        canSubmit={canSubmit}
        submitting={submittingUserInput}
        submitLabel={count > 0 ? `Submit ${count}` : 'Submit'}
        onSkip={onSkip}
        helper={
          constraintHint || count > 0 ? (
            <div className="flex items-center justify-between gap-2 min-w-0">
              <span className="truncate">{constraintHint ?? ''}</span>
              <span className="font-mono flex-shrink-0">{count} selected</span>
            </div>
          ) : null
        }
        formProps={{
          onSubmit: (e) => {
            e.preventDefault()
            if (canSubmit) void submitValues()
          },
        }}
      >
        <div
          role="group"
          aria-label={request.message}
          className="grid gap-0.5"
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && canSubmit) {
              e.preventDefault()
              void submitValues()
              return
            }
            if (
              e.key === 'ArrowDown' ||
              e.key === 'ArrowUp' ||
              e.key === 'ArrowLeft' ||
              e.key === 'ArrowRight' ||
              e.key === 'Home' ||
              e.key === 'End'
            ) {
              onKeyDown(e)
            }
          }}
        >
          {options.map((opt, idx) => (
            <CheckboxRow
              key={opt.value}
              option={opt}
              checked={selected.has(opt.value)}
              onToggle={() => toggle(opt.value)}
              checkboxRef={setRef(idx)}
              checkboxAttrs={{
                'data-multi-checkbox': `${request.request_id}-${idx}`,
              }}
              disabled={
                submittingUserInput ||
                (!selected.has(opt.value) &&
                  request.max_selections != null &&
                  selected.size >= request.max_selections)
              }
              requestId={request.request_id}
            />
          ))}
        </div>
      </ChoicePromptShell>
    </motion.div>
  )
}

// ----------------------------------------------------------------------------
// Option rows — lightweight, no fill on selected
// ----------------------------------------------------------------------------

function OptionRow({
  option,
  radioRef,
  disabled,
  requestId,
  selected,
}: {
  option: ChoiceOption
  radioRef?: Ref<HTMLButtonElement>
  disabled?: boolean
  requestId: string
  selected?: boolean
}) {
  const id = `option-${requestId}-${option.value}`
  return (
    <Label
      htmlFor={id}
      data-selected={selected || undefined}
      className={cn(
        'choice-option group/option flex items-start gap-2 rounded-md px-1.5 py-1',
        'min-w-0 max-w-full cursor-pointer',
        disabled && 'cursor-not-allowed opacity-60'
      )}
    >
      <RadioGroupItem
        ref={radioRef}
        id={id}
        value={option.value}
        disabled={disabled}
        className={cn('mt-[4px] flex-shrink-0', RADIO_INDICATOR)}
      />
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-1.5 flex-wrap min-w-0">
          <span
            className={cn(
              'text-xs wrap-break-word wrap-anywhere',
              selected
                ? 'text-foreground font-medium'
                : 'text-foreground/85 font-normal'
            )}
          >
            {option.label}
          </span>
          {option.badge && (
            <span className="rounded-sm bg-(--bg-elevated) text-2xs px-1 py-0 text-muted-foreground font-mono flex-shrink-0">
              {option.badge}
            </span>
          )}
        </div>
        {option.description && (
          <p className="text-xs text-muted-foreground mt-px wrap-break-word wrap-anywhere">
            {option.description}
          </p>
        )}
      </div>
    </Label>
  )
}

/**
 * Free-text row for single-choice prompts. Looks like a regular OptionRow
 * but the label area is an inline single-line input. Selecting the row
 * focuses the input; typing into the input auto-selects the row.
 */
function FreeTextOptionRow({
  requestId,
  value,
  onValueChange,
  onInputFocus,
  inputRef,
  disabled,
  selected,
  placeholder = 'Write your own answer…',
}: {
  requestId: string
  value: string
  onValueChange: (next: string) => void
  onInputFocus: () => void
  inputRef?: Ref<HTMLInputElement>
  disabled?: boolean
  selected?: boolean
  placeholder?: string
}) {
  const inputId = `option-${requestId}-${FREE_TEXT_VALUE}-input`
  const radioId = `option-${requestId}-${FREE_TEXT_VALUE}-radio`
  return (
    <div
      data-selected={selected || undefined}
      className={cn(
        'choice-option group/option flex items-center gap-2 rounded-md px-1.5 py-1',
        'min-w-0 max-w-full',
        disabled && 'opacity-60'
      )}
    >
      <RadioGroupItem
        id={radioId}
        value={FREE_TEXT_VALUE}
        disabled={disabled}
        aria-label="Write your own answer"
        className={cn('flex-shrink-0', RADIO_INDICATOR)}
      />
      <input
        ref={inputRef}
        id={inputId}
        type="text"
        value={value}
        onChange={(e) => onValueChange(e.target.value)}
        onFocus={onInputFocus}
        placeholder={placeholder}
        disabled={disabled}
        autoComplete="off"
        className={cn(
          'flex-1 min-w-0 bg-transparent border-0 outline-hidden',
          'text-xs text-foreground',
          'placeholder:text-muted-foreground/70 placeholder:font-normal',
          selected ? 'font-medium' : 'font-normal',
          disabled && 'cursor-not-allowed'
        )}
      />
    </div>
  )
}

function CheckboxRow({
  option,
  checked,
  onToggle,
  checkboxRef,
  checkboxAttrs,
  disabled,
  requestId,
}: {
  option: ChoiceOption
  checked: boolean
  onToggle: () => void
  checkboxRef?: Ref<HTMLButtonElement>
  checkboxAttrs?: Record<string, string>
  disabled?: boolean
  requestId: string
}) {
  const id = `option-${requestId}-${option.value}`
  return (
    <Label
      htmlFor={id}
      data-selected={checked || undefined}
      className={cn(
        'choice-option group/option flex items-start gap-2 rounded-md px-1.5 py-1',
        'min-w-0 max-w-full cursor-pointer',
        disabled && 'cursor-not-allowed opacity-60'
      )}
    >
      <Checkbox
        ref={checkboxRef}
        id={id}
        checked={checked}
        onCheckedChange={() => onToggle()}
        disabled={disabled}
        className={cn('mt-[4px] flex-shrink-0', CHECKBOX_INDICATOR)}
        {...checkboxAttrs}
      />
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-1.5 flex-wrap min-w-0">
          <span
            className={cn(
              'text-xs wrap-break-word wrap-anywhere',
              checked
                ? 'text-foreground font-medium'
                : 'text-foreground/85 font-normal'
            )}
          >
            {option.label}
          </span>
          {option.badge && (
            <span className="rounded-sm bg-(--bg-elevated) text-2xs px-1 py-0 text-muted-foreground font-mono flex-shrink-0">
              {option.badge}
            </span>
          )}
        </div>
        {option.description && (
          <p className="text-xs text-muted-foreground mt-px wrap-break-word wrap-anywhere">
            {option.description}
          </p>
        )}
      </div>
    </Label>
  )
}

// ----------------------------------------------------------------------------
// Error body
// ----------------------------------------------------------------------------

export function ErrorBody({
  status,
  message,
  onRetry,
}: {
  status: number
  message: string
  onRetry?: () => void
}) {
  const { Icon, copy, spinning } = errorPresentation(status, message)
  return (
    <div
      role="status"
      aria-live="polite"
      className={cn(
        'flex items-start gap-2 rounded-sm border border-(--border-subtle) bg-(--bg-surface) p-2',
        'min-w-0 max-w-full'
      )}
    >
      <Icon
        size={12}
        strokeWidth={1.5}
        className={cn(
          'mt-0.5 flex-shrink-0 text-muted-foreground',
          spinning && 'motion-safe:animate-spin'
        )}
        aria-hidden="true"
      />
      <div className="flex-1 min-w-0 space-y-1">
        <p className="text-xs text-muted-foreground leading-relaxed wrap-anywhere">
          {copy}
        </p>
        {onRetry && (
          <Button
            variant="outline"
            size="sm"
            onClick={onRetry}
            className="text-xs h-6 px-2"
          >
            Retry
          </Button>
        )}
      </div>
    </div>
  )
}

type ErrorPresentation = {
  Icon: typeof AlertCircle
  copy: string
  spinning?: boolean
}

function errorPresentation(status: number, message: string): ErrorPresentation {
  if (status === 410) {
    return {
      Icon: Clock,
      copy: 'This question is no longer active. Please send a new message.',
    }
  }
  if (status === 403) {
    return {
      Icon: ShieldAlert,
      copy: 'This question was asked to a different user.',
    }
  }
  if (status === 409) {
    return {
      Icon: Loader2,
      copy: 'Another answer is being processed…',
      spinning: true,
    }
  }
  if (status === 400) {
    return {
      Icon: AlertCircle,
      copy: `Response could not be validated: ${message}`,
    }
  }
  if (status >= 500) {
    return {
      Icon: AlertCircle,
      copy: 'Server error. Please try again.',
    }
  }
  return { Icon: AlertCircle, copy: message }
}

// ----------------------------------------------------------------------------
// Unknown / fallback
// ----------------------------------------------------------------------------

export function UnsupportedKindWidget({
  kind,
  message,
}: {
  kind: string
  message: string
}) {
  return (
    <ChoicePromptShell accent="default" message={message} hideSubmit>
      <p className="text-xs text-muted-foreground">
        This question type is not yet supported (kind:{' '}
        <code className="font-mono text-2xs">{kind}</code>).
      </p>
    </ChoicePromptShell>
  )
}

export default ComposerUserInputWidget
