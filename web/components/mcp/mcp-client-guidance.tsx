'use client'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { createMcpClientConfigs } from '@/lib/mcp/client-config'
import { cn } from '@/lib/utils'
import { Check, Copy, ExternalLink, Terminal } from 'lucide-react'
import { useState } from 'react'

const CHATGPT_STATIC_KEY_LIMITATION = 'A static `mx_mcp_*` key cannot be pasted into ChatGPT.'

interface McpClientGuidanceProps {
  serveUrl: string
  oneTimeKey?: string
  compact?: boolean
}

const CLIENTS = ['Claude Code', 'Cursor', 'Codex', 'Generic HTTP'] as const
type ClientName = (typeof CLIENTS)[number]

const CLIENT_DOCS: Record<ClientName, string> = {
  'Claude Code': 'https://docs.anthropic.com/en/docs/claude-code/mcp',
  Cursor: 'https://docs.cursor.com/context/model-context-protocol',
  Codex: 'https://learn.chatgpt.com/docs/extend/mcp',
  'Generic HTTP': 'https://modelcontextprotocol.io/docs/concepts/transports',
}

export function McpClientGuidance({
  serveUrl,
  oneTimeKey,
  compact = false,
}: McpClientGuidanceProps) {
  const [activeClient, setActiveClient] = useState<ClientName>('Claude Code')
  const [copyState, setCopyState] = useState<'idle' | 'copied' | 'failed'>('idle')
  const configs = createMcpClientConfigs({ serveUrl, oneTimeKey })
  const configuration = {
    'Claude Code': configs.claudeCode,
    Cursor: configs.cursor,
    Codex: configs.codex,
    'Generic HTTP': configs.genericHttp,
  }[activeClient]
  const copyConfiguration = async () => {
    try {
      await navigator.clipboard.writeText(configuration)
      setCopyState('copied')
      window.setTimeout(() => setCopyState('idle'), 1800)
    } catch {
      setCopyState('failed')
    }
  }

  return (
    <div className={cn(compact ? 'flex h-full min-h-0 flex-col gap-2' : 'space-y-5')}>
      {!compact ? <div>
        <h3 className="text-sm font-medium">Connect an MCP client</h3>
        <p className="mt-1 text-xs text-(--text-secondary)">
          Configure Streamable HTTP with the server URL and an active server-scoped MCP key.
        </p>
        <div className="mt-2 rounded-lg bg-fill-2 px-3 py-2"><code className="block truncate text-[11px]">{serveUrl}</code></div>
      </div> : null}

      <div className="grid grid-cols-2 gap-1 rounded-lg bg-fill-2 p-1 sm:grid-cols-4" role="tablist" aria-label="MCP clients">
        {CLIENTS.map(client => (
          <button
            key={client}
            type="button"
            role="tab"
            aria-selected={activeClient === client}
            onClick={() => setActiveClient(client)}
            className={cn(
              'rounded-md px-2 text-xs text-(--text-secondary) focus:outline-none focus-visible:shadow-focus',
              compact ? 'h-7' : 'min-h-11 py-1.5 md:min-h-0',
              activeClient === client && 'bg-card font-medium text-(--text-primary) shadow-sm'
            )}
          >
            {client}
          </button>
        ))}
      </div>

      <div role="tabpanel" className={cn(
        'overflow-hidden rounded-lg border border-fill-2 bg-card',
        compact && 'flex min-h-0 flex-1 flex-col'
      )}>
        <div className={cn(
          'flex items-center justify-between border-b border-fill-2 px-3',
          compact ? 'h-7 shrink-0' : 'py-2'
        )}>
          <span className="flex items-center gap-2 text-xs font-medium"><Terminal size={14} strokeWidth={1.5} aria-hidden />{activeClient} configuration</span>
          <Button variant="ghost" size="sm" onClick={copyConfiguration} aria-label={`Copy ${activeClient} configuration`}>
            {copyState === 'copied' ? <Check size={14} strokeWidth={1.5} aria-hidden /> : <Copy size={14} strokeWidth={1.5} aria-hidden />}
            {copyState === 'copied' ? 'Copied' : 'Copy'}
          </Button>
        </div>
        <pre className={cn(
          'overflow-auto text-2xs leading-relaxed',
          compact ? 'min-h-0 flex-1 p-2' : 'max-h-72 p-3'
        )}><code>{configuration}</code></pre>
      </div>
      <p aria-live="polite" className="sr-only">{copyState === 'copied' ? 'Configuration copied.' : copyState === 'failed' ? 'Could not copy the configuration. Select it and copy it manually.' : ''}</p>
      {compact && copyState === 'failed' ? (
        <p role="alert" className="text-2xs leading-4 text-destructive">
          Copy failed. Select the configuration and copy it manually.
        </p>
      ) : null}

      {!compact && activeClient === 'Claude Code' ? <p className="text-[11px] text-(--text-secondary)">Set <code>MODULEX_MCP_KEY</code> before launching Claude Code. Keep project configuration free of plaintext keys.</p> : null}
      {!compact && activeClient === 'Cursor' ? <p className="text-[11px] text-(--text-secondary)">Save this only in your user-level <code>~/.cursor/mcp.json</code> configuration. Do not commit a real key to <code>.cursor/mcp.json</code>.</p> : null}
      {!compact && activeClient === 'Codex' ? <p className="text-[11px] text-(--text-secondary)">Add the server to global <code>~/.codex/config.toml</code> unless you deliberately want trusted project-scoped configuration.</p> : null}
      {!compact && activeClient === 'Generic HTTP' ? <div className="space-y-2 text-[11px] text-(--text-secondary)"><p>Bearer authentication is also accepted:</p><pre className="overflow-x-auto rounded-md bg-fill-2 p-2"><code>{configs.genericBearer}</code></pre><p>Never place credentials in the URL or query string. Browser clients may require an approved Origin; desktop and server clients normally omit it.</p></div> : null}

      {!compact ? <div className="rounded-lg border border-fill-2 bg-card p-3">
        <p className="text-xs font-medium">Environment variable</p>
        <p className="mt-1 text-[11px] text-(--text-secondary)">
          Store the secret outside configuration files as <code>MODULEX_MCP_KEY</code> whenever the client supports environment-backed headers.
        </p>
        {activeClient === 'Claude Code' || activeClient === 'Codex' ? (
          <pre className="mt-2 overflow-x-auto rounded-md bg-fill-2 p-2 text-[11px]"><code>{activeClient === 'Codex' ? configs.codexEnvironment : configs.claudeEnvironment}</code></pre>
        ) : null}
      </div> : null}

      {!compact ? <div className="rounded-lg border border-fill-2 bg-fill-2 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <p className="text-xs font-medium">ChatGPT</p>
          <Badge variant="secondary">Unavailable</Badge>
        </div>
        <p className="mt-1 text-xs text-(--text-secondary)">
          Direct authenticated ChatGPT connection is not available yet.
        </p>
        <p className="mt-1 text-[11px] text-(--text-tier-3)">
          {CHATGPT_STATIC_KEY_LIMITATION} The backend OAuth 2.1 adapter must be released first.
        </p>
      </div> : null}

      {!compact ? <a
        href={CLIENT_DOCS[activeClient]}
        target="_blank"
        rel="noreferrer"
        className="inline-flex items-center gap-1.5 text-xs text-(--text-secondary) hover:text-(--text-primary) focus:outline-none focus-visible:shadow-focus"
      >
        {activeClient} documentation
        <ExternalLink size={12} strokeWidth={1.5} aria-hidden />
      </a> : null}
    </div>
  )
}
