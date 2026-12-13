'use client'

import { memo } from 'react'
import { Check, Circle, Loader2, AlertCircle } from 'lucide-react'
import { cn } from '@/lib/utils'
import type { BuildStep } from '@/lib/types/composer'

interface ComposerBuildStepsProps {
  steps: BuildStep[]
}

export const ComposerBuildSteps = memo(function ComposerBuildSteps({
  steps,
}: ComposerBuildStepsProps) {
  if (steps.length === 0) return null

  return (
    <div className="flex items-center justify-center gap-1 py-2">
      {steps.map((step, index) => (
        <div key={step.id} className="flex items-center">
          <BuildStepIndicator step={step} />
          {index < steps.length - 1 && (
            <div
              className={cn(
                'w-6 h-0.5 mx-1',
                step.status === 'completed' ? 'bg-primary' : 'bg-muted'
              )}
            />
          )}
        </div>
      ))}
    </div>
  )
})

interface BuildStepIndicatorProps {
  step: BuildStep
}

function BuildStepIndicator({ step }: BuildStepIndicatorProps) {
  const getIcon = () => {
    switch (step.status) {
      case 'completed':
        return <Check size={14} strokeWidth={1.5} aria-hidden="true" />
      case 'running':
        return <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden="true" />
      case 'error':
        return <AlertCircle size={14} strokeWidth={1.5} aria-hidden="true" />
      default:
        return <Circle size={14} strokeWidth={1.5} />
    }
  }

  const getStyles = () => {
    switch (step.status) {
      case 'completed':
        return 'bg-primary text-primary-foreground'
      case 'running':
        return 'bg-primary/20 text-primary border-primary'
      case 'error':
        return 'bg-destructive/10 text-destructive border-destructive'
      default:
        return 'bg-muted text-muted-foreground'
    }
  }

  return (
    <div className="group relative flex flex-col items-center">
      <div
        className={cn(
          'h-6 w-6 rounded-full flex items-center justify-center',
          'border transition-colors',
          getStyles()
        )}
      >
        {getIcon()}
      </div>

      {/* Tooltip */}
      <div
        className={cn(
          'absolute -bottom-7 left-1/2 -translate-x-1/2',
          'px-2 py-1 rounded bg-popover text-popover-foreground',
          'text-xs whitespace-nowrap shadow-md',
          'opacity-0 group-hover:opacity-100 transition-opacity',
          'pointer-events-none z-10'
        )}
      >
        {step.name}
      </div>
    </div>
  )
}

export default ComposerBuildSteps
