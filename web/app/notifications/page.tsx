'use client'

import { NotificationsDialog } from '@/components/notifications/notifications-dialog'
import { HeadBar } from '@/components/shell/head-bar'
import { useRouter } from 'next/navigation'
import { useState } from 'react'

/**
 * Thin deep-link route (approved addendum): notifications live in a DIALOG,
 * triggered from the rail bell / avatar menu. This route keeps old links
 * alive by auto-opening the dialog over an empty content screen; closing it
 * returns home.
 */
export default function NotificationsPage() {
  const router = useRouter()
  const [open, setOpen] = useState(true)

  return (
    <>
      <HeadBar label="Notifications" showPanelButton={false} />
      <NotificationsDialog
        open={open}
        onOpenChange={next => {
          setOpen(next)
          if (!next) router.push('/')
        }}
      />
    </>
  )
}
