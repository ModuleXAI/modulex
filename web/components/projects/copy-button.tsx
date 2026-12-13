'use client'

import { Check, Copy } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { useCopyToClipboard } from '@/lib/hooks/use-copy-to-clipboard'

export function CopyButton({
  value,
  label,
  disabled,
}: {
  value: string
  /** Names what is being copied, for the tooltip-less aria-label. */
  label: string
  disabled?: boolean
}) {
  const { isCopied, copyToClipboard } = useCopyToClipboard({ timeout: 2000 })

  return (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      aria-label={`Copy ${label}`}
      disabled={disabled || !value}
      onClick={() => {
        copyToClipboard(value)
        toast.success('Copied to clipboard')
      }}
    >
      {isCopied ? (
        <Check size={14} strokeWidth={1.5} aria-hidden="true" />
      ) : (
        <Copy size={14} strokeWidth={1.5} aria-hidden="true" />
      )}
    </Button>
  )
}
