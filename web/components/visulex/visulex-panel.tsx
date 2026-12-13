// Modified for the self-hosted version of ModuleX.
'use client'

import { Badge } from '@/components/ui/badge'
import { WorkflowGraph } from '@/components/visulex/workflow-graph'
import { statusDotClass } from '@/lib/status-styles'
import { cn } from '@/lib/utils'
import { ChevronDown, ChevronUp, X } from 'lucide-react'
import { useRef, useState } from 'react'
import { useVisulex } from './visulex-context'

interface VisulexPanelProps {
  className?: string
}

export function VisulexPanel({ className }: VisulexPanelProps) {
  const { state, close } = useVisulex()
  const [isCollapsed, setIsCollapsed] = useState(false)
  const containerRef = useRef<HTMLDivElement>(null)

  if (!state.schema || !state.isOpen) {
    return null
  }

  const handleToggleCollapse = () => {
    setIsCollapsed(!isCollapsed)
  }

  const handleClose = () => {
    setIsCollapsed(false)
    close()
  }

  return (
    <div
      ref={containerRef}
      className={cn(
        'flex flex-col bg-muted md:px-2 md:pt-2 md:pb-2 motion-safe:transition-[height] duration-300 ease-out',
        isCollapsed ? 'h-auto' : 'h-[30vh]',
        className
      )}
    >
      <div className="flex flex-col h-full bg-background rounded-xl md:border overflow-hidden">
        {/* Header */}
        <div className="relative z-50 flex items-center justify-between px-4 py-2.5 shrink-0">
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2">
              <div className="bg-muted p-1.5 rounded-md flex items-center gap-2">
                <div className="relative">
                  <div aria-hidden="true" className={cn("w-2 h-2 rounded-full motion-safe:animate-pulse", statusDotClass.success)} />
                  <div aria-hidden="true" className={cn("absolute inset-0 w-2 h-2 rounded-full motion-safe:animate-ping opacity-75", statusDotClass.success)} />
                </div>
              </div>
              <span className="text-sm font-medium">Visulex</span>
            </div>
            <div className="h-4 w-px bg-border/50" />
            <div className="flex items-center gap-2">
              <span className="text-xs text-muted-foreground">
                {state.schema.agent.name}
              </span>
              <Badge variant="success">{state.schema.agent.type}</Badge>
            </div>
          </div>

          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={handleToggleCollapse}
              className="p-1.5 rounded-md hover:bg-fill-2 transition-colors cursor-pointer"
              aria-label={isCollapsed ? 'Expand workflow' : 'Collapse workflow'}
              title={isCollapsed ? 'Show' : 'Hide'}
            >
              {isCollapsed ? (
                <ChevronDown size={16} strokeWidth={1.5} />
              ) : (
                <ChevronUp size={16} strokeWidth={1.5} />
              )}
            </button>
            <button
              type="button"
              onClick={handleClose}
              className="p-1.5 rounded-md hover:bg-fill-2 transition-colors cursor-pointer"
              aria-label="Close Visulex"
              title="Close"
            >
              <X size={16} strokeWidth={1.5} />
            </button>
          </div>
        </div>

        {/* Separator */}
        {!isCollapsed && (
          <div className="h-px bg-border/50" />
        )}

        {/* Content */}
        {!isCollapsed && (
          <div className="flex-1 overflow-hidden relative">
            <WorkflowGraph schema={state.schema} />
          </div>
        )}
      </div>
    </div>
  )
}
