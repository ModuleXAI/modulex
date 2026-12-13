'use client'

import { useEffect } from 'react'
import { getCookie, setCookie } from '@/lib/utils/cookies'

interface Props {
  orgId: string | null
}

// Mirrors a server-resolved organization id into the `selected_organization_id`
// cookie that downstream API route proxies and client components read. Only
// runs when the cookie is missing or differs, which is essentially the first
// page load after a brand-new sign-up. Dispatches `organization-changed` so
// listeners (chat history, SSE) refresh against the newly known org.
export function OrganizationCookieSync({ orgId }: Props) {
  useEffect(() => {
    if (!orgId) return
    if (getCookie('selected_organization_id') === orgId) return
    setCookie('selected_organization_id', orgId)
    window.dispatchEvent(new CustomEvent('organization-changed', { detail: orgId }))
  }, [orgId])

  return null
}
