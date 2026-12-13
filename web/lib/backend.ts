/** The public API is served by the same ingress as the UI. */
export const publicApi = () => typeof window === 'undefined' ? '/backend' : `${window.location.origin}/backend`

export function internalApi() {
  if (typeof window !== 'undefined') throw new Error('Server-side use only')
  return process.env.MODULEX_INTERNAL_URL || 'http://127.0.0.1:8000'
}
