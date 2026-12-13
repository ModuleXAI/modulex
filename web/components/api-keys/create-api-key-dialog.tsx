'use client'

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { CreateApiKeyForm } from '@/components/api-keys/create-api-key-form'
import type { CreateApiKeyResponse } from '@/types/api-keys'

interface CreateApiKeyDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  onSuccess: (response: CreateApiKeyResponse) => void
}

export function CreateApiKeyDialog({
  open,
  onOpenChange,
  onSuccess,
}: CreateApiKeyDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[480px] flex max-h-[calc(100dvh-6rem)] flex-col gap-0 overflow-hidden p-0">
        <DialogHeader className="px-5 pt-5 pb-3 text-left shrink-0">
          <DialogTitle className="text-base font-semibold">
            Create API key
          </DialogTitle>
          <DialogDescription className="text-xs text-muted-foreground">
            Generate a new key for programmatic access to the API
          </DialogDescription>
        </DialogHeader>

        <CreateApiKeyForm
          onSuccess={(response) => {
            onSuccess(response)
            onOpenChange(false)
          }}
          onCancel={() => onOpenChange(false)}
        />
      </DialogContent>
    </Dialog>
  )
}
