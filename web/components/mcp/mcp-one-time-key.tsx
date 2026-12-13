'use client'

import { McpClientGuidance } from '@/components/mcp/mcp-client-guidance'
import { Button } from '@/components/ui/button'
import type { OneTimeMcpKey } from '@/types/mcp-publishing'
import { Check, Copy } from 'lucide-react'
import { useState } from 'react'

interface McpOneTimeKeyProps {
  serverName: string
  serveUrl: string
  keyValue: OneTimeMcpKey
  result: 'server-created' | 'key-rotated'
  onDone: () => void
}

interface McpCopyFieldProps {
  label: string
  value: string
  copyLabel: string
}

function McpCopyField({ label, value, copyLabel }: McpCopyFieldProps) {
  const [copyState, setCopyState] = useState<'idle' | 'copied' | 'failed'>('idle')

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value)
      setCopyState('copied')
      window.setTimeout(
        () => setCopyState(state => (state === 'copied' ? 'idle' : state)),
        1800
      )
    } catch {
      setCopyState('failed')
    }
  }

  if (copyState === 'failed') {
    return (
      <div className="rounded-lg border border-fill-2 bg-card px-3 py-2">
        <span className="block text-2xs text-(--text-secondary)">{label}</span>
        <code className="block select-all break-all text-xs">{value}</code>
        <p role="alert" className="mt-1 text-2xs text-destructive">
          Copy failed. Select the value and copy it manually.
        </p>
      </div>
    )
  }

  return (
    <div>
      <button
        type="button"
        onClick={copy}
        aria-label={copyState === 'copied' ? 'Copied' : copyLabel}
        className="group flex w-full cursor-copy items-center gap-2 rounded-lg border border-fill-2 bg-card px-3 py-2 text-left transition-colors hover:bg-fill-3 focus:outline-none focus-visible:shadow-focus"
      >
        <span className="min-w-0 flex-1">
          <span className="block text-2xs text-(--text-secondary)">{label}</span>
          <code className="block break-all text-xs">{value}</code>
        </span>
        {copyState === 'copied' ? (
          <Check
            size={14}
            strokeWidth={1.5}
            aria-hidden
            className="shrink-0 text-(--status-success-1)"
          />
        ) : (
          <Copy
            size={14}
            strokeWidth={1.5}
            aria-hidden
            className="shrink-0 text-(--text-secondary) opacity-0 transition-opacity group-focus-visible:opacity-100 group-hover:opacity-100"
          />
        )}
      </button>
      <p aria-live="polite" className="sr-only">
        {copyState === 'copied' ? 'Copied to clipboard.' : ''}
      </p>
    </div>
  )
}

export function McpOneTimeKey({
  serverName,
  serveUrl,
  keyValue,
  result,
  onDone,
}: McpOneTimeKeyProps) {
  const expiresAt = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(
    new Date(keyValue.expires_at)
  )

  return (
    <div
      className="ph-no-capture flex min-h-0 flex-1 flex-col"
      data-ph-capture-attribute-key={false}
    >
      <div className="flex min-h-0 flex-1 flex-col gap-2">
        <header>
          <h3
            data-mcp-focus-heading
            tabIndex={-1}
            className="text-sm font-medium text-(--text-primary) focus:outline-none"
          >
            {result === 'server-created' ? 'Server created' : 'Key rotated'}
          </h3>
          <p className="mt-0.5 break-words text-xs text-(--text-secondary)">
            {result === 'server-created'
              ? `${serverName} is ready for client configuration.`
              : `A replacement key is ready for ${serverName}.`}
          </p>
        </header>

        <McpCopyField label="Server URL" value={serveUrl} copyLabel="Copy server URL" />
        <McpCopyField label="API key" value={keyValue.key} copyLabel="Copy MCP key" />

        <dl className="grid divide-y divide-fill-2 rounded-lg border border-fill-2 bg-card sm:grid-cols-3 sm:divide-x sm:divide-y-0">
          <div className="px-2.5 py-1">
            <dt className="text-2xs text-(--text-secondary)">Key name</dt>
            <dd className="truncate text-xs">{keyValue.name}</dd>
          </div>
          <div className="px-2.5 py-1">
            <dt className="text-2xs text-(--text-secondary)">Expires</dt>
            <dd className="truncate font-mono text-2xs">{expiresAt}</dd>
          </div>
          <div className="px-2.5 py-1">
            <dt className="text-2xs text-(--text-secondary)">Rate limit</dt>
            <dd className="font-mono text-2xs">
              {keyValue.rate_limit_per_minute}/min
            </dd>
          </div>
        </dl>

        <div className="min-h-0 flex-1">
          <McpClientGuidance
            serveUrl={serveUrl}
            oneTimeKey={keyValue.key}
            compact
          />
        </div>
      </div>
      <footer className="mt-2 flex shrink-0 justify-end border-t border-fill-2 pt-2">
        <Button onClick={onDone}>Done</Button>
      </footer>
    </div>
  )
}
