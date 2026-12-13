'use client'

import { memo, useMemo } from 'react'
import { Check, ChevronRight, Loader2, MinusCircle, Pause } from 'lucide-react'
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from '@/components/ui/collapsible'
import { cn } from '@/lib/utils'
import { statusTextClass } from '@/lib/status-styles'
import { ComposerDataBlock, ComposerToolCard } from '@/components/composer/ui'
import { formatJSON, type AssistantLookupItem } from '@/lib/assistant/tool-presentation'
import { useToolCardOpen } from './tool-card-state'

/**
 * Tier-1 grouped "working" row — consecutive internal lookups collapsed into
 * one muted line: tiny spinner while any call is in flight, a quiet check when
 * done. Expansion (for the curious) lists each lookup as a composer inline
 * tool card with the raw input/output behind a second chevron, so nothing
 * technical ever renders by default.
 */
interface AssistantLookupStepProps {
  items: AssistantLookupItem[]
  running: boolean
  label: string
}

// Rendered only once the row is expanded (Radix unmounts closed content), so
// the JSON formatting work stays off the default path.
function LookupItemCard({ item }: { item: AssistantLookupItem }) {
  const formattedInput = useMemo(() => {
    const input = item.toolCall.input
    return input && Object.keys(input).length > 0 ? formatJSON(input) : null
  }, [item.toolCall.input])
  const formattedOutput = useMemo(
    () => (item.toolResult ? formatJSON(item.toolResult.output) : null),
    [item.toolResult]
  )

  return (
    <ComposerToolCard
      status={item.status}
      label={item.toolCall.tool}
      body={
        <>
          {formattedInput && (
            <ComposerDataBlock label="Input" copyText={formattedInput}>
              {formattedInput}
            </ComposerDataBlock>
          )}
          {formattedOutput && (
            <ComposerDataBlock label="Output" copyText={formattedOutput}>
              {formattedOutput}
            </ComposerDataBlock>
          )}
          {!item.toolResult && (
            <p className="text-xs text-muted-foreground">
              {item.status === 'interrupted'
                ? 'Paused'
                : item.status === 'cancelled'
                  ? 'Stopped'
                  : 'Running…'}
            </p>
          )}
        </>
      }
    />
  )
}

export const AssistantLookupStep = memo(function AssistantLookupStep({
  items,
  running,
  label,
}: AssistantLookupStepProps) {
  const [open, setOpen] = useToolCardOpen(items[0].toolCall.tool_call_id)
  const incomplete = !running && items.some((item) => !item.toolResult)
  // A user Stop reads muted ("Stopped"); a HITL pause stays amber ("Paused").
  const stopped =
    incomplete && items.some((item) => !item.toolResult && item.status === 'cancelled')
  const paused = incomplete && !stopped

  return (
    <Collapsible
      open={open}
      onOpenChange={setOpen}
      className="min-w-0 max-w-full"
      data-assistant-lookups=""
      data-running={running || undefined}
    >
      <CollapsibleTrigger
        className={cn(
          'flex w-full items-center gap-1.5 rounded-sm py-0.5 px-1 -mx-1 text-left',
          'text-muted-foreground transition-colors',
          'hover:bg-fill-2 hover:text-foreground',
          'focus-visible:bg-fill-2 focus-visible:text-foreground focus-visible:outline-hidden'
        )}
      >
        {running ? (
          <Loader2
            size={12}
            strokeWidth={1.5}
            className="flex-shrink-0 motion-safe:animate-spin"
            aria-hidden="true"
          />
        ) : stopped ? (
          <MinusCircle
            size={12}
            strokeWidth={1.5}
            className="flex-shrink-0 text-muted-foreground/70"
            aria-hidden="true"
          />
        ) : paused ? (
          <Pause
            size={12}
            strokeWidth={1.5}
            className={cn('flex-shrink-0', statusTextClass.warning)}
            aria-hidden="true"
          />
        ) : (
          <Check
            size={12}
            strokeWidth={1.5}
            className="flex-shrink-0 text-muted-foreground/70"
            aria-hidden="true"
          />
        )}
        <span className="truncate text-xs">{label}</span>
        {items.length > 1 && (
          <span className="flex-shrink-0 text-xs text-muted-foreground/60">
            · {items.length} steps
          </span>
        )}
        <ChevronRight
          aria-hidden="true"
          size={12}
          strokeWidth={1.5}
          className={cn(
            'flex-shrink-0 text-muted-foreground/40 transition-transform',
            open && 'rotate-90'
          )}
        />
      </CollapsibleTrigger>
      <CollapsibleContent>
        <div className="ml-[5px] mt-1 space-y-1 border-l border-(--border-subtle) pl-2.5 min-w-0">
          {items.map((item) => (
            <LookupItemCard key={item.toolCall.tool_call_id} item={item} />
          ))}
        </div>
      </CollapsibleContent>
    </Collapsible>
  )
})

export default AssistantLookupStep
