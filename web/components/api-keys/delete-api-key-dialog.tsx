'use client'

import { Loader2, AlertTriangle } from 'lucide-react'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { useRevokeApiKey } from '@/hooks/use-api-keys-query'
import type { ApiKey } from '@/types/api-keys'

interface DeleteApiKeyDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  apiKey: ApiKey | null
  onSuccess: () => void
}

export function DeleteApiKeyDialog({
  open,
  onOpenChange,
  apiKey,
  onSuccess,
}: DeleteApiKeyDialogProps) {
  const revokeMutation = useRevokeApiKey()

  const handleDelete = () => {
    if (!apiKey) return
    revokeMutation.mutate(apiKey.id, {
      onSuccess: () => {
        onSuccess()
        onOpenChange(false)
      },
    })
  }

  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent className="sm:max-w-[400px]">
        <AlertDialogHeader>
          <AlertDialogTitle className="text-sm font-semibold flex items-center gap-2">
            <AlertTriangle size={16} strokeWidth={1.5} className="text-(--status-danger-1)" aria-hidden="true" />
            Revoke API key?
          </AlertDialogTitle>
          <AlertDialogDescription className="text-xs text-muted-foreground/80">
            This action cannot be undone. The key will immediately stop working.
          </AlertDialogDescription>
        </AlertDialogHeader>

        <div className="py-4">
          <div className="p-3 rounded-lg border border-(--status-danger-br) bg-(--status-danger-0)">
            <p className="text-xs">
              Are you sure you want to revoke <strong className="text-foreground">{apiKey?.name}</strong>?
            </p>
            <p className="text-xs text-muted-foreground mt-1.5">
              Key: {apiKey?.masked_key}
            </p>
          </div>
        </div>

        <AlertDialogFooter className="flex flex-col-reverse sm:flex-row gap-2">
          <AlertDialogCancel disabled={revokeMutation.isPending} className="h-8 text-xs">
            Cancel
          </AlertDialogCancel>
          <AlertDialogAction
            disabled={revokeMutation.isPending}
            onClick={(e) => {
              e.preventDefault()
              handleDelete()
            }}
            className="h-8 text-xs bg-destructive text-destructive-foreground hover:bg-destructive/90"
          >
            {revokeMutation.isPending && <Loader2 size={14} strokeWidth={1.5} className="mr-2 motion-safe:animate-spin" aria-hidden="true" />}
            Revoke key
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
