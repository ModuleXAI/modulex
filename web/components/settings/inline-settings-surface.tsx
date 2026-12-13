'use client'

import { cn } from '@/lib/utils'
import * as React from 'react'

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(',')

function focusableElements(surface: HTMLElement): HTMLElement[] {
  return Array.from(surface.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
    element =>
      element.getAttribute('aria-hidden') !== 'true' &&
      !element.closest('[inert]') &&
      element.getClientRects().length > 0
  )
}

interface InlineSettingsSurfaceProps extends React.HTMLAttributes<HTMLElement> {
  onDismiss: () => void
}

export function InlineSettingsSurface({
  children,
  className,
  onDismiss,
  onKeyDown,
  ...props
}: InlineSettingsSurfaceProps) {
  const surfaceRef = React.useRef<HTMLElement>(null)
  const restoreFocusRef = React.useRef<HTMLElement | null>(null)

  React.useLayoutEffect(() => {
    const surface = surfaceRef.current
    if (!surface) return

    restoreFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null
    const initialFocus =
      surface.querySelector<HTMLElement>('[data-inline-settings-focus]') ??
      focusableElements(surface)[0] ??
      surface
    initialFocus.focus({ preventScroll: true })

    return () => {
      const restoreFocus = restoreFocusRef.current
      window.requestAnimationFrame(() => {
        if (restoreFocus?.isConnected) restoreFocus.focus({ preventScroll: true })
      })
    }
  }, [])

  const handleKeyDown = (event: React.KeyboardEvent<HTMLElement>) => {
    onKeyDown?.(event)
    if (event.defaultPrevented) return

    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      onDismiss()
      return
    }
    if (event.key !== 'Tab') return

    const surface = surfaceRef.current
    if (!surface) return
    const focusable = focusableElements(surface)
    if (focusable.length === 0) {
      event.preventDefault()
      surface.focus()
      return
    }

    const first = focusable[0]
    const last = focusable[focusable.length - 1]
    const active = document.activeElement
    if (event.shiftKey && (active === first || !surface.contains(active))) {
      event.preventDefault()
      last.focus()
    } else if (!event.shiftKey && (active === last || !surface.contains(active))) {
      event.preventDefault()
      first.focus()
    }
  }

  return (
    <section
      ref={surfaceRef}
      tabIndex={-1}
      className={cn('focus:outline-none', className)}
      onKeyDown={handleKeyDown}
      {...props}
    >
      {children}
    </section>
  )
}
