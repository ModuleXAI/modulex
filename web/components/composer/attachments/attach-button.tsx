'use client'

/**
 * Attach-files button (reference ChatClip trigger, v1 scope = upload only —
 * no screenshot capture): outline icon button opening the shared dropzone's
 * file picker.
 */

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
