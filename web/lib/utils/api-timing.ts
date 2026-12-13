/**
 * API Timing utility for measuring real backend response times.
 * Strips out Next.js compilation overhead and shows actual network time.
 *
 * Usage in API routes:
 *   const timer = apiTimer('GET /api/credentials')
 *   const response = await fetch(backendUrl, { ... })
 *   timer.mark('backend-response')
 *   const data = await response.json()
 *   timer.end()
 */

// Enable in both dev and local production (next start) — disable only in actual deployment
const IS_DEV = process.env.NODE_ENV !== 'production' || !process.env.VERCEL

interface TimerMark {
  label: string
  time: number
}

interface ApiTimer {
  mark: (label: string) => void
  end: () => void
}

const SLOW_THRESHOLD_MS = 2000

export function apiTimer(routeLabel: string): ApiTimer {
  if (!IS_DEV) {
    return { mark: () => {}, end: () => {} }
  }

  const start = performance.now()
  const marks: TimerMark[] = []

  return {
    mark(label: string) {
      marks.push({ label, time: performance.now() })
    },
    end() {
      const total = performance.now() - start
      const isSlow = total > SLOW_THRESHOLD_MS

      const parts = marks.map((m, i) => {
        const prev = i === 0 ? start : marks[i - 1].time
        const delta = m.time - prev
        return `${m.label}: ${delta.toFixed(0)}ms`
      })

      const lastMark = marks.length > 0 ? marks[marks.length - 1].time : start
      const remaining = performance.now() - lastMark
      if (remaining > 1) {
        parts.push(`serialize: ${remaining.toFixed(0)}ms`)
      }

      const icon = isSlow ? '\x1b[31m[SLOW]\x1b[0m' : '\x1b[32m[OK]\x1b[0m'
      console.log(
        `${icon} ${routeLabel} — total: ${total.toFixed(0)}ms | ${parts.join(' | ')}`
      )
    },
  }
}
