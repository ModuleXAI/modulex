// Modified for the self-hosted version of ModuleX.
import 'server-only'
import { cookies } from 'next/headers'
import { cache } from 'react'
import { internalApi } from '@/lib/backend'

export const getCurrentUserToken = cache(async () => {
  const token = (await cookies()).get('mx_session')?.value
  return token?.startsWith('mx_session_') ? token : null
})

export const getBootstrap = cache(async () => {
  const token = await getCurrentUserToken()
  if (!token) return null
  const response = await fetch(`${internalApi()}/auth/bootstrap`, {
    headers: { Authorization: `Bearer ${token}` }, cache: 'no-store', redirect: 'error',
  })
  if (response.status === 401) return null
  if (!response.ok) throw new Error('Workspace unavailable')
  return await response.json() as {
    user: { id: string; email: string; username: string; role: string }
    organizations: { id: string }[]
    onboarding: unknown
  }
})

export const getCurrentUser = cache(async () => {
  const user = (await getBootstrap())?.user
  if (!user) return null
  const primaryEmailAddress = { emailAddress: user.email }
  return {
    ...user, firstName: user.username, fullName: user.username, lastName: '',
    emailAddresses: [primaryEmailAddress], primaryEmailAddress, imageUrl: '',
  }
})

export async function getCurrentUserId() {
  return (await getCurrentUser())?.id ?? null
}
