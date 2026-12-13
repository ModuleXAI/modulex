'use client'

import { usePathname } from 'next/navigation'
import { ReactNode } from 'react'

interface ConditionalSidebarProps {
  children: ReactNode
}

// Don't render the sidebar on the OAuth callback route — that route is the
// transient landing page during the Clerk OAuth round-trip and should not
// show app chrome.
export function ConditionalSidebar({ children }: ConditionalSidebarProps) {
  const pathname = usePathname()
  const isOAuthCallback = pathname?.startsWith('/oauth/callback')

  if (isOAuthCallback) {
    return null
  }

  return <>{children}</>
}
