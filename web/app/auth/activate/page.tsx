import { AuthScreen } from '@/components/auth/auth-screen'
import { LocalSignIn } from '@/components/auth/local-sign-in'
import { getUserIdSafe } from '@/lib/auth/safe-auth'
import { redirect } from 'next/navigation'

export const metadata = { title: 'Accept invitation' }

export default async function Activate() {
  if (await getUserIdSafe()) redirect('/')
  return <AuthScreen><LocalSignIn mode="register" returnTo="/" /></AuthScreen>
}
