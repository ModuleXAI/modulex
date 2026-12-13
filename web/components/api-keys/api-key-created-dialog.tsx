'use client'

import { useState, useRef, useEffect } from 'react'
import { Copy, Check, AlertTriangle } from 'lucide-react'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import type { CreateApiKeyResponse } from '@/types/api-keys'
import { toast } from 'sonner'
import { cn } from '@/lib/utils'

interface ApiKeyCreatedDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  apiKey: CreateApiKeyResponse | null
}

export function ApiKeyCreatedDialog({
  open,
  onOpenChange,
  apiKey,
}: ApiKeyCreatedDialogProps) {
  const [copied, setCopied] = useState(false)
  const copyTimeoutRef = useRef<NodeJS.Timeout | null>(null)

  // Cleanup timeout on unmount
  useEffect(() => {
    return () => {
      if (copyTimeoutRef.current) {
        clearTimeout(copyTimeoutRef.current)
      }
    }
  }, [])

  const handleCopy = async () => {
    if (!apiKey?.key) return

    try {
      await navigator.clipboard.writeText(apiKey.key)
      setCopied(true)
      toast.success('Copied to clipboard')
      // Clear any previous timeout
      if (copyTimeoutRef.current) {
        clearTimeout(copyTimeoutRef.current)
      }
      copyTimeoutRef.current = setTimeout(() => setCopied(false), 2000)
    } catch {
      toast.error('Failed to copy')
    }
  }

  const handleClose = () => {
    setCopied(false)
    onOpenChange(false)
  }

  return (
    <Dialog open={open} onOpenChange={handleClose}>
      <DialogContent className="sm:max-w-[420px] p-4">
        <DialogHeader className="pb-2">
          <DialogTitle className="text-sm font-semibold">API Key Created</DialogTitle>
          <DialogDescription className="text-xs text-muted-foreground">
            Copy your key now - it won&apos;t be shown again
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-3 py-2">
          {/* Warning */}
          <div className="flex items-start gap-2 p-2.5 rounded-md bg-(--status-warning-0) border border-(--status-warning-br)">
            <AlertTriangle size={14} strokeWidth={1.5} className="text-(--status-warning-1) mt-0.5 shrink-0" aria-hidden="true" />
            <p className="text-xs text-(--status-warning-1)">
              Store this key securely. You won&apos;t be able to see it again.
            </p>
          </div>

          {/* Key display */}
          <div
            role="group"
            aria-label="API key"
            className={cn(
              'group relative p-3 rounded-md transition-colors',
              'bg-fill-3 border border-fill-2',
              'hover:bg-fill-2',
              copied && 'border-(--status-success-br) bg-(--status-success-0)'
            )}
          >
            <div className="flex items-start justify-between gap-2">
              <code className="ph-no-capture text-xs font-mono break-all select-all leading-relaxed flex-1">
                {apiKey?.key}
              </code>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={handleCopy}
                aria-label={copied ? 'Copied' : 'Copy API key'}
                className={cn(
                  'h-6 w-6 p-0 shrink-0',
                  copied ? 'text-(--status-success-1)' : 'text-muted-foreground/50 hover:text-foreground'
                )}
              >
                {copied ? (
                  <Check size={14} strokeWidth={1.5} aria-hidden="true" />
                ) : (
                  <Copy size={14} strokeWidth={1.5} aria-hidden="true" />
                )}
              </Button>
            </div>
          </div>

          {/* Key info */}
          <div className="flex items-center gap-4 text-xs font-mono text-muted-foreground">
            <span>Name: <span className="text-foreground/80">{apiKey?.name}</span></span>
            <span>Rate: <span className="text-foreground/80">{apiKey?.rate_limit_per_minute}/min</span></span>
            {apiKey?.expires_at && (
              <span>
                Expires:{' '}
                <span className="text-foreground/80">
                  {new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(apiKey.expires_at))}
                </span>
              </span>
            )}
          </div>
        </div>

        <DialogFooter className="pt-2">
          <Button onClick={handleClose} className="h-8 px-4 text-xs">
            Done
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
