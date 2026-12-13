"use client"

import { Loader2 } from 'lucide-react'
import { useRouter, useSearchParams } from 'next/navigation'
import * as React from 'react'
import { Suspense } from 'react'
import { toast } from 'sonner'

import { ROUTES } from '@/lib/routes'
import type { OAuthCallbackResultMessage } from '@/types/credentials'

export const dynamic = 'force-dynamic'

function OAuthCallbackContent() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const [status, setStatus] = React.useState<'loading' | 'success' | 'error'>('loading')
  const [message, setMessage] = React.useState<string>('Completing OAuth flow…')
  const [integrationLabel, setIntegrationLabel] = React.useState<string>('Integration')
  const isPopup = typeof window !== 'undefined' && !!window.opener
  const redirectTimeoutRef = React.useRef<NodeJS.Timeout | null>(null)
  const closeTimeoutRef = React.useRef<NodeJS.Timeout | null>(null)
  const processedRef = React.useRef(false)

  const redirectToCredentialsPage = (delayMs: number) => {
    redirectTimeoutRef.current = setTimeout(() => {
      router.push(ROUTES.INTEGRATIONS_CREDENTIALS)
    }, delayMs)
  }

  React.useEffect(() => {
    if (processedRef.current) return
    processedRef.current = true

    const callbackStatus = searchParams.get('status')
    const integration = searchParams.get('integration')
    const credentialId = searchParams.get('credential_id')
    const errorCode = searchParams.get('error_code')
    const messageParam = searchParams.get('message')

    if (integration) setIntegrationLabel(integration)

    if (callbackStatus === 'success') {
      const successMessage = `Successfully connected ${integration ?? 'integration'}!`
      setStatus('success')
      setMessage(successMessage)

      if (window.opener) {
        const payload: OAuthCallbackResultMessage = {
          type: 'oauth_callback_success',
          integrationName: integration,
          credentialId,
        }
        window.opener.postMessage(payload, window.location.origin)
        closeTimeoutRef.current = setTimeout(() => window.close(), 800)
        return
      }

      toast.success(successMessage)
      redirectToCredentialsPage(2000)
      return
    }

    if (callbackStatus === 'error') {
      const userMessage = messageParam || errorCode || 'OAuth failed'
      setStatus('error')
      setMessage(userMessage)

      if (window.opener) {
        const payload: OAuthCallbackResultMessage = {
          type: 'oauth_callback_error',
          integrationName: integration,
          errorCode,
          message: userMessage,
        }
        window.opener.postMessage(payload, window.location.origin)
        closeTimeoutRef.current = setTimeout(() => window.close(), 2500)
        return
      }

      toast.error(userMessage)
      redirectToCredentialsPage(3000)
      return
    }

    const fallbackMessage = 'Unexpected OAuth callback state'
    setStatus('error')
    setMessage(fallbackMessage)

    if (window.opener) {
      const payload: OAuthCallbackResultMessage = {
        type: 'oauth_callback_error',
        integrationName: integration,
        errorCode: errorCode ?? 'unexpected_callback',
        message: fallbackMessage,
      }
      window.opener.postMessage(payload, window.location.origin)
      closeTimeoutRef.current = setTimeout(() => window.close(), 2500)
      return
    }

    toast.error(fallbackMessage)
    redirectToCredentialsPage(3000)
  }, [searchParams, router])

  React.useEffect(() => {
    return () => {
      if (redirectTimeoutRef.current) clearTimeout(redirectTimeoutRef.current)
      if (closeTimeoutRef.current) clearTimeout(closeTimeoutRef.current)
    }
  }, [])

  return (
    <div className="min-h-screen flex items-center justify-center bg-background">
      <div className="max-w-md w-full space-y-8 text-center p-8">
        <div className="space-y-4" aria-live="polite" aria-atomic="true">
          {status === 'loading' && (
            <>
              <Loader2 role="status" aria-label="Completing OAuth" size={48} strokeWidth={1.5} className="motion-safe:animate-spin text-primary mx-auto" />
              <h2 className="text-xl font-semibold text-foreground">
                Completing OAuth…
              </h2>
              <p className="text-sm text-muted-foreground">
                Please wait while we complete the authentication process.
              </p>
            </>
          )}

          {status === 'success' && (
            <>
              <div className="w-16 h-16 rounded-full bg-primary/10 flex items-center justify-center mx-auto">
                <svg
                  aria-hidden="true"
                  className="w-8 h-8 text-primary"
                  fill="none"
                  stroke="currentColor"
                  viewBox="0 0 24 24"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth={1.5}
                    d="M5 13l4 4L19 7"
                  />
                </svg>
              </div>
              <h2 className="text-xl font-semibold text-foreground">
                Success!
              </h2>
              <p className="text-sm text-muted-foreground">
                {message}
              </p>
              <p className="text-xs text-muted-foreground">
                {isPopup ? 'This window will close automatically…' : 'Redirecting to credentials page…'}
              </p>
            </>
          )}

          {status === 'error' && (
            <>
              <div className="w-16 h-16 rounded-full bg-(--status-danger-0) flex items-center justify-center mx-auto">
                <svg
                  aria-hidden="true"
                  className="w-8 h-8 text-(--status-danger-1)"
                  fill="none"
                  stroke="currentColor"
                  viewBox="0 0 24 24"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth={1.5}
                    d="M6 18L18 6M6 6l12 12"
                  />
                </svg>
              </div>
              <h2 className="text-xl font-semibold text-foreground">
                {integrationLabel === 'Integration' ? 'OAuth Failed' : `Failed to connect ${integrationLabel}`}
              </h2>
              <p className="text-sm text-muted-foreground">
                {message}
              </p>
              <p className="text-xs text-muted-foreground">
                {isPopup ? 'This window will close automatically…' : 'Redirecting back…'}
              </p>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

export default function OAuthCallbackPage() {
  return (
    <Suspense fallback={
      <div className="min-h-screen flex items-center justify-center bg-background">
        <Loader2 role="status" aria-label="Loading" size={48} strokeWidth={1.5} className="motion-safe:animate-spin text-primary" />
      </div>
    }>
      <OAuthCallbackContent />
    </Suspense>
  )
}
