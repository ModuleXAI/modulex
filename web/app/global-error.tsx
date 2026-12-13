'use client'

import { useEffect } from 'react'

// global-error.tsx replaces the root layout when an error escapes it, so the
// app's globals.css / ThemeProvider are not mounted here. Keep styling inline
// and minimal — Tailwind utility classes would be unstyled in this context.
export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string }
  reset: () => void
}) {
  useEffect(() => {
    console.error(error)
  }, [error])

  return (
    <html lang="en">
      <body
        style={{
          margin: 0,
          minHeight: '100vh',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          gap: '1rem',
          padding: '2rem',
          textAlign: 'center',
          fontFamily:
            'Inter, -apple-system, BlinkMacSystemFont, system-ui, sans-serif',
          background: '#121212',
          color: '#fafafa',
        }}
      >
        <h2 style={{ fontSize: '1.125rem', fontWeight: 600, margin: 0 }}>
          Something went wrong
        </h2>
        <p style={{ fontSize: '0.875rem', opacity: 0.7, maxWidth: '28rem', margin: 0 }}>
          A critical error occurred. Please reload the page.
        </p>
        <button
          type="button"
          onClick={reset}
          style={{
            borderRadius: '8px',
            border: '1px solid rgba(255,255,255,0.2)',
            background: 'transparent',
            color: 'inherit',
            padding: '0.5rem 1rem',
            fontSize: '0.875rem',
            cursor: 'pointer',
          }}
        >
          Try again
        </button>
      </body>
    </html>
  )
}
