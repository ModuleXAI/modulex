// Modified for the self-hosted version of ModuleX.
import { getCachedAuthToken } from '@/lib/auth/token-cache'
import { parseDenialEnvelope } from '@/lib/api/limit-error'

/**
 * Shared response gate for BFF-proxied JSON endpoints. Non-ok responses become
 * typed errors: rate/quota denials (403/429) surface as WorkspaceLimitError
 * so call sites read code/current/limit instead of regex-parsing the human
 * string; everything else throws Error with `.status` attached.
 */
export async function handleResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ detail: 'Unknown error' }))
    const denial = parseDenialEnvelope(response, errorData)
    if (denial) throw denial
    const raw = errorData.error || errorData.detail || errorData.message
    // FastAPI validation errors put an ARRAY of {loc, msg} under `detail`;
    // passing that straight to Error() renders "[object Object]" at the toast.
    const errorMessage =
      (Array.isArray(raw)
        ? raw
            .map((item: unknown) =>
              typeof item === 'string' ? item : ((item as { msg?: string })?.msg ?? null)
            )
            .filter(Boolean)
            .join('; ')
        : typeof raw === 'string'
          ? raw
          : null) || `HTTP ${response.status}: ${response.statusText}`

    const error = new Error(errorMessage) as Error & { status?: number }
    error.status = response.status
    throw error
  }

  if (response.status === 204) {
    return null as T
  }

  // Reject an HTML fallback page before parsing an API response.
  const contentType = response.headers.get('content-type') ?? ''
  if (!contentType.includes('json')) {
    const error = new Error(
      'The request did not reach the API (no route handler for this path)'
    ) as Error & { status?: number }
    error.status = response.status
    throw error
  }

  return response.json()
}

/** Send raw file bytes and scoped upload headers to this installation only. */
export async function xhrPut(
  url: string,
  body: Blob,
  headers: Record<string, string>,
  onProgress?: (fraction: number) => void,
  signal?: AbortSignal
): Promise<void> {
  // Check the exact relative route before reading the local session or opening a request.
  if (url !== '/backend/files/upload' &&
      !/^\/backend\/knowledge-bases\/[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}\/documents\/upload$/.test(url)) {
    throw new Error('Invalid upload destination')
  }
  if (signal?.aborted) throw new DOMException('Upload aborted', 'AbortError')
  const token = await getCachedAuthToken()
  if (!token) throw new Error('Sign in to upload files.')
  if (signal?.aborted) throw new DOMException('Upload aborted', 'AbortError')

  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('PUT', url)
    xhr.setRequestHeader('Authorization', `Bearer ${token}`)
    for (const key of ['X-Upload-Token', 'X-Organization-ID', 'Content-Type']) {
      if (headers[key]) xhr.setRequestHeader(key, headers[key])
    }

    if (onProgress) {
      xhr.upload.onprogress = event => {
        if (event.lengthComputable && event.total > 0) {
          onProgress(Math.min(event.loaded / event.total, 1))
        }
      }
    }

    const onAbort = () => xhr.abort()
    signal?.addEventListener('abort', onAbort)

    xhr.onload = () => {
      signal?.removeEventListener('abort', onAbort)
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve()
      } else {
        reject(new Error(`Storage upload failed (HTTP ${xhr.status})`))
      }
    }
    xhr.onerror = () => {
      signal?.removeEventListener('abort', onAbort)
      reject(new Error('Network error during upload'))
    }
    xhr.onabort = () => {
      signal?.removeEventListener('abort', onAbort)
      reject(new DOMException('Upload aborted', 'AbortError'))
    }

    xhr.send(body)
  })
}
