'use client'

import { Settings, Sparkles, History, PanelRightOpen } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import type { RightPanelTab } from './workflow-right-panel'

export type { RightPanelTab } from './workflow-right-panel'

interface WorkflowRightPanelCollapsedProps {
  onExpand: (tab?: RightPanelTab) => void
  hasSelectedNode?: boolean
  hasOutputs?: boolean
  activeTab?: RightPanelTab
  className?: string
}

export function WorkflowRightPanelCollapsed({
  onExpand,
  hasSelectedNode = false,
  hasOutputs = false,
  activeTab = 'inspector',
  className,
}: WorkflowRightPanelCollapsedProps) {
  const tabs = [
    {
      id: 'inspector' as const,
      icon: Settings,
      label: 'Config',
      hasIndicator: hasSelectedNode,
    },
    {
      id: 'chat' as const,
      icon: Sparkles,
      label: 'Composer',
      hasIndicator: false,
    },
    {
      id: 'runs' as const,
      icon: History,
      label: 'Runs',
      hasIndicator: hasOutputs,
    },
  ]

  return (
    <div className={cn('flex flex-col h-full bg-background', className)}>
      {/* Expand button at top */}
      <div className="p-1.5 border-b border-border flex justify-center">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label="Expand panel"
          onClick={() => onExpand()}
          className="h-7 w-7"
        >
          <PanelRightOpen className="h-3.5 w-3.5" aria-hidden="true" />
        </Button>
      </div>

      {/* Tab icons */}
      <div className="flex flex-col items-center gap-0.5 p-1.5">
        {tabs.map((tab) => {
          const Icon = tab.icon
          const isActive = activeTab === tab.id

          return (
            <Tooltip key={tab.id}>
              <TooltipTrigger asChild>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={`Open ${tab.label}`}
                  aria-current={isActive ? 'page' : undefined}
                  onClick={() => onExpand(tab.id)}
                  className={cn(
                    'h-7 w-7 relative',
                    isActive && 'bg-accent'
                  )}
                >
                  <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                  {tab.hasIndicator && (
                    <span aria-hidden="true" className="absolute top-0.5 right-0.5 h-1.5 w-1.5 rounded-full bg-primary" />
                  )}
                </Button>
              </TooltipTrigger>
              <TooltipContent side="left">{tab.label}</TooltipContent>
            </Tooltip>
          )
        })}
      </div>
    </div>
  )
}
