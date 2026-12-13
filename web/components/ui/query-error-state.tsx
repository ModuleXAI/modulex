import { AlertCircle, RotateCcw } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { statusTextClass } from '@/lib/status-styles'
import { cn } from '@/lib/utils'

export function QueryErrorState({
  title = 'Something went wrong',
  description,
  onRetry,
  retryLabel = 'Try again',
  className
}: {
  title?: string
  description?: string | null
  onRetry?: () => void
  retryLabel?: string
  className?: string
}) {
  return (
    <div
      role="alert"
      className={cn(
        'rounded-lg border border-(--status-danger-br) bg-(--status-danger-0) p-4',
        className
      )}
    >
      <div className="flex items-start gap-3">
        <AlertCircle
          size={14}
          strokeWidth={1.5}
          aria-hidden="true"
          className={cn('mt-0.5 shrink-0', statusTextClass.error)}
        />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium">{title}</p>
          {description && (
            <p className="mt-1 text-[11px] text-muted-foreground">
              {description}
            </p>
          )}
          {onRetry && (
            <Button
              variant="outline"
              size="sm"
              onClick={onRetry}
              className="mt-3 h-7 text-[11px]"
            >
              <RotateCcw size={14} strokeWidth={1.5} aria-hidden="true" />
              {retryLabel}
            </Button>
          )}
        </div>
      </div>
    </div>
  )
}
