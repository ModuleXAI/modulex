'use client'

import { usePathname } from 'next/navigation'
import { useEffect } from 'react'

// Hide the sidebar and header on the OAuth callback route by toggling a body
// class and zeroing the sidebar width CSS vars.
export function LayoutVisibilityController() {
  const pathname = usePathname()
  const shouldHideChrome = pathname?.startsWith('/oauth/callback') ?? false

  useEffect(() => {
    // Find the sidebar wrapper element
    const sidebarWrapper = document.querySelector('.group\\/sidebar-wrapper') as HTMLElement

    if (shouldHideChrome) {
      document.body.classList.add('hide-app-chrome')

      // Override sidebar CSS variables to 0
      if (sidebarWrapper) {
        sidebarWrapper.style.setProperty('--sidebar-width', '0px')
        sidebarWrapper.style.setProperty('--sidebar-width-icon', '0px')
      }
    } else {
      document.body.classList.remove('hide-app-chrome')

      // Restore sidebar CSS variables
      if (sidebarWrapper) {
        sidebarWrapper.style.setProperty('--sidebar-width', '16rem')
        sidebarWrapper.style.setProperty('--sidebar-width-icon', '3rem')
      }
    }

    return () => {
      document.body.classList.remove('hide-app-chrome')
      // Restore on cleanup
      if (sidebarWrapper) {
        sidebarWrapper.style.setProperty('--sidebar-width', '16rem')
        sidebarWrapper.style.setProperty('--sidebar-width-icon', '3rem')
      }
    }
  }, [shouldHideChrome])

  return null
}
