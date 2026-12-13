'use client'

import { InlineSettingsSurface } from '@/components/settings/inline-settings-surface'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { AlertTriangle } from 'lucide-react'
import type { ReactNode } from 'react'

interface McpInlineConfirmationProps {
  title: string
  description: string
  confirmLabel: string
  cancelLabel?: string | null
  onConfirm: () => void
  onCancel: () => void
  destructive?: boolean
  pending?: boolean
  confirmDisabled?: boolean
  children?: ReactNode
  className?: string
}

export function McpInlineConfirmation({
  title,
  description,
  confirmLabel,
  cancelLabel = 'Cancel',
  onConfirm,
  onCancel,
  destructive = false,
  pending = false,
  confirmDisabled = false,
  children,
  className,
}: McpInlineConfirmationProps) {
  return (
    <InlineSettingsSurface
      role="alertdialog"
      aria-modal="true"
      aria-labelledby="mcp-confirmation-title"
      aria-describedby="mcp-confirmation-description"
      onDismiss={onCancel}
      className={cn(
        'rounded-lg border border-fill-2 bg-card p-4 shadow-sm',
        className
      )}
    >
      <div className="flex items-start gap-3">
        <AlertTriangle
          size={16}
          strokeWidth={1.5}
          className="mt-0.5 shrink-0 text-(--status-warning-1)"
          aria-hidden
        />
        <div className="min-w-0 flex-1">
          <h3 id="mcp-confirmation-title" className="text-sm font-medium text-(--text-primary)">
            {title}
          </h3>
          <p id="mcp-confirmation-description" className="mt-1 text-xs text-(--text-secondary)">
            {description}
          </p>
          {children}
          <div className="mt-4 flex flex-wrap justify-end gap-2">
            {cancelLabel ? (
              <Button variant="outline" onClick={onCancel} disabled={pending} data-inline-settings-focus>
                {cancelLabel}
              </Button>
            ) : null}
            <Button
              variant={destructive ? 'destructive' : 'default'}
              onClick={onConfirm}
              disabled={pending || confirmDisabled}
            >
              {pending ? 'Working…' : confirmLabel}
            </Button>
          </div>
        </div>
      </div>
    </InlineSettingsSurface>
  )
}
