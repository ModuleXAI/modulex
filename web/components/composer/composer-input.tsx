'use client'

import {
  memo,
  useCallback,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
  forwardRef,
  type KeyboardEvent,
} from 'react'
import { Paperclip, PenLine, Send, Square } from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { cn } from '@/lib/utils'
import { useChatStore } from '@/components/composer/chat-store-context'
import { LONG_PASTE_CHARS, type Attachment } from '@/lib/attachments/attachment-types'
import { AttachButton } from './attachments/attach-button'
import { AttachmentStrip } from './attachments/attachment-strip'
import { ComposerModelSelector } from './composer-model-selector'
import { ComposerSurface } from './ui'

export interface ComposerInputHandle {
  /** Programmatically set + focus the input (used by empty-state suggestions). */
  setValueAndFocus: (text: string) => void
  focus: () => void
  /**
   * Optionally pre-fill the input, then run the "pick a model" cue (flash the
   * selector + inline hint). Used by the canvas "Fix with Composer" handoff
   * when no model is resolvable, so it doesn't start a modelless run.
   */
  promptForModel: (message?: string) => void
}

interface ComposerInputProps {
  onSend: (message: string) => void
  onStop?: () => void
  isLoading?: boolean
  disabled?: boolean
  placeholder?: string
  // Surface-customizable copy. Defaults are workflow-builder flavored; the
  // assistant surface overrides them with agent-flavored wording.
  rotatingHints?: string[]
  /**
   * Resting min-height of the textarea in px (default 78). The assistant's
   * new-chat landing passes a smaller value for a more compact entry point;
   * the workflow Composer and the docked assistant input omit it.
   */
  minHeightPx?: number
  /**
   * Card chrome, forwarded to ComposerSurface. The side-peek composer passes
   * `floating`; the assistant surface keeps the default docked chrome.
   */
  variant?: 'docked' | 'floating'
  /**
   * Attachments (reference BoxInput port). State lives in the PARENT (the
   * chat surface owns useAttachments + the dropzone + the preview dialogs);
   * the input renders the strip/attach button and gates sending. All
   * optional — surfaces without attachments render the classic input.
   */
  attachments?: Attachment[]
  /** Opens the shared dropzone's file picker; also gates the attach button. */
  onAttachClick?: () => void
  /** Files pasted straight into the textarea (funnels into addFiles). */
  onAttachFiles?: (files: File[]) => void
  /**
   * Long-text paste → "Add to attachment" outcome (reference paste menu,
   * >1750 chars). When absent, long pastes fall through as plain text.
   */
  onAttachPastedText?: (text: string) => void
  onRemoveAttachment?: (id: string) => void
  onOpenAttachment?: (attachment: Attachment) => void
  /** True while any attachment converts — sending is blocked (reference). */
  attachmentsConverting?: boolean
  /** File dragged over the box (dropzone wrapper owns the events). */
  dropActive?: boolean
}

const MAX_LENGTH = 8000
const WARN_AT = MAX_LENGTH - 300
// Heights are kept in one place so the auto-grow logic and the textarea
// className stay in sync. 78px is the Figma resting height (2:3099/2:3770);
// the textarea grows naturally as content arrives.
const DEFAULT_MIN_HEIGHT_PX = 78
const MAX_HEIGHT_PX = 220

// Rotating placeholder hints, shown when the textarea is empty (and not in
// a contextual state like HITL-locked or running). The native HTML
// placeholder attribute can't be animated, so we render these as an
// absolute-positioned overlay synced to the textarea's content area.
//
// Order is intentional: a generic invitation first, then narrowing toward
// the actual composer mental model, ending with a concrete example that
// matches the empty-state suggestion style.
const ROTATING_HINTS = [
  'Ask anything…',
  'Describe a workflow to build…',
  'Try: "Create a workflow that posts to Slack"',
]
const HINT_ROTATION_MS = 3500

export const ComposerInput = memo(
  forwardRef<ComposerInputHandle, ComposerInputProps>(function ComposerInput(
    {
      onSend,
      onStop,
      isLoading = false,
      disabled = false,
      placeholder = 'Describe what you want to build…',
      rotatingHints = ROTATING_HINTS,
      minHeightPx = DEFAULT_MIN_HEIGHT_PX,
      variant = 'docked',
      attachments = [],
      onAttachClick,
      onAttachFiles,
      onAttachPastedText,
      onRemoveAttachment,
      onOpenAttachment,
      attachmentsConverting = false,
      dropActive = false,
    },
    ref
  ) {
    const [value, setValue] = useState('')
    const textareaRef = useRef<HTMLTextAreaElement>(null)

    // Rotating-placeholder cursor index. The advancing interval is set up
    // below, gated on hint visibility so it stays idle while typing/streaming.
    const [hintIndex, setHintIndex] = useState(0)

    const useStore = useChatStore()
    const awaitingUserInput = useStore((s) => s.awaitingUserInput)
    // A run needs an LLM. Mirror the stores' own send-time choice
    // (`selectedLLM ?? composerDefaultLLM`): when both are null no model is set,
    // so sending would start a run with no model. Gate on it below.
    const selectedLLM = useStore((s) => s.selectedLLM)
    const composerDefaultLLM = useStore((s) => s.composerDefaultLLM)
    const hasModel = (selectedLLM ?? composerDefaultLLM) != null

    // Bumped when the user tries to send without a model — the model selector
    // watches it to open its picker + flash. `needsModelHint` mirrors that as
    // an inline, screen-reader-announced line (no toast).
    const [modelNudge, setModelNudge] = useState(0)
    const [needsModelHint, setNeedsModelHint] = useState(false)

    // While composer is paused on a mid-turn question, lock the input so the
    // user can't bypass the widget. They reply via the widget, or refresh.
    const lockedByHITL = awaitingUserInput
    // Also lock during an active run (isLoading), matching the send button.
    // The focus badge / model selector must not be changed mid-stream: the
    // in-flight run keeps the workflow_id it captured at start, so a mid-run
    // focus change is a footgun (it would only retarget the *next* run).
    const effectiveDisabled = disabled || lockedByHITL || isLoading

    // Only rotate the placeholder hint while it is actually visible (empty,
    // idle input) — avoids a periodic no-op re-render during typing/streaming.
    const hintVisible = value === '' && !isLoading && !lockedByHITL
    useEffect(() => {
      if (!hintVisible || rotatingHints.length < 2) return
      const id = setInterval(() => {
        setHintIndex((i) => (i + 1) % rotatingHints.length)
      }, HINT_ROTATION_MS)
      return () => clearInterval(id)
    }, [hintVisible, rotatingHints])

    // Drop the "pick a model" hint the moment one is chosen.
    useEffect(() => {
      if (hasModel) setNeedsModelHint(false)
    }, [hasModel])

    // Auto-dismiss the hint a few seconds after the last nudge so it doesn't
    // linger if the user walks away from the model selector.
    useEffect(() => {
      if (!needsModelHint) return
      const id = setTimeout(() => setNeedsModelHint(false), 6000)
      return () => clearTimeout(id)
    }, [needsModelHint, modelNudge])

    const surfaceState: 'idle' | 'running' | 'awaiting' | 'disabled' = lockedByHITL
      ? 'awaiting'
      : disabled
        ? 'disabled'
        : isLoading
          ? 'running'
          : 'idle'

    const resize = useCallback(() => {
      const ta = textareaRef.current
      if (!ta) return
      // Reset to natural height so scrollHeight reflects content, then
      // clamp into [MIN, MAX]. Internal scroll only appears once content
      // height exceeds MAX_HEIGHT_PX.
      ta.style.height = 'auto'
      const next = Math.min(
        Math.max(ta.scrollHeight, minHeightPx),
        MAX_HEIGHT_PX
      )
      ta.style.height = `${next}px`
      ta.style.overflowY = ta.scrollHeight > MAX_HEIGHT_PX ? 'auto' : 'hidden'
    }, [minHeightPx])

    // Pin the natural rest height on first mount and after each reset (e.g.
    // after sending). Without this, the textarea would collapse to its bare
    // 1-row default and only grow back when the user types.
    useEffect(() => {
      resize()
    }, [resize])

    const hasAttachments = attachments.length > 0

    const handleSend = useCallback(() => {
      const trimmed = value.trim()
      // Reference: hasText || hasFiles can send; nothing sends mid-conversion.
      if ((!trimmed && !hasAttachments) || attachmentsConverting) return
      if (isLoading || effectiveDisabled) return
      // No model picked yet — don't fire a modelless run. Point the user at the
      // selector (it opens + flashes) and surface an inline hint instead.
      if (!hasModel) {
        setModelNudge((n) => n + 1)
        setNeedsModelHint(true)
        return
      }
      onSend(trimmed)
      setValue('')
      // Reset to the resting min-height (defer one frame so the value clears
      // first, otherwise scrollHeight is still computed from the old content).
      requestAnimationFrame(() => {
        if (!textareaRef.current) return
        textareaRef.current.style.height = `${minHeightPx}px`
        textareaRef.current.style.overflowY = 'hidden'
      })
    }, [
      value,
      hasAttachments,
      attachmentsConverting,
      isLoading,
      effectiveDisabled,
      hasModel,
      onSend,
      minHeightPx,
    ])

    const handleKeyDown = useCallback(
      (e: KeyboardEvent<HTMLTextAreaElement>) => {
        if (e.key === 'Enter' && !e.shiftKey && !e.metaKey && !e.ctrlKey) {
          e.preventDefault()
          handleSend()
        }
      },
      [handleSend]
    )

    const handleChange = useCallback(
      (e: React.ChangeEvent<HTMLTextAreaElement>) => {
        setValue(e.target.value)
        resize()
      },
      [resize]
    )

    // Long-paste menu (reference paste menu): the intercepted text + the
    // caret range it targeted; non-null = menu open. Dismissing drops the
    // paste entirely, exactly like the reference.
    const [pendingPaste, setPendingPaste] = useState<{
      text: string
      start: number
      end: number
    } | null>(null)

    // Reference EditorSimple.handlePaste: pasted files become attachments
    // through the same funnel as picker/drop; text longer than the reference
    // threshold opens the paste-as-text / add-to-attachment menu. Short text
    // falls through untouched.
    const handlePaste = useCallback(
      (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
        const files = Array.from(e.clipboardData?.files ?? [])
        if (files.length > 0 && onAttachFiles) {
          e.preventDefault()
          onAttachFiles(files)
          return
        }
        const text = e.clipboardData?.getData('text/plain') ?? ''
        if (onAttachPastedText && text.length > LONG_PASTE_CHARS) {
          e.preventDefault()
          const ta = e.currentTarget
          setPendingPaste({
            text,
            start: ta.selectionStart ?? value.length,
            end: ta.selectionEnd ?? value.length,
          })
        }
      },
      [onAttachFiles, onAttachPastedText, value.length]
    )

    const handlePasteAsText = useCallback(() => {
      if (!pendingPaste) return
      const { text, start, end } = pendingPaste
      const next = (value.slice(0, start) + text + value.slice(end)).slice(0, MAX_LENGTH)
      setValue(next)
      setPendingPaste(null)
      requestAnimationFrame(() => {
        const ta = textareaRef.current
        if (!ta) return
        ta.focus()
        const caret = Math.min(start + text.length, next.length)
        ta.setSelectionRange(caret, caret)
        resize()
      })
    }, [pendingPaste, value, resize])

    const handlePasteAsAttachment = useCallback(() => {
      if (!pendingPaste) return
      onAttachPastedText?.(pendingPaste.text)
      setPendingPaste(null)
      requestAnimationFrame(() => textareaRef.current?.focus())
    }, [pendingPaste, onAttachPastedText])

    useImperativeHandle(
      ref,
      () => ({
        setValueAndFocus(text: string) {
          setValue(text)
          requestAnimationFrame(() => {
            textareaRef.current?.focus()
            // Set caret to end so suggestion chips read naturally as a
            // starting point, not a selected block.
            const ta = textareaRef.current
            if (ta) ta.setSelectionRange(ta.value.length, ta.value.length)
            resize()
          })
        },
        focus() {
          textareaRef.current?.focus()
        },
        promptForModel(message?: string) {
          if (message) {
            setValue(message)
            requestAnimationFrame(() => {
              const ta = textareaRef.current
              ta?.focus()
              if (ta) ta.setSelectionRange(ta.value.length, ta.value.length)
              resize()
            })
          }
          setModelNudge((n) => n + 1)
          setNeedsModelHint(true)
        },
      }),
      [resize]
    )

    const length = value.length
    const overLimit = length > MAX_LENGTH
    const showLengthMeter = length >= WARN_AT
    const canSend =
      (value.trim().length > 0 || hasAttachments) &&
      !attachmentsConverting &&
      !isLoading &&
      !effectiveDisabled &&
      !overLimit

    // -- Helper line above the card
    const helper = lockedByHITL
      ? 'Reply to the question above to continue.'
      : needsModelHint
        ? (
            // Keyed on the nudge count so each blocked send re-announces in the
            // live region — identical text alone wouldn't re-fire aria-live.
            <span key={modelNudge}>Select a model to send your message.</span>
          )
        : null

    // -- Slots
    // Attachment strip (reference: full-bleed row above the editor).
    const attachmentsSlot = hasAttachments ? (
      <AttachmentStrip
        attachments={attachments}
        onOpen={onOpenAttachment}
        onRemove={onRemoveAttachment}
        className="border-b border-fill-3"
        // 348px side-peek runs the compact chip; assistant keeps the
        // full-size reference chip (QA 2026-07-18 item 7).
        chipVariant={variant === 'floating' ? 'compact' : 'full'}
      />
    ) : undefined

    // Contextual placeholders (HITL question / busy-while-running) take
    // precedence and use the native attribute — they're short-lived and
    // explicit, not the same UX as the rotating invitation. The default
    // path renders an empty native placeholder so our overlay owns the
    // empty state.
    const contextualPlaceholder = lockedByHITL
      ? 'Awaiting your reply above…'
      : isLoading
        ? 'Wait for the current run to finish…'
        : ''
    // Suppress the static `placeholder` prop (caller-provided default) when
    // we're rotating — passing it through would create a flash on first
    // mount before the overlay paints.
    const showRotatingHint =
      !lockedByHITL && !isLoading && value.length === 0
    // When NOT rotating and not in a contextual state, fall back to the
    // caller-supplied static placeholder. Lets parents override the rotation
    // (e.g. a child composer that wants a fixed prompt).
    const nativePlaceholder = contextualPlaceholder
      || (showRotatingHint ? '' : placeholder)

    const field = (
      <div className="relative min-w-0">
        <textarea
          ref={textareaRef}
          name="composerInput"
          autoComplete="off"
          aria-label="Composer prompt"
          value={value}
          onChange={handleChange}
          onKeyDown={handleKeyDown}
          onPaste={handlePaste}
          placeholder={nativePlaceholder}
          disabled={effectiveDisabled}
          readOnly={isLoading}
          rows={3}
          maxLength={MAX_LENGTH}
          style={{ minHeight: minHeightPx, maxHeight: MAX_HEIGHT_PX }}
          className={cn(
            'block w-full resize-none bg-transparent border-0 outline-hidden focus:outline-hidden focus-visible:outline-hidden',
            'placeholder:text-(--peek-muted)',
            'text-xs py-1 px-1',
            // overflow-y is toggled programmatically by resize() — start hidden
            // so the rest state is flush; switches to auto once height caps out.
            'overflow-y-hidden'
          )}
        />
        {/* Rotating-hint overlay. Positioned to align with the textarea's
            top-left content origin (py-1 px-1 → 4px inset). pointer-events-none
            so clicks fall through to the textarea. Re-keyed by hintIndex so
            tailwindcss-animate's `animate-in` fires on each rotation. */}
        {showRotatingHint && (
          <div
            aria-hidden="true"
            className="pointer-events-none absolute top-1 left-1 right-1 overflow-hidden"
          >
            <span
              key={hintIndex}
              className={cn(
                'block text-xs text-(--peek-muted) truncate',
                'motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-1 motion-safe:duration-500'
              )}
            >
              {rotatingHints[hintIndex]}
            </span>
          </div>
        )}
        {/* Long-paste menu (reference: caret-anchored dropdown with the same
            two outcomes; a plain textarea has no caret coords, so it anchors
            to the field's start — closing without a choice drops the paste). */}
        <DropdownMenu
          open={pendingPaste !== null}
          onOpenChange={open => {
            if (!open) setPendingPaste(null)
          }}
        >
          <DropdownMenuTrigger asChild>
            <span aria-hidden tabIndex={-1} className="absolute bottom-0 left-2 h-0 w-0" />
          </DropdownMenuTrigger>
          <DropdownMenuContent
            align="start"
            side="top"
            sideOffset={6}
            className="w-52"
            onCloseAutoFocus={e => {
              e.preventDefault()
              textareaRef.current?.focus()
            }}
          >
            <DropdownMenuItem onSelect={handlePasteAsText}>
              <PenLine size={14} strokeWidth={1.5} aria-hidden />
              Paste as text
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={handlePasteAsAttachment}>
              <Paperclip size={14} strokeWidth={1.5} aria-hidden />
              Add to attachment
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    )

    const actions = (
      <>
        {/* Left cluster (reference bottom toolbar): attach button + the
            segmented pill housing the model-selector trigger. */}
        <div className="flex min-w-0 shrink-0 items-center gap-1.5">
          {onAttachClick && (
            <AttachButton
              onClick={onAttachClick}
              disabled={effectiveDisabled}
            />
          )}
          <div className="relative flex min-w-0 items-center gap-x-1 rounded-lg bg-(--bg-overlay) p-1 before:inside-border before:border-fill-2">
            <ComposerModelSelector disabled={effectiveDisabled} nudge={modelNudge} />
          </div>
        </div>

        {/* Middle: character meter (shrinks so the controls stay aligned). */}
        <div className="flex items-center gap-2 min-w-0 flex-1 text-xs text-muted-foreground">
          {showLengthMeter && (
            <span
              className={cn(
                'font-mono tabular-nums ml-auto flex-shrink-0',
                overLimit && 'text-destructive'
              )}
            >
              {length}/{MAX_LENGTH}
            </span>
          )}
        </div>

        {/* Right side: Send / Stop — never shrinks */}
        <div className="flex items-center gap-1 flex-shrink-0">
          {isLoading ? (
            <Button
              type="button"
              variant="default"
              size="icon"
              aria-label="Stop generation"
              title="Stop"
              onClick={onStop}
              className={cn(
                'h-8 w-8 rounded-[7px]',
                // Stop is an interrupt, not a destructive action: solid ink
                // (inverts per theme via --foreground) instead of alarm red.
                'bg-foreground text-background hover:bg-foreground/85'
              )}
            >
              <Square size={12} strokeWidth={1.5} className="fill-current" aria-hidden="true" />
            </Button>
          ) : (
            <Button
              type="button"
              variant="default"
              size="icon"
              aria-label="Send message"
              title={canSend ? 'Send (Enter)' : 'Type a message to send'}
              onClick={handleSend}
              disabled={!canSend}
              className={cn(
                // Sharp accent send button (ruling #18): one static filled
                // grammar in both themes — the Figma light-outline /
                // dark-filled asymmetry is retired.
                'h-8 w-8 rounded-sm transition-colors',
                'bg-primary text-on-accent',
                canSend ? 'opacity-100' : 'bg-fill-2 text-(--text-tier-3)'
              )}
            >
              <Send size={14} strokeWidth={2} aria-hidden="true" />
            </Button>
          )}
        </div>
      </>
    )

    return (
      <ComposerSurface
        attachments={attachmentsSlot}
        field={field}
        actions={actions}
        helper={helper}
        state={surfaceState}
        variant={variant}
        dropActive={dropActive}
      />
    )
  })
)

export default ComposerInput
