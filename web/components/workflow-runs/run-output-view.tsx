'use client'

import { useState } from 'react'
import { ChevronRight, ChevronDown, Copy, Download, ExternalLink, Braces, ListTree } from 'lucide-react'
import { toast } from 'sonner'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { SegmentedControl } from '@/components/ui/segmented-control'
import { statusTextClass } from '@/lib/status-styles'
import { isTruncatedOutput, type WorkflowRunOutputSummary } from '@/types/workflow-runs'

// Readable renderer for arbitrary run input/output JSON. Node outputs vary by
// node type, so this is a generic recursive view (not shape-specific): objects
// → key/value rows, arrays → indexed list, primitives formatted by type, URLs
// as links. Deep/large nodes collapse. A Raw-JSON toggle is the escape hatch.

const isUrl = (s: string) => /^https?:\/\/\S+$/i.test(s.trim())

function Primitive({ value }: { value: string | number | boolean | null }) {
  if (value === null) {
    return <span className="font-mono text-xs text-muted-foreground">null</span>
  }
  if (typeof value === 'boolean') {
    return (
      <span className={cn('font-mono text-xs', value ? statusTextClass.success : 'text-muted-foreground')}>
        {String(value)}
      </span>
    )
  }
  if (typeof value === 'number') {
    return <span className="font-mono text-xs tabular-nums">{value}</span>
  }
  // string
  if (value === '') {
    return <span className="font-mono text-xs text-muted-foreground">empty string</span>
  }
  if (isUrl(value)) {
    return (
      <a
        href={value}
        target="_blank"
        rel="noopener noreferrer"
        className="font-mono text-xs text-(--accent-blue) hover:underline inline-flex items-center gap-1 break-all"
      >
        <span className="break-all">{value}</span>
        <ExternalLink size={12} strokeWidth={1.5} aria-hidden="true" className="shrink-0" />
      </a>
    )
  }
  // Long / multi-line strings read as prose (Inter, inheriting the card body
  // style); short ones as mono tokens.
  const isProse = value.length > 80 || value.includes('\n')
  return isProse ? (
    <p className="whitespace-pre-wrap break-words">{value}</p>
  ) : (
    <span className="font-mono text-xs break-words">{value}</span>
  )
}

function CollapsibleNode({
  summary,
  defaultOpen,
  children,
}: {
  summary: string
  defaultOpen: boolean
  children: React.ReactNode
}) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground focus-visible:text-foreground transition-colors"
      >
        {open ? (
          <ChevronDown size={12} strokeWidth={1.5} aria-hidden="true" />
        ) : (
          <ChevronRight size={12} strokeWidth={1.5} aria-hidden="true" />
        )}
        <span className="font-mono">{summary}</span>
      </button>
      {open && (
        <div className="mt-1.5 ml-1.5 pl-3 border-l border-(--run-subdetail-rule) space-y-2">{children}</div>
      )}
    </div>
  )
}

export function ReadableValue({ value, depth = 0 }: { value: unknown; depth?: number }) {
  if (value === null || typeof value !== 'object') {
    return <Primitive value={value as string | number | boolean | null} />
  }

  if (Array.isArray(value)) {
    if (value.length === 0) {
      return <span className="font-mono text-xs text-muted-foreground">empty list</span>
    }
    return (
      <CollapsibleNode summary={`${value.length} ${value.length === 1 ? 'item' : 'items'}`} defaultOpen={depth < 2}>
        {value.map((item, i) => (
          <div key={i} className="flex gap-2">
            <span className="font-mono text-xs text-muted-foreground/40 tabular-nums pt-0.5 shrink-0 w-5 text-right">
              {i}
            </span>
            <div className="min-w-0 flex-1">
              <ReadableValue value={item} depth={depth + 1} />
            </div>
          </div>
        ))}
      </CollapsibleNode>
    )
  }

  const entries = Object.entries(value as Record<string, unknown>)
  if (entries.length === 0) {
    return <span className="font-mono text-xs text-muted-foreground">empty object</span>
  }

  const rows = (
    <div className="space-y-2">
      {entries.map(([key, v]) => {
        const nested = v !== null && typeof v === 'object'
        return (
          <div key={key} className={cn(nested ? 'space-y-1' : 'flex gap-2 items-baseline')}>
            <span className="font-mono text-xs text-muted-foreground shrink-0">{key}</span>
            <div className="min-w-0 flex-1">
              <ReadableValue value={v} depth={depth + 1} />
            </div>
          </div>
        )
      })}
    </div>
  )

  // Nested objects past the first couple levels collapse to keep big payloads
  // scannable; the top levels stay open.
  if (depth >= 2) {
    return (
      <CollapsibleNode summary={`${entries.length} ${entries.length === 1 ? 'field' : 'fields'}`} defaultOpen={false}>
        {rows}
      </CollapsibleNode>
    )
  }
  return rows
}

// ── Media detection (ported from the retired WorkflowOutputViewer) ──────────

type DetectedMedia = { kind: 'audio' | 'image'; data: string }

// Heuristic: real base64 payloads are long and don't look like URLs.
function isValidBase64(str: string): boolean {
  if (str.length < 100) return false
  if (str.startsWith('http://') || str.startsWith('https://') || str.startsWith('//') || str.startsWith('data:image/http')) return false
  const base64Pattern = /^[A-Za-z0-9+/]{50,}={0,2}$|^(SUQz|\/9j\/|iVBOR|R0lGOD|AAAA|data:audio|data:image)/
  return base64Pattern.test(str.substring(0, 100))
}

function findMediaDeep(obj: unknown, depth: number): DetectedMedia | null {
  if (depth > 5 || obj === null || typeof obj !== 'object') return null
  for (const [k, v] of Object.entries(obj as Record<string, unknown>)) {
    const key = k.toLowerCase()
    if (typeof v === 'string' && isValidBase64(v)) {
      if (key.includes('audio') || (key.includes('base64') && !key.includes('image'))) {
        return { kind: 'audio', data: v }
      }
      if (key.includes('image')) return { kind: 'image', data: v }
    }
    if (v !== null && typeof v === 'object') {
      const nested = findMediaDeep(v, depth + 1)
      if (nested) return nested
    }
  }
  return null
}

function detectMedia(fieldKey: string | null, value: unknown): DetectedMedia | null {
  const key = (fieldKey ?? '').toLowerCase()
  if (typeof value === 'string' && isValidBase64(value)) {
    if (key.includes('audio')) return { kind: 'audio', data: value }
    if (key.includes('image')) return { kind: 'image', data: value }
    return null
  }
  if (value !== null && typeof value === 'object') {
    return findMediaDeep(value, 0)
  }
  return null
}

function MediaValue({ media, fieldKey }: { media: DetectedMedia; fieldKey: string }) {
  const src =
    media.kind === 'audio'
      ? `data:audio/mpeg;base64,${media.data}`
      : `data:image/png;base64,${media.data}`

  const download = () => {
    const link = document.createElement('a')
    link.href = src
    link.download = media.kind === 'audio' ? `${fieldKey}.mp3` : `${fieldKey}.png`
    link.click()
    toast.success(media.kind === 'audio' ? 'Audio downloaded' : 'Image downloaded')
  }

  return (
    <div className="space-y-2">
      {media.kind === 'audio' ? (
        <audio controls aria-label={`Audio output ${fieldKey}`} className="w-full" src={src} />
      ) : (
        // Base64 data URI — next/image can't optimize it, plain img is correct here.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={src}
          alt={`Generated image for ${fieldKey}`}
          className="max-h-64 w-full rounded-md border border-(--run-card-border) bg-(--field-section-bg) object-contain"
        />
      )}
      <Button
        type="button"
        variant="outline"
        size="sm"
        aria-label={`Download ${fieldKey} ${media.kind}`}
        onClick={download}
        className="h-6 gap-1.5 rounded-sm px-2 text-xs"
      >
        <Download size={12} strokeWidth={1.5} aria-hidden="true" />
        Download
      </Button>
    </div>
  )
}

// One output field inside the step card: mono key + copy affordance, then the
// value — a media player/preview for base64 audio/image, ReadableValue otherwise.
function OutputField({ fieldKey, value }: { fieldKey: string | null; value: unknown }) {
  const media = detectMedia(fieldKey, value)

  const copyValue = () => {
    const text = typeof value === 'string' ? value : JSON.stringify(value, null, 2)
    navigator.clipboard
      .writeText(text)
      .then(() => toast.success('Copied to clipboard'))
      .catch(() => toast.error('Copy failed'))
  }

  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between gap-2">
        <span className="min-w-0 truncate font-mono text-xs text-(--peek-muted)">
          {fieldKey ?? 'output'}
        </span>
        <button
          type="button"
          aria-label={`Copy ${fieldKey ?? 'output'}`}
          onClick={copyValue}
          className="shrink-0 rounded p-1 text-(--peek-muted) transition-colors hover:text-foreground focus-visible:text-foreground"
        >
          <Copy size={12} strokeWidth={1.5} aria-hidden="true" />
        </button>
      </div>
      {media ? (
        <MediaValue media={media} fieldKey={fieldKey ?? 'output'} />
      ) : (
        <div className="overflow-x-auto">
          <ReadableValue value={value} />
        </div>
      )}
    </div>
  )
}

// Readable output as per-field sections with chip navigation (multi-field
// payloads only): a chip filters to its field; clicking again shows all.
function OutputFields({ payload }: { payload: unknown }) {
  const [selectedKey, setSelectedKey] = useState<string | null>(null)

  const isPlainObject = payload !== null && typeof payload === 'object' && !Array.isArray(payload)
  const entries: [string, unknown][] = isPlainObject
    ? Object.entries(payload as Record<string, unknown>)
    : [[/* pseudo-field */ 'output', payload]]

  if (entries.length === 0) {
    return <span className="font-mono text-xs text-muted-foreground">empty object</span>
  }

  const visible = selectedKey ? entries.filter(([k]) => k === selectedKey) : entries

  return (
    <div className="space-y-3">
      {entries.length > 1 && (
        <div className="flex flex-wrap gap-1">
          {entries.map(([key]) => (
            <button
              key={key}
              type="button"
              aria-pressed={selectedKey === key}
              onClick={() => setSelectedKey(selectedKey === key ? null : key)}
              className={cn(
                'rounded-sm border px-2 py-0.5 font-mono text-xs transition-colors',
                selectedKey === key
                  ? 'border-transparent bg-foreground text-background'
                  : 'border-(--run-card-border) bg-(--field-section-bg) text-(--peek-muted) hover:text-foreground focus-visible:text-foreground'
              )}
            >
              {key}
            </button>
          ))}
        </div>
      )}
      <div className="space-y-3">
        {visible.map(([key, v]) => (
          <OutputField key={key} fieldKey={isPlainObject ? key : null} value={v} />
        ))}
      </div>
    </div>
  )
}

// Output panel with a Readable ⇄ Raw-JSON toggle. Truncated payloads are handled
// by the caller (they have no JSON to render); this expects a real summary.
// Renders directly on the step card's detail surface (no inset boxes).
export function RunOutputView({ output }: { output: WorkflowRunOutputSummary }) {
  const [raw, setRaw] = useState(false)
  if (output === null || isTruncatedOutput(output)) return null

  // output_summary is typically { final_node, output: <real payload> }. Render
  // the inner payload in the readable view so results surface immediately
  // instead of being buried under {output} > {node}. Raw keeps the full
  // envelope; the fallback renders the whole object when there's no `output` key.
  const payload =
    output && typeof output === 'object' && !Array.isArray(output) && 'output' in output
      ? (output as Record<string, unknown>).output
      : output

  return (
    <div className="space-y-2.5">
      <div className="flex justify-end">
        <SegmentedControl
          size="sm"
          aria-label="Output view"
          value={raw ? 'raw' : 'readable'}
          onValueChange={(next) => setRaw(next === 'raw')}
          options={[
            {
              value: 'readable',
              label: 'Readable',
              icon: <ListTree size={12} strokeWidth={1.5} aria-hidden="true" />,
            },
            {
              value: 'raw',
              label: 'Raw',
              icon: <Braces size={12} strokeWidth={1.5} aria-hidden="true" />,
            },
          ]}
        />
      </div>

      {raw ? (
        <pre className="overflow-x-auto whitespace-pre-wrap break-all font-mono text-xs leading-relaxed text-(--run-body-fg)">
          {JSON.stringify(output, null, 2)}
        </pre>
      ) : (
        <OutputFields payload={payload} />
      )}
    </div>
  )
}
