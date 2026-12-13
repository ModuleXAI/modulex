// Modified for the self-hosted version of ModuleX.
'use client'

import { useUser, useLocalSession } from '@/lib/auth/local-user'
import { Loader2 } from 'lucide-react'
import { useRouter, useSearchParams } from 'next/navigation'
import * as React from 'react'
import { Suspense } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { clearTokenCache } from '@/lib/auth/token-cache'
import { acceptInvitation } from '@/lib/api/notifications'
import { classifyInvitationError } from '@/lib/invitations/accept-error'
import { switchToOrganization } from '@/lib/utils/organization'

export const dynamic = 'force-dynamic'

// invitation_id is a plain UUID (security is email-bound, not token-bound).
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

const REDIRECT_DELAY_MS = 1400

type Tone = 'loading' | 'success' | 'error' | 'info'

interface Action {
  label: string
  onClick: () => void
}

interface ViewModel {
  tone: Tone
  title: string
  description?: string
  hint?: string
  primary?: Action
  secondary?: Action
}

function AcceptInvitationContent() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const { isLoaded, isSignedIn, user } = useUser()
  const { signOut } = useLocalSession()

  const invitationId = (searchParams.get('invitation_id') ?? '').trim() || null
  const validId = !!invitationId && UUID_RE.test(invitationId)
  const email = user?.primaryEmailAddress?.emailAddress ?? null

  const returnPath = invitationId
    ? `/accept-invitation?invitation_id=${encodeURIComponent(invitationId)}`
    : '/accept-invitation'
  const signInHref = `/auth/login?redirect_url=${encodeURIComponent(returnPath)}`
  const signUpHref = `/auth/sign-up?redirect_url=${encodeURIComponent(returnPath)}`

  const [view, setView] = React.useState<ViewModel>({ tone: 'loading', title: 'Checking your invitation…' })
  const [retryToken, setRetryToken] = React.useState(0)
  const processedRef = React.useRef(false)
  const redirectTimer = React.useRef<ReturnType<typeof setTimeout> | null>(null)
  // Guards setState against a true unmount only. A per-effect-run flag would be
  // flipped by StrictMode's simulated unmount and silently drop the POST result
  // (processedRef blocks the remount from re-arming), hanging the loading view.
  const mountedRef = React.useRef(true)

  const goToDashboard = React.useCallback(() => {
    router.push('/')
    router.refresh()
  }, [router])

  const triggerRetry = React.useCallback(() => {
    processedRef.current = false
    setRetryToken((t) => t + 1)
  }, [])

  React.useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      if (redirectTimer.current) clearTimeout(redirectTimer.current)
    }
  }, [])

  React.useEffect(() => {
    const scheduleDashboard = () => {
      redirectTimer.current = setTimeout(() => {
        router.push('/')
        router.refresh()
      }, REDIRECT_DELAY_MS)
    }

    if (!validId) {
      setView({
        tone: 'error',
        title: 'Invalid invitation link',
        description:
          'This invitation link is missing or malformed. Ask the workspace admin to send a new one.',
        primary: { label: isSignedIn ? 'Go to dashboard' : 'Go to ModuleX', onClick: goToDashboard },
      })
      return
    }

    if (!isLoaded) return

    if (!isSignedIn) {
      setView({
        tone: 'info',
        title: "You've been invited",
        description: 'Sign in or create an account to accept your invitation and join the workspace.',
        primary: { label: 'Create account', onClick: () => router.push(signUpHref) },
        secondary: { label: 'Sign in', onClick: () => router.push(signInHref) },
      })
      return
    }

    if (processedRef.current) return
    processedRef.current = true

    setView({ tone: 'loading', title: 'Joining the workspace…' })

    acceptInvitation(invitationId!)
      .then((res) => {
        if (!mountedRef.current) return
        const org = res.organization
        if (org) {
          switchToOrganization({ id: org.id, slug: org.slug, name: org.name, role: res.role ?? null })
        }
        toast.success('Invitation accepted', {
          description: org ? `You joined ${org.name}` : res.message,
        })
        setView({
          tone: 'success',
          title: org ? `You joined ${org.name}` : 'Invitation accepted',
          description: 'Taking you to your workspace…',
          hint: 'Redirecting…',
        })
        scheduleDashboard()
      })
      .catch((err) => {
        if (!mountedRef.current) return
        const c = classifyInvitationError(err)

        switch (c.kind) {
          case 'wrong-account':
            setView({
              tone: 'error',
              title: 'Wrong account',
              description: email
                ? `This invitation was sent to a different email address. You're signed in as ${email}.`
                : "This invitation was sent to a different email address than the one you're signed in with.",
              // Hard-navigate (not Clerk's SPA redirect) so clerk-js reinitializes on a
              // fresh document, and drop the signed-out user's cached JWT so the next
              // account's requests can't be authenticated as the previous one.
              primary: {
                label: 'Sign out & switch account',
                onClick: () =>
                  void signOut(() => {
                    clearTokenCache()
                    window.location.href = signInHref
                  }),
              },
              secondary: { label: 'Go to dashboard', onClick: goToDashboard },
            })
            break

          case 'already-member':
            setView({
              tone: 'success',
              title: "You're already a member",
              description: 'Taking you to your workspace…',
              hint: 'Redirecting…',
            })
            scheduleDashboard()
            break

          case 'no-longer-pending':
            if (c.invitationStatus === 'accepted') {
              setView({
                tone: 'success',
                title: 'Already accepted',
                description: 'This invitation has already been accepted. Taking you to your dashboard…',
                hint: 'Redirecting…',
              })
              scheduleDashboard()
            } else {
              const s = c.invitationStatus
              const reason =
                s === 'expired'
                  ? 'This invitation has expired'
                  : s === 'canceled' || s === 'cancelled'
                    ? 'This invitation was canceled'
                    : s === 'rejected'
                      ? 'This invitation was declined'
                      : 'This invitation is no longer available'
              setView({
                tone: 'error',
                title: 'Invitation unavailable',
                description: `${reason}. Ask the workspace admin to send a new one.`,
                primary: { label: 'Go to dashboard', onClick: goToDashboard },
              })
            }
            break

          case 'not-found':
            setView({
              tone: 'error',
              title: 'Invitation not found',
              description: 'This invitation link is invalid or has expired. Ask the workspace admin to send a new one.',
              primary: { label: 'Go to dashboard', onClick: goToDashboard },
            })
            break

          case 'seat-limit':
          case 'teammates-not-allowed':
            setView({
              tone: 'error',
              title: "This workspace can't add you right now",
              description: `${c.message} This is a limit on the inviting workspace's plan — reach out to the person who invited you.`,
              primary: { label: 'Go to dashboard', onClick: goToDashboard },
            })
            break

          case 'not-registered':
            // The auth gate above guarantees a live Clerk session here, so a
            // brand-new account's backend user row just isn't provisioned yet.
            // Redirecting to sign-up would bounce straight back (userId is set)
            // and loop — offer a user-driven retry instead.
            setView({
              tone: 'info',
              title: 'Finishing account setup',
              description:
                "We're getting your account ready — this can take a moment for a brand-new account. Try again in a few seconds.",
              primary: { label: 'Try again', onClick: triggerRetry },
              secondary: { label: 'Go to dashboard', onClick: goToDashboard },
            })
            break

          default:
            setView({
              tone: 'error',
              title: 'Something went wrong',
              description: c.message,
              primary: { label: 'Try again', onClick: triggerRetry },
              secondary: { label: 'Go to dashboard', onClick: goToDashboard },
            })
        }
      })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isLoaded, isSignedIn, validId, invitationId, retryToken])

  return <StatusScreen view={view} />
}

function StatusScreen({ view }: { view: ViewModel }) {
  return (
    <div className="h-full min-h-0 flex-1 flex items-center justify-center p-6">
      <div className="max-w-md w-full space-y-6 text-center" aria-live="polite" aria-atomic="true">
        <StatusIcon tone={view.tone} />
        <div className="space-y-2">
          <h1 className="text-xl font-semibold text-foreground">{view.title}</h1>
          {view.description && <p className="text-sm text-muted-foreground">{view.description}</p>}
        </div>
        {(view.primary || view.secondary) && (
          <div className="flex flex-col sm:flex-row sm:justify-center gap-2 pt-1">
            {view.primary && (
              <Button onClick={view.primary.onClick} className="w-full sm:w-auto">
                {view.primary.label}
              </Button>
            )}
            {view.secondary && (
              <Button variant="outline" onClick={view.secondary.onClick} className="w-full sm:w-auto">
                {view.secondary.label}
              </Button>
            )}
          </div>
        )}
        {view.hint && <p className="text-xs text-muted-foreground">{view.hint}</p>}
      </div>
    </div>
  )
}

function StatusIcon({ tone }: { tone: Tone }) {
  if (tone === 'loading') {
    return (
      <Loader2
        role="status"
        aria-label="Loading"
        size={48}
        strokeWidth={1.5}
        className="motion-safe:animate-spin text-primary mx-auto"
      />
    )
  }

  const isError = tone === 'error'
  return (
    <div
      className={
        isError
          ? 'w-16 h-16 rounded-full bg-(--status-danger-0) flex items-center justify-center mx-auto'
          : 'w-16 h-16 rounded-full bg-primary/10 flex items-center justify-center mx-auto'
      }
    >
      <svg
        aria-hidden="true"
        className={isError ? 'w-8 h-8 text-(--status-danger-1)' : 'w-8 h-8 text-primary'}
        fill="none"
        stroke="currentColor"
        strokeWidth={1.5}
        strokeLinecap="round"
        strokeLinejoin="round"
        viewBox="0 0 24 24"
      >
        {tone === 'success' && <path d="M5 13l4 4L19 7" />}
        {tone === 'info' && (
          <>
            <rect width="20" height="16" x="2" y="4" rx="2" />
            <path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7" />
          </>
        )}
        {isError && (
          <>
            <path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
            <path d="M12 9v4" />
            <path d="M12 17h.01" />
          </>
        )}
      </svg>
    </div>
  )
}

export default function AcceptInvitationPage() {
  return (
    <Suspense
      fallback={
        <div className="h-full min-h-0 flex-1 flex items-center justify-center">
          <Loader2 role="status" aria-label="Loading" size={48} strokeWidth={1.5} className="motion-safe:animate-spin text-primary" />
        </div>
      }
    >
      <AcceptInvitationContent />
    </Suspense>
  )
}
