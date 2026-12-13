'use client'

import { createContext, useContext, type ReactNode } from 'react'
import type { getCurrentUser } from './get-current-user'
import { clearTokenCache } from './token-cache'

type User = Awaited<ReturnType<typeof getCurrentUser>>
const Context = createContext<User>(null)

export function LocalUserProvider({ user, children }: { user: User; children: ReactNode }) {
  return <Context.Provider value={user}>{children}</Context.Provider>
}

export function useUser() {
  const user = useContext(Context)
  return { user, isLoaded: true, isSignedIn: Boolean(user) }
}

async function signOut(after?: () => void) {
  const result = await fetch('/backend/local/logout', { method: 'POST', credentials: 'same-origin' })
  if (!result.ok) throw new Error('Sign out failed. Please retry.')
  clearTokenCache()
  document.cookie = 'selected_organization_id=; Max-Age=0; Path=/; SameSite=Lax'
  const theme = localStorage.getItem('theme')
  sessionStorage.clear()
  localStorage.clear()
  if (theme) localStorage.setItem('theme', theme)
  if (after) after()
  else window.location.replace('/auth/login')
}

export function useLocalSession() {
  return { signOut }
}
