'use client'

import { useOrganizationGuard } from '@/hooks/use-organization-guard'
import { IconLogo } from '@/components/ui/icons'
import { usePathname } from 'next/navigation'

interface OrganizationGuardProps {
  children: React.ReactNode
}

/**
 * Animated logo with a subtle fill effect for loading states.
 * Uses a layered approach with a dimmed base and animated overlay.
 */
function AnimatedLogoLoader() {
  return (
    <>
      <style>
        {`
          @keyframes logoFillUp {
            0% {
              clip-path: inset(100% 0 0 0);
              opacity: 0.4;
            }
            70% {
              clip-path: inset(0% 0 0 0);
              opacity: 0.9;
            }
            100% {
              clip-path: inset(0% 0 0 0);
              opacity: 0.9;
            }
          }
        `}
      </style>
      <div className="relative size-14">
        {/* Base logo - dimmed outline effect */}
        <IconLogo
          className="absolute inset-0 size-14 opacity-15"
        />

        {/* Animated fill overlay - fills from bottom to top, then resets */}
        <div
          className="absolute inset-0 overflow-hidden"
          style={{
            animation: 'logoFillUp 1s ease-out infinite',
          }}
        >
          <IconLogo
            className="size-14"
          />
        </div>
      </div>
    </>
  )
}

/**
 * Full-screen loading overlay shown while checking organization status.
 * Covers the entire viewport to prevent flash of app content.
 */
function FullScreenLoading() {
  return (
    <div className="fixed inset-0 z-100 flex items-center justify-center bg-background">
      <AnimatedLogoLoader />
    </div>
  )
}

// Holds a full-screen loader until React Query resolves the user's
// organizations. The root layout server-side has already ensured the user has
// at least one org, so this is a brief client-side hold during the initial
// query hydration (and a safety net if the query errors).
export { AnimatedLogoLoader }

export function OrganizationGuard({ children }: OrganizationGuardProps) {
  const pathname = usePathname()

  // The guard exists to keep authenticated app routes from flashing
  // unbound chrome before an org loads. /auth/* is the path that
  // produces a session in the first place, and /accept-invitation is a
  // public entry point whose whole job runs before the user has an org
  // (a brand-new invitee). Both must render their own content rather than
  // the org-loading splash.
  const isBypassedRoute =
    pathname?.startsWith('/auth') ||
    pathname?.startsWith('/accept-invitation') ||
    // Dev-only preview harnesses (404 in production) render without an org.
    pathname?.startsWith('/dev/')

  // The early return below only skips rendering — the query must ALSO be
  // disabled, or it still fires on unauthenticated routes (a guaranteed 401
  // whose token wait used to race Clerk's own initialization on /auth/login).
  const { isLoading, hasOrganization } = useOrganizationGuard({ enabled: !isBypassedRoute })

  if (isBypassedRoute) {
    return <>{children}</>
  }

  if (isLoading || !hasOrganization) {
    return <FullScreenLoading />
  }

  return <>{children}</>
}
