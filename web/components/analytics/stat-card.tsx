// Modified for the self-hosted version of ModuleX.
'use client'

import * as React from 'react'
import Link from 'next/link'
import { statusDotClass } from '@/lib/status-styles'
import { cn } from '@/lib/utils'
import { tryOpenSettingsDialog } from '@/stores/settings-dialog-store'

const numberFormatter = new Intl.NumberFormat(undefined)
const currencyFormatter = new Intl.NumberFormat(undefined, {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

type StatCardProps = {
  label: string
  value: string | number | React.ReactNode | { prompt: number; completion: number }
  subtitle?: string
  icon?: React.ReactNode
  className?: string
  variant?: 'default' | 'progress' | 'ratio' | 'currency' | 'tokens' | 'date'
  progressValue?: number
  compact?: boolean
}

export function StatCard({
  label,
  value,
  subtitle,
  icon,
  className,
  variant = 'default',
  progressValue,
  compact = true,
}: StatCardProps) {
  const renderValue = () => {
    // If value is a React node, render it directly
    if (React.isValidElement(value)) {
      return value
    }

    // Format based on variant
    switch (variant) {
      case 'progress':
        return (
          <div className="w-full">
            <div className="flex items-center justify-between mb-0.5">
              <div className="text-xs sm:text-sm lg:text-xs xl:text-sm font-semibold text-foreground tabular-nums">
                {typeof value === 'number' ? numberFormatter.format(value) : String(value)}
              </div>
              {progressValue !== undefined && (
                <div className="text-xs text-muted-foreground tabular-nums">
                  {progressValue}%
                </div>
              )}
            </div>
            {progressValue !== undefined && (
              <div className="h-1.5 rounded bg-muted overflow-hidden">
                <div
                  className="h-1.5 rounded bg-primary transition-[width] duration-300"
                  style={{ width: `${Math.min(100, Math.max(0, progressValue))}%` }}
                />
              </div>
            )}
          </div>
        )

      case 'ratio':
        return (
          <div className="text-xs sm:text-sm lg:text-xs xl:text-sm font-semibold text-foreground tabular-nums">
            {typeof value === 'number' ? numberFormatter.format(value) : String(value)}
          </div>
        )

      case 'currency':
        return (
          <div className="text-xs sm:text-sm lg:text-xs xl:text-sm font-semibold text-foreground tabular-nums">
            {typeof value === 'number' ? currencyFormatter.format(value) : String(value)}
          </div>
        )

      case 'tokens':
        return (
          <div className="space-y-0.5">
            {typeof value === 'object' && value !== null && 'prompt' in value && 'completion' in value ? (
              <>
                <div className="text-xs text-muted-foreground tabular-nums">
                  P: {(value as any).prompt.toLocaleString()}
                </div>
                <div className="text-xs text-muted-foreground tabular-nums">
                  C: {(value as any).completion.toLocaleString()}
                </div>
              </>
            ) : (
              <div className="text-xs sm:text-sm lg:text-xs xl:text-sm font-semibold text-foreground tabular-nums">
                {typeof value === 'number' ? value.toLocaleString() : value}
              </div>
            )}
          </div>
        )

      case 'date':
        return (
          <div className="text-xs font-mono text-muted-foreground">
            {String(value)}
          </div>
        )

      default:
        return (
          <div className="text-xs sm:text-sm lg:text-xs xl:text-sm font-semibold text-foreground tabular-nums">
            {typeof value === 'number' ? value.toLocaleString() : String(value)}
          </div>
        )
    }
  }

  if (compact) {
    return (
      <div className={cn(
        "rounded-md border border-border bg-card hover:bg-fill-2 transition-colors duration-150 p-1.5 sm:p-2 lg:p-1.5 xl:p-2",
        className
      )}>
        <div className="flex items-center gap-1 mb-0.5 sm:mb-1">
          {icon || <div className="w-0.5 h-0.5 rounded-full bg-primary" />}
          <div className="text-xs text-muted-foreground">{label}</div>
        </div>
        {renderValue()}
        {subtitle && (
          <div className="text-xs text-muted-foreground mt-0.5">
            {subtitle}
          </div>
        )}
      </div>
    )
  }

  return (
    <div className={cn(
      "rounded-lg border border-border bg-card hover:bg-fill-2 transition-colors duration-150 p-2.5 sm:p-3 lg:p-3 xl:p-4",
      className
    )}>
      <div className="flex items-center gap-2 mb-2">
        {icon || <div className="w-1 h-1 rounded-full bg-primary" />}
        <div className="text-xs sm:text-sm text-muted-foreground">{label}</div>
      </div>
      {renderValue()}
      {subtitle && (
        <div className="text-xs text-muted-foreground mt-1.5">
          {subtitle}
        </div>
      )}
    </div>
  )
}

// Summary card with linear progress bar
