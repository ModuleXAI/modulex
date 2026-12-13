import type { LucideIcon } from 'lucide-react'
import { cn } from '@/lib/utils'

export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
  className
}: {
  icon?: LucideIcon
  title: string
  description?: string
  action?: React.ReactNode
  className?: string
}) {
  return (
    <div
      className={cn(
        'flex flex-col items-center gap-3 rounded-lg border border-dashed border-fill-2 bg-transparent p-8 text-center',
        className
      )}
    >
      {Icon && (
        <div className="flex h-10 w-10 items-center justify-center rounded-full bg-fill-2">
          <Icon
            size={16}
            strokeWidth={1.5}
            aria-hidden="true"
            className="text-muted-foreground"
          />
        </div>
      )}
      <div className="space-y-1">
        <p className="text-sm font-medium">{title}</p>
        {description && (
          <p className="mx-auto max-w-sm text-center text-xs text-muted-foreground">
            {description}
          </p>
        )}
      </div>
      {action}
    </div>
  )
}
