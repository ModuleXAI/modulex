'use client'

import { useEffect } from 'react'
import Link from 'next/link'
import { AlertCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { captureException } from '@/lib/analytics'

export default function Error({
  error,
  reset
}: {
  error: Error & { digest?: string }
  reset: () => void
}) {
  useEffect(() => {
    console.error(error)
    captureException(error, { digest: error.digest, boundary: 'app/error' })
  }, [error])

  return (
    <div className="flex h-full min-h-svh w-full flex-col items-center justify-center gap-4 bg-background p-8 text-center text-foreground">
      <AlertCircle
        size={16}
        strokeWidth={1.5}
        aria-hidden="true"
        className="text-muted-foreground"
      />
      <h1 className="text-lg font-semibold">Something went wrong</h1>
      <p className="max-w-md text-sm text-muted-foreground">
        The page hit an unexpected error. Your work is safe.
      </p>
      <div className="flex items-center gap-2">
        <Button onClick={reset}>Try again</Button>
        <Button variant="outline" asChild>
          <Link href="/">Go home</Link>
        </Button>
      </div>
      {error.digest && (
        <p className="text-xs font-mono text-muted-foreground">
          {error.digest}
        </p>
      )}
      {process.env.NODE_ENV === 'development' && (
        <pre className="mt-2 max-h-64 max-w-2xl overflow-auto whitespace-pre-wrap rounded-md border border-fill-2 bg-fill-3 p-3 text-left text-xs font-mono text-muted-foreground">
          {error.message}
          {error.stack ? `\n\n${error.stack}` : ''}
        </pre>
      )}
    </div>
  )
}
