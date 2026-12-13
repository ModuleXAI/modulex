'use client'

import { type SettingsTab, useSettingsDialogStore } from '@/stores/settings-dialog-store'
import { useRouter } from 'next/navigation'
import { useEffect, useLayoutEffect, useRef } from 'react'

export function SettingsRouteBridge({
  tab,
  returnTo = '/',
}: {
  tab: SettingsTab
  returnTo?: string
}) {
  const router = useRouter()
  const isOpen = useSettingsDialogStore(state => state.isOpen)
  const openSettings = useSettingsDialogStore(state => state.openSettings)
  const wasOpenRef = useRef(false)

  useLayoutEffect(() => {
    openSettings(tab)
  }, [openSettings, tab])

  useEffect(() => {
    if (isOpen) {
      wasOpenRef.current = true
      return
    }
    if (wasOpenRef.current) router.replace(returnTo, { scroll: false })
  }, [isOpen, returnTo, router])

  useEffect(() => {
    const ownedPath = window.location.pathname
    return () => {
      window.requestAnimationFrame(() => {
        if (window.location.pathname === ownedPath) return
        const state = useSettingsDialogStore.getState()
        if (state.isOpen) state.closeSettings()
      })
    }
  }, [])

  return <span className="sr-only">Opening settings</span>
}
