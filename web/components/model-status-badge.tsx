import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils/index'
import type { ModelStatus } from '@/lib/types/models'

interface ModelStatusBadgeProps {
  status: ModelStatus
  /** Resolved display name of the replacement model, when known. */
  replacementName?: string | null
  /**
   * Append `→ <replacementName>` to the deprecated pill. Off in tight triggers
   * where the routing target is still reachable via the title tooltip and the
   * open dropdown row. Defaults to on.
   */
  showReplacement?: boolean
  className?: string
}

/**
 * Compact pill flagging a non-healthy catalog model. Renders nothing for
 * `healthy`, an amber `Maintenance` pill, or a muted `Deprecated → <name>`
 * pill. Deprecated models still run (the backend routes them to their
 * replacement); the pill nudges the user to migrate without implying breakage.
 */
export function ModelStatusBadge({
  status,
  replacementName,
  showReplacement = true,
  className,
}: ModelStatusBadgeProps) {
  if (status === 'healthy') return null

  if (status === 'maintenance') {
    return (
      <Badge
        variant="maintenance"
        className={cn('px-1.5 py-0 text-xs font-medium', className)}
        aria-label="In maintenance"
        title="This model is in maintenance and can't be selected right now."
      >
        Maintenance
      </Badge>
    )
  }

  return (
    <Badge
      variant="deprecated"
      className={cn('px-1.5 py-0 text-xs font-medium', className)}
      aria-label={
        replacementName
          ? `Deprecated, routes to ${replacementName}`
          : 'Deprecated model'
      }
      title={
        replacementName
          ? `Deprecated — routes to ${replacementName} at runtime. Switch to keep current.`
          : 'Deprecated — switch to a current model.'
      }
    >
      Deprecated{showReplacement && replacementName ? ` → ${replacementName}` : ''}
    </Badge>
  )
}
