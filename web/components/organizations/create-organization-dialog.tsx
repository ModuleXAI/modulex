// Modified for the self-hosted version of ModuleX.
'use client'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { organizationsAPI, type Organization } from '@/lib/api/organizations'
import { setCookie } from '@/lib/utils/cookies'
import { cn } from '@/lib/utils'
import { motion, useReducedMotion } from 'motion/react'
import { ArrowRight, Building2, Info, Loader2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { track } from '@/lib/analytics'

const MAX_NAME_LENGTH = 40

interface CreateOrganizationDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  onSuccess?: (organization: Organization) => void
}

const STORAGE_KEY = 'modulex_selected_organization'

function storeOrganization(org: Organization) {
  if (typeof window === 'undefined') return
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify({
      id: org.id,
      slug: org.slug,
      name: org.name,
      domain: org.domain,
    }))
    window.localStorage.setItem('current-organization-id', org.id)
  } catch {}
}

export function CreateOrganizationDialog({
  open,
  onOpenChange,
  onSuccess,
}: CreateOrganizationDialogProps) {
  const shouldReduceMotion = useReducedMotion()

  const [orgName, setOrgName] = useState('')
  const [creating, setCreating] = useState(false)

  // Reset form when dialog closes
  useEffect(() => {
    if (!open) {
      const timer = setTimeout(() => {
        setOrgName('')
        setCreating(false)
      }, 200)
      return () => clearTimeout(timer)
    }
  }, [open])

  const handleClose = () => {
    onOpenChange(false)
  }

  const handleCreateOrg = async () => {
    const name = orgName.trim()

    if (!name) {
      toast.error('Please enter an organization name')
      return
    }

    if (name.length > MAX_NAME_LENGTH) {
      toast.error(`Organization name must be ${MAX_NAME_LENGTH} characters or less`)
      return
    }

    setCreating(true)
    try {
      const { organization } = await organizationsAPI.create({ name })

      // The backend auto-seeds new orgs with a default workflow + ModuleX-key
      // credentials, so creation is the only step. Announce the org switch so
      // the app routes home and reloads org-scoped stores.
      storeOrganization(organization)
      try {
        setCookie('selected_organization_id', organization.id)
      } catch {}

      window.dispatchEvent(
        new CustomEvent('organization-changed', { detail: organization.id })
      )

      track('organization_created', { org_name: organization.name })
      onSuccess?.(organization)
      handleClose()

      toast.success('Organization created', {
        description: `You're now working in ${organization.name}`,
      })
    } catch (error: any) {
      toast.error('Failed to create organization', {
        description: error.message,
      })
    } finally {
      setCreating(false)
    }
  }

  const trimmedName = orgName.trim()
  const nearLimit = MAX_NAME_LENGTH - orgName.length <= 5

  return (
    <Dialog open={open} onOpenChange={handleClose}>
      <DialogContent className="w-[calc(100vw-2rem)] sm:max-w-[440px] max-h-[calc(100dvh-3rem)] overflow-y-auto p-0">
        <form
          className="p-5 sm:p-6"
          onSubmit={(e) => {
            e.preventDefault()
            handleCreateOrg()
          }}
        >
          {/* Hero */}
          <motion.div
            className="flex justify-center pb-4"
            initial={shouldReduceMotion ? false : { opacity: 0, scale: 0.9 }}
            animate={shouldReduceMotion ? {} : { opacity: 1, scale: 1 }}
            transition={{ duration: 0.25, ease: [0.16, 1, 0.3, 1] }}
          >
            <div className="flex h-11 w-11 items-center justify-center rounded-xl border border-primary/15 bg-primary/10">
              <Building2 size={16} strokeWidth={1.5} className="text-primary" />
            </div>
          </motion.div>

          <DialogHeader className="items-center space-y-1 pb-5 text-center sm:text-center">
            <DialogTitle className="text-base font-semibold">
              Create organization
            </DialogTitle>
            <DialogDescription className="text-xs text-muted-foreground">
              Set up a new workspace for your team
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="org-name" className="text-xs font-medium">
                Organization name
                <span className="text-destructive" aria-hidden="true"> *</span>
              </Label>
              <div className="relative">
                <Input
                  id="org-name"
                  name="organization"
                  autoComplete="organization"
                  placeholder="My Organization"
                  value={orgName}
                  onChange={(e) => setOrgName(e.target.value.slice(0, MAX_NAME_LENGTH))}
                  className="h-10 pr-14 text-sm"
                  autoFocus
                  required
                  maxLength={MAX_NAME_LENGTH}
                />
                <span
                  className={cn(
                    'absolute right-3 top-1/2 -translate-y-1/2 text-xs tabular-nums',
                    nearLimit ? 'font-medium text-foreground' : 'text-muted-foreground'
                  )}
                  aria-hidden="true"
                >
                  {orgName.length}/{MAX_NAME_LENGTH}
                </span>
              </div>
            </div>

            {/* Info */}
            <div className="flex items-start gap-2.5 rounded-lg border border-fill-2 bg-fill-3 p-3">
              <Info size={14} strokeWidth={1.5} className="mt-0.5 shrink-0 text-muted-foreground" aria-hidden="true" />
              <p className="text-xs leading-relaxed text-muted-foreground">
                Each organization has its own
                workspaces, integrations, and team members.
              </p>
            </div>
          </div>

          <DialogFooter className="flex flex-col-reverse gap-2 pt-6 sm:flex-row sm:justify-end">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={handleClose}
              disabled={creating}
              className="h-9 w-full px-3 text-xs sm:w-auto"
            >
              Cancel
            </Button>
            <Button
              type="submit"
              size="sm"
              disabled={!trimmedName || creating}
              className="h-9 w-full gap-1.5 px-4 text-xs sm:w-auto"
            >
              {creating ? (
                <>
                  <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden="true" />
                  Creating…
                </>
              ) : (
                <>
                  Create
                  <ArrowRight size={14} strokeWidth={2} aria-hidden="true" />
                </>
              )}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
