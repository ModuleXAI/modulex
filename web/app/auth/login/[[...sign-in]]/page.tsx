// Modified for the self-hosted version of ModuleX.
import { AuthScreen } from '@/components/auth/auth-screen'
import { LocalSignIn } from '@/components/auth/local-sign-in'
import { getUserIdSafe } from '@/lib/auth/safe-auth'
import { internalApi } from '@/lib/backend'
import { sanitizeReturnPath } from '@/lib/utils/safe-redirect'
import { redirect } from 'next/navigation'

export const metadata = { title: 'Sign in' }

export default async function Page({
  searchParams,
}: {
  searchParams: Promise<{ redirect_url?: string | string[] }>
}) {
  const params = await searchParams
  const raw = Array.isArray(params.redirect_url) ? params.redirect_url[0] : params.redirect_url
  const returnTo = sanitizeReturnPath(raw) ?? '/'
  if (await getUserIdSafe()) redirect(returnTo)

  const response = await fetch(`${internalApi()}/local/status`, { cache: 'no-store' })
  if (!response.ok) throw new Error('Local API unavailable')
  const { needsSetup } = await response.json()
  return (
    <AuthScreen>
      {needsSetup ? (
        <div className="space-y-3 text-white">
          <h1 className="text-2xl font-semibold">Setup pending</h1>
          <p className="text-sm text-neutral-400">Your administrator needs to finish setting up ModuleX on the host.</p>
        </div>
      ) : <LocalSignIn mode="login" returnTo={returnTo} />}
    </AuthScreen>
  )
}
