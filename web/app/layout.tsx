// Modified for the self-hosted version of ModuleX.
import '@fontsource/inter/300.css'
import '@fontsource/inter/400.css'
import '@fontsource/inter/500.css'
import '@fontsource/inter/600.css'
import '@fontsource/inter/700.css'
import '@fontsource/jetbrains-mono/400.css'
import '@fontsource/jetbrains-mono/500.css'
import '@fontsource/jetbrains-mono/700.css'
import ArtifactRoot from '@/components/artifact/artifact-root'
import { ConditionalSidebar } from '@/components/conditional-sidebar'
import { CacheWarmer } from '@/components/cache-warmer'
import { LayoutVisibilityController } from '@/components/layout-visibility'
import { AppShell } from '@/components/shell/app-shell'
import { ThemeProvider } from '@/components/theme-provider'
import { Toaster } from '@/components/ui/sonner'
import { NotificationProvider } from '@/contexts/notification-context'
import { QueryProvider } from '@/components/query-provider'
import { MotionProvider } from '@/providers/MotionProvider'
import { OnboardingExperience } from '@/components/onboarding/onboarding-experience'
import { DeferredOnboarding } from '@/components/onboarding/onboarding-deferred'
import { OrganizationCookieSync } from '@/components/organization-cookie-sync'
import { getOrEnsureOrganization } from '@/lib/auth/server-organization'
import { LocalUserProvider } from '@/lib/auth/local-user'
import { getCurrentUser } from '@/lib/auth/get-current-user'
import { cn } from '@/lib/utils'
import { headers } from 'next/headers'
import type { Metadata, Viewport } from 'next'
import { Suspense } from 'react'
import './globals.css'

const title = 'ModuleX'
const description =
  'AI-native workflow automation — build, deploy, and operate AI agent workflows.'

export const metadata: Metadata = {
  title: {
    template: '%s · ModuleX',
    default: title
  },
  description,
  icons: {
    icon: [
      {
        url: '/modulex-logo.svg',
        media: '(prefers-color-scheme: dark)',
      },
      {
        url: '/modulex-logo-light.svg',
        media: '(prefers-color-scheme: light)',
      },
    ],
  },
  openGraph: {
    title,
    description
  },
  twitter: {
    title,
    description,
    card: 'summary_large_image'
  }
}

export const viewport: Viewport = {
  width: 'device-width',
  initialScale: 1
}

export default async function RootLayout({
  children
}: Readonly<{
  children: React.ReactNode
}>) {
  const { orgId, onboarding, onboardingDeferred } = await getOrEnsureOrganization()
  const nonce = (await headers()).get('x-nonce') ?? undefined
  const isAuthenticated = orgId !== null

  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        {/* One-shot stored-preference migration: the retired "deep-dark"
            theme became the default "dark" (role swap, 2026-07-17).
            next-themes' pre-paint script applies localStorage.theme as-is
            (no validation against the themes list), so an unmigrated value
            would stamp a class with no CSS and render light. Must run
            BEFORE next-themes' inline script — head precedes body in
            document order. Sunset once stored values have aged out. */}
        <script
          nonce={nonce}
          dangerouslySetInnerHTML={{
            __html:
              "try{localStorage.theme==='deep-dark'&&(localStorage.theme='dark')}catch(e){}"
          }}
        />
      </head>
      <body className={cn('min-h-dvh flex flex-col overflow-hidden font-sans antialiased')}><a href="#main-content" className="skip-link">Skip to content</a><LocalUserProvider user={await getCurrentUser()}>
          <ThemeProvider
            nonce={nonce}
            attribute="class"
            defaultTheme="system"
            themes={["light", "dark", "midnight", "system"]}
            enableSystem
            disableTransitionOnChange
          >
            <QueryProvider>
              <MotionProvider>
              <NotificationProvider>
                <LayoutVisibilityController />
              {isAuthenticated ? (
                <ConditionalSidebar>
                  <CacheWarmer />
                </ConditionalSidebar>
              ) : null}
              {/* Three-layer Sharp shell: tier-1 body → 68px transparent rail →
                  tier-2 rounded wrapper → per-section panel + tier-3 screens */}
              <AppShell isAuthenticated={isAuthenticated}>
                <main id="main-content" className="flex h-full w-full min-h-0 overflow-hidden">
                  <ArtifactRoot>{children}</ArtifactRoot>
                </main>
              </AppShell>
              <OrganizationCookieSync orgId={orgId} />
              {isAuthenticated ? (
                onboardingDeferred ? (
                  <Suspense fallback={null}>
                    <DeferredOnboarding />
                  </Suspense>
                ) : (
                  <OnboardingExperience onboarding={onboarding} />
                )
              ) : null}
              <Toaster />
              </NotificationProvider>
              </MotionProvider>
            </QueryProvider>
          </ThemeProvider>
        </LocalUserProvider></body>
    </html>
  );
}
