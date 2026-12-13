'use client'

import { Drawer, DrawerContent, DrawerTitle } from '@/components/ui/drawer'
import { isMentionMenuOpen } from '@/components/ui/mention'
import { WorkflowRightPanel, type WorkflowRightPanelProps } from './workflow-right-panel'
import { VisuallyHidden } from '@radix-ui/react-visually-hidden'
import { cn } from '@/lib/utils'

interface WorkflowRightPanelDrawerProps extends WorkflowRightPanelProps {
  isOpen: boolean
  onOpenChange: (open: boolean) => void
}

export function WorkflowRightPanelDrawer({
  isOpen,
  onOpenChange,
  ...panelProps
}: WorkflowRightPanelDrawerProps) {
  return (
    <Drawer
      open={isOpen}
      onOpenChange={onOpenChange}
      modal={true}
      dismissible={true}
    >
      <DrawerContent
        className={cn(
          "p-0 max-h-[85dvh] h-[75dvh]",
          "rounded-t-xl",
          "focus:outline-hidden"
        )}
        onEscapeKeyDown={(event) => {
          if (isMentionMenuOpen()) event.preventDefault();
        }}
      >
        <DrawerTitle asChild>
          <VisuallyHidden>Workflow Panel</VisuallyHidden>
        </DrawerTitle>

        {/* Panel content - handle is rendered by DrawerContent */}
        <div className="flex-1 min-h-0 overflow-hidden">
          <WorkflowRightPanel {...panelProps} />
        </div>
      </DrawerContent>
    </Drawer>
  )
}
