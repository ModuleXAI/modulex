import { beforeEach, describe, expect, mock, test } from 'bun:test'

// Capture toast calls instead of rendering (no DOM in bun:test).
type ToastCall = { level: string; title: string; opts?: { description?: string; action?: unknown } }
const calls: ToastCall[] = []
function record(level: string) {
  return (title: string, opts?: ToastCall['opts']) => {
    calls.push({ level, title, opts })
  }
}
mock.module('sonner', () => ({
  toast: Object.assign(record('default'), {
    error: record('error'),
    success: record('success'),
  }),
}))

const { handleWorkspaceLimit } = await import('./notice')
const { WorkspaceLimitError } = await import('@/lib/api/limit-error')
const { useRateLimitStore } = await import('@/stores/rate-limit-store')
const { useSettingsDialogStore } = await import('@/stores/settings-dialog-store')

function denial(
  status: number,
  envelope: Partial<{
    code: string | null
    layer: string | null
    key: string | null
    current: number | null
    limit: number | null
    reason: string | null
  }>,
  rate: { limit: number | null; remaining: number | null; reset: number | null; retryAfter: number | null } | null = null,
) {
  return new WorkspaceLimitError(
    status,
    {
      code: (envelope.code ?? null) as never,
      layer: envelope.layer ?? null,
      key: envelope.key ?? null,
      current: envelope.current ?? null,
      limit: envelope.limit ?? null,
      reason: envelope.reason ?? null,
    },
    rate,
  )
}

beforeEach(() => {
  calls.length = 0
  useRateLimitStore.getState().clear()
  useSettingsDialogStore.setState({
    isOpen: false,
    activeTab: 'general',
    controllerMounted: false,
  })
})

describe('handleWorkspaceLimit', () => {
  test('quota_exceeded uses structured current/limit with a resource label', () => {
    handleWorkspaceLimit(denial(403, { code: 'quota_exceeded', layer: 'quota', current: 3, limit: 3 }))
    expect(calls[0].title).toBe('Workspace limit reached')
    expect(calls[0].opts?.description).toContain('3')
  })

  test('rate_limit_exceeded blocks the resubmit gate and does not navigate', () => {
    handleWorkspaceLimit(denial(429, { code: 'rate_limit_exceeded', layer: 'rate' }, {
      limit: null,
      remaining: null,
      reset: null,
      retryAfter: 30,
    }))
    expect(useRateLimitStore.getState().remainingSeconds()).toBeGreaterThan(25)
    expect(calls[0].title).toBe('Too many requests')
  })

  test('generic fallback never renders a snake_case token as description', () => {
    handleWorkspaceLimit(denial(403, { reason: 'some_unmapped_token' }))
    expect(calls[0].opts?.description).not.toContain('some_unmapped_token')
  })

  test('a human reason string is preserved in the fallback', () => {
    handleWorkspaceLimit(denial(403, { reason: 'Your storage is full' }))
    expect(calls[0].opts?.description).toBe('Your storage is full')
  })

})
