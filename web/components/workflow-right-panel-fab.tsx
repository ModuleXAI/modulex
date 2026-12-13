'use client'

import { PanelRight } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'

interface WorkflowRightPanelFABProps {
  onClick: () => void
  hasSelectedNode?: boolean
  hasOutputs?: boolean
  className?: string
}

export function WorkflowRightPanelFAB({
  onClick,
  hasSelectedNode = false,
  hasOutputs = false,
  className,
}: WorkflowRightPanelFABProps) {
  // Show indicator if there's a selected node or outputs
  const showIndicator = hasSelectedNode || hasOutputs

  return (
    <Button
      type="button"
      onClick={onClick}
      size="icon"
      className={cn(
        'fixed bottom-3 right-3 z-50',
        // Size and shape - more compact
        'h-9 w-9 rounded-md',
        // Visual style - subtle card-like appearance
        'bg-(--bg-overlay)',
        'text-foreground',
        'shadow-md hover:shadow-lg focus-visible:shadow-lg',
        'border border-fill-2',
        // Transitions
        'transition-[background-color,box-shadow,transform] duration-200 ease-out',
        className
      )}
      aria-label="Open panel"
    >
      <div className="relative">
        <PanelRight className="h-5 w-5" aria-hidden="true" />
        {showIndicator && (
          <span
            aria-hidden="true"
            className={cn(
              'absolute -top-0.5 -right-0.5',
              'h-2 w-2 rounded-full',
              'bg-primary',
              'motion-safe:animate-pulse'
            )}
          />
        )}
      </div>
    </Button>
  )
}
