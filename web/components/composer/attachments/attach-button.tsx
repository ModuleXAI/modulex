// Modified for the self-hosted version of ModuleX.
'use client'

/** The same local file picker handles both chat surfaces. */

import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { Paperclip } from 'lucide-react'

export function AttachButton({
  onClick,
  disabled,
}: {
  onClick: () => void
  disabled?: boolean
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          type="button"
          variant="outline"
          size="icon"
          aria-label="Attach files"
          onClick={onClick}
          disabled={disabled}
        >
          <Paperclip size={14} strokeWidth={1.5} aria-hidden />
        </Button>
      </TooltipTrigger>
      <TooltipContent side="top">Attach files</TooltipContent>
    </Tooltip>
  )
}
