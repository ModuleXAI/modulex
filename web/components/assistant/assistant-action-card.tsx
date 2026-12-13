'use client'

import { memo, useMemo } from 'react'
import { ChevronRight } from 'lucide-react'
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from '@/components/ui/collapsible'
import { ToolLogo } from '@/components/ui/tool-logo'
import { defaultProviderIconName, isIconifyName } from '@/lib/icons'
import { useIntegrations } from '@/hooks/use-integrations'
import { cn } from '@/lib/utils'
import { statusBorderClass } from '@/lib/status-styles'
import type { ToolCallContentBlock, ToolResultContentBlock } from '@/lib/types/assistant'
import { ComposerDataBlock, ComposerStatusBadge } from '@/components/composer/ui'
import { formatJSON, type ActionView } from '@/lib/assistant/tool-presentation'
import { useToolCardOpen } from './tool-card-state'

/**
 * Tier-2 integration action card — the hero of the assistant's tool activity.
 *
 * Anatomy:  [integration logo] [Display name · tool_name]   [status chip] [chevron]
 *                              [compact human summary]
 *           ── expanded ──  Parameters / Result data blocks (raw JSON)
 *
 * Branding comes from the integrations catalog (zustand store, prefetched
 * app-wide) keyed by `input.integration_name`; missing entries fall back to
 * the raw slug + the `modulex:` icon-name convention.
 */
interface AssistantActionCardProps {
  toolCall: ToolCallContentBlock
  toolResult?: ToolResultContentBlock
  view: ActionView
}

function useIntegrationMeta(name: string) {
  const { getByName } = useIntegrations()
  const integration = getByName(name)
  const logo = integration?.logo ?? null
  return {
    displayName: integration?.display_name ?? name,
    logo: isIconifyName(logo) ? logo : defaultProviderIconName(name),
  }
}

const STATUS_BORDER: Record<string, string> = {
  interrupted: statusBorderClass.pending,
  failed: 'border-destructive/30',
}

// Rendered inside CollapsibleContent (Radix unmounts closed content), so the
// JSON stringify work over potentially large payloads only runs once a reader
// actually expands the card.
function ActionCardBody({
  params,
  output,
  isError,
}: {
  params: Record<string, unknown> | null
  output: Record<string, unknown> | undefined
  isError: boolean
}) {
  const formattedParams = useMemo(
    () => (params && Object.keys(params).length > 0 ? formatJSON(params) : null),
    [params]
  )
  const formattedOutput = useMemo(
    () => (output ? formatJSON(output) : null),
    [output]
  )
  return (
    <div className="border-t border-(--border-subtle) px-2.5 pb-2.5 pt-1.5 space-y-2 min-w-0">
      {formattedParams && (
        <ComposerDataBlock label="Parameters" copyText={formattedParams}>
          {formattedParams}
        </ComposerDataBlock>
      )}
      {formattedOutput && (
        <ComposerDataBlock
          label={isError ? 'Error' : 'Result'}
          tone={isError ? 'error' : 'default'}
          copyText={formattedOutput}
        >
          {formattedOutput}
        </ComposerDataBlock>
      )}
    </div>
  )
}

export const AssistantActionCard = memo(function AssistantActionCard({
  toolCall,
  toolResult,
  view,
}: AssistantActionCardProps) {
  const [open, setOpen] = useToolCardOpen(toolCall.tool_call_id)
  const { displayName, logo } = useIntegrationMeta(view.integrationName)

  const hasParams = !!view.params && Object.keys(view.params).length > 0
  const hasBody = hasParams || !!toolResult

  const subtitle = view.summary ?? (view.status === 'running' ? view.paramsPreview : null)

  const header = (
    <div className="flex items-center gap-2 px-2.5 py-2 min-w-0 text-left">
      <div
        className="h-6 w-6 flex-shrink-0 rounded-md bg-(--bg-elevated) border border-(--border-subtle) flex items-center justify-center overflow-hidden"
        aria-hidden="true"
      >
        <ToolLogo toolName={view.integrationName} logo={logo} alt="" customSize={16} rounded={false} />
      </div>
      <div className="flex-1 min-w-0">
        <div className="flex items-baseline gap-1.5 min-w-0">
          <span className="text-[12.5px] font-medium text-foreground truncate">
            {displayName}
          </span>
          <span className="text-muted-foreground/50 flex-shrink-0" aria-hidden="true">
            ·
          </span>
          <span className="text-xs font-mono text-muted-foreground truncate">
            {view.toolName}
          </span>
        </div>
        {subtitle && (
          <div
            className={cn(
              'mt-px truncate text-xs',
              view.isError ? 'text-destructive/90' : 'text-muted-foreground',
              !view.summary && 'font-mono text-muted-foreground/80'
            )}
          >
            {subtitle}
          </div>
        )}
      </div>
      <ComposerStatusBadge kind={view.status} label={view.chipLabel} className="flex-shrink-0" />
      {hasBody && (
        <ChevronRight
          aria-hidden="true"
          size={12}
          strokeWidth={1.5}
          className={cn(
            'flex-shrink-0 text-muted-foreground/50 transition-transform',
            open && 'rotate-90'
          )}
        />
      )}
    </div>
  )

  const rootClass = cn(
    'rounded-md border bg-(--field-section-bg) overflow-hidden min-w-0 max-w-full',
    STATUS_BORDER[view.status] ?? 'border-(--border-subtle)',
    view.status === 'failed' && 'bg-destructive/2',
    view.status === 'cancelled' && 'opacity-60'
  )

  if (!hasBody) {
    return (
      <div
        className={rootClass}
        data-assistant-action-card=""
        data-tool-status={view.status}
      >
        {header}
      </div>
    )
  }

  return (
    <Collapsible
      open={open}
      onOpenChange={setOpen}
      className={rootClass}
      data-assistant-action-card=""
      data-tool-status={view.status}
    >
      <CollapsibleTrigger className="w-full text-left hover:bg-fill-2 focus-visible:bg-fill-2 focus-visible:outline-hidden">
        {header}
      </CollapsibleTrigger>
      <CollapsibleContent>
        <ActionCardBody params={view.params} output={toolResult?.output} isError={view.isError} />
      </CollapsibleContent>
    </Collapsible>
  )
})

export default AssistantActionCard
