// Modified for the self-hosted version of ModuleX.
'use client'

import * as React from 'react'
import dynamic from 'next/dynamic'
import type { OnChange, OnMount } from '@monaco-editor/react'
import { useTheme } from 'next-themes'
import { cn } from '@/lib/utils'

// Same code-split as the JSON editor: Monaco's chunk loads only when a file
// actually opens in the workspace. ssr:false — Monaco is DOM-only.
const Editor = dynamic(() => import('@/lib/local-editor').then(m => m.default), {
  ssr: false,
})

interface CodeEditorProps {
  value: string
  language: string
  onChange?: (value: string) => void
  /** ⌘S inside the editor (Monaco swallows the keydown before it reaches window). */
  onSave?: () => void
  readOnly?: boolean
  autoFocus?: boolean
  className?: string
}

/**
 * General source editor for the Files workspace — the MonacoJsonEditor
 * pattern (dynamic import, theme wiring, hydration placeholder) generalized
 * to any language, without the JSON-specific validation/format behavior.
 * Fills its parent; the parent owns sizing.
 */
export function CodeEditor({
  value,
  language,
  onChange,
  onSave,
  readOnly = false,
  autoFocus = false,
  className,
}: CodeEditorProps) {
  const { resolvedTheme } = useTheme()
  const [mounted, setMounted] = React.useState(false)
  const containerRef = React.useRef<HTMLDivElement>(null)

  const onSaveRef = React.useRef(onSave)
  onSaveRef.current = onSave

  React.useEffect(() => {
    setMounted(true)
  }, [])

  const handleChange: OnChange = React.useCallback(
    newValue => {
      onChange?.(newValue ?? '')
    },
    [onChange]
  )

  const handleMount: OnMount = React.useCallback(
    (editor, monaco) => {
      editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => {
        onSaveRef.current?.()
      })

      // Monaco measures itself at construction — inside a flex/resizable
      // parent that is still settling it latches onto a 5px box and
      // automaticLayout's own observer never corrects it. Measure the
      // container ourselves: once after paint, then on every resize (which
      // also covers the panel drag and the ⌘B collapse).
      const relayout = () => editor.layout()
      requestAnimationFrame(relayout)
      const container = containerRef.current
      if (container && typeof ResizeObserver !== 'undefined') {
        const observer = new ResizeObserver(relayout)
        observer.observe(container)
        editor.onDidDispose(() => observer.disconnect())
      }

      if (autoFocus) {
        editor.focus()
      }
    },
    [autoFocus]
  )

  if (!mounted) {
    return <div className={cn('h-full animate-pulse bg-fill-2', className)} />
  }

  return (
    <div ref={containerRef} className={cn('h-full min-h-0', className)}>
      <Editor
        height="100%"
        language={language}
        theme={resolvedTheme === 'light' ? 'light' : 'vs-dark'}
        value={value}
        onChange={handleChange}
        onMount={handleMount}
        options={{
          minimap: { enabled: false },
          fontSize: 12,
          fontFamily: 'JetBrains Mono, monospace',
          lineNumbers: 'on',
          scrollBeyondLastLine: false,
          wordWrap: language === 'markdown' || language === 'plaintext' ? 'on' : 'off',
          automaticLayout: true,
          tabSize: 2,
          renderLineHighlight: 'none',
          overviewRulerBorder: false,
          hideCursorInOverviewRuler: true,
          scrollbar: {
            vertical: 'auto',
            horizontal: 'auto',
            verticalScrollbarSize: 8,
            horizontalScrollbarSize: 8,
          },
          padding: { top: 12, bottom: 12 },
          readOnly,
        }}
      />
    </div>
  )
}
