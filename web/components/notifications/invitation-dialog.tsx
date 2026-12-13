'use client'

import { useState } from 'react'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Loader2 } from 'lucide-react'
import { acceptInvitation, rejectInvitation } from '@/lib/api/notifications'
import { toast } from 'sonner'
import type { InvitationNotification } from '@/types/notification'

interface InvitationDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  invitation: InvitationNotification | null
  onSuccess?: () => void
}

export function InvitationDialog({ open, onOpenChange, invitation, onSuccess }: InvitationDialogProps) {
  const [accepting, setAccepting] = useState(false)
  const [rejecting, setRejecting] = useState(false)

  const handleClose = () => {
    onOpenChange(false)
  }

  const handleAccept = async () => {
    if (!invitation) return

    setAccepting(true)
    try {
      const response = await acceptInvitation(invitation.id)

      // The org name is nested at response.organization.name; response.message is
      // already a complete sentence, so use it as the fallback.
      const orgName = response.organization?.name
      toast.success('Invitation accepted', {
        description: orgName ? `You have joined ${orgName}` : response.message,
      })

      // Refresh organization list by triggering a re-fetch
      window.dispatchEvent(
        new CustomEvent('organization-changed', { detail: response.organization?.id })
      )

      onSuccess?.()
      handleClose()
    } catch (error: any) {
      const errorMessage = error?.message || 'Failed to accept invitation'
      toast.error('Failed to accept invitation', {
        description: errorMessage,
      })
    } finally {
      setAccepting(false)
    }
  }

  const handleReject = async () => {
    if (!invitation) return

    setRejecting(true)
    try {
      const response = await rejectInvitation(invitation.id)

      toast.success('Invitation rejected', {
        description: response.message,
      })

      onSuccess?.()
      handleClose()
    } catch (error: any) {
      const errorMessage = error?.message || 'Failed to reject invitation'
      toast.error('Failed to reject invitation', {
        description: errorMessage,
      })
    } finally {
      setRejecting(false)
    }
  }

  if (!invitation) return null

  const getRoleBadgeColor = (role: string) => {
    switch (role.toLowerCase()) {
      case 'admin':
        return 'bg-muted text-muted-foreground border-border hover:bg-fill-2'
      default:
        return 'bg-muted text-muted-foreground hover:bg-fill-2'
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleClose}>
      <DialogContent className="w-[calc(100vw-2rem)] sm:max-w-[340px] md:max-w-[360px] lg:max-w-[380px] xl:max-w-[400px] max-h-[calc(100dvh-3rem)] sm:max-h-[calc(100dvh-4rem)] overflow-y-auto p-3 sm:p-4 lg:p-4 xl:p-5">
        <DialogHeader>
          <div className="flex items-center gap-2">
            <div className="w-1.5 h-1.5 rounded-full bg-primary flex-shrink-0" />
            <DialogTitle className="text-xs sm:text-sm font-semibold">
              Organization invitation
            </DialogTitle>
          </div>
          <DialogDescription className="text-xs text-muted-foreground/80">
            You’ve been invited to join {invitation.organization_name}
          </DialogDescription>
        </DialogHeader>

        {/* Content */}
        <div className="space-y-2 sm:space-y-2.5 py-2.5 sm:py-3">
          {/* Organization Info - Compact Grid */}
          <div className="grid grid-cols-2 gap-1.5 sm:gap-2">
            {/* Organization */}
            <div className="col-span-2 p-1.5 sm:p-2 rounded border border-fill-2 bg-fill-3">
              <div className="text-xs text-muted-foreground mb-0.5">
                Organization
              </div>
              <div className="text-xs font-semibold truncate">
                {invitation.organization_name}
              </div>
            </div>

            {/* Role */}
            <div className="p-1.5 sm:p-2 rounded border border-fill-2 bg-fill-3">
              <div className="text-xs text-muted-foreground mb-0.5">
                Role
              </div>
              <div className={`inline-flex items-center px-1.5 py-0.5 rounded text-xs font-mono border ${getRoleBadgeColor(invitation.role)}`}>
                {invitation.role.charAt(0).toUpperCase() + invitation.role.slice(1)}
              </div>
            </div>

            {/* Date */}
            <div className="p-1.5 sm:p-2 rounded border border-fill-2 bg-fill-3">
              <div className="text-xs text-muted-foreground mb-0.5">
                Invited on
              </div>
              <div className="text-xs font-mono font-medium">
                {new Date(invitation.created_at).toLocaleDateString('en-US', {
                  month: 'short',
                  day: 'numeric',
                  year: 'numeric'
                })}
              </div>
            </div>

            {/* Invited By */}
            <div className="col-span-2 p-1.5 sm:p-2 rounded border border-fill-2 bg-fill-3">
              <div className="text-xs text-muted-foreground mb-0.5">
                Invited by
              </div>
              <div className="text-xs font-mono font-medium truncate">
                {invitation.invited_by_email}
              </div>
            </div>
          </div>

          {/* Custom Message - Always at bottom if exists */}
          {invitation.invitation_message && (
            <div className="p-1.5 sm:p-2 rounded border border-fill-2 bg-fill-3">
              <div className="text-xs text-muted-foreground mb-0.5">
                Message
              </div>
              <div className="text-xs text-foreground/80 leading-relaxed">
                “{invitation.invitation_message}”
              </div>
            </div>
          )}
        </div>

        {/* Footer Actions */}
        <DialogFooter className="flex flex-col-reverse sm:flex-row sm:justify-end gap-2 pt-2.5 sm:pt-3">
          <Button
            variant="outline"
            size="sm"
            onClick={handleReject}
            disabled={accepting || rejecting}
            className="h-7 sm:h-8 px-2.5 sm:px-3 text-xs w-full sm:w-auto"
          >
            {rejecting ? (
              <>
                <Loader2 size={14} strokeWidth={1.5} className="mr-1.5 motion-safe:animate-spin" aria-hidden="true" />
                Rejecting…
              </>
            ) : (
              'Decline'
            )}
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={handleAccept}
            disabled={accepting || rejecting}
            className="h-7 sm:h-8 px-2.5 sm:px-3 text-xs bg-fill-2 hover:bg-fill-1 w-full sm:w-auto"
          >
            {accepting ? (
              <>
                <Loader2 size={14} strokeWidth={1.5} className="mr-1.5 motion-safe:animate-spin" aria-hidden="true" />
                Accepting…
              </>
            ) : (
              'Accept Invitation'
            )}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
