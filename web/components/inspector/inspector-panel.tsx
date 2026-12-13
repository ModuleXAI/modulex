// Modified for the self-hosted version of ModuleX.
'use client'

import { ArtifactContent } from '@/components/artifact/artifact-content'
import { useArtifact } from '@/components/artifact/artifact-context'
import {
  TooltipProvider
} from '@/components/ui/tooltip'
import { TooltipButton } from '@/components/ui/tooltip-button'
import { statusTextClass } from '@/lib/status-styles'
import { Check, Copy, FileText, LightbulbIcon, MessageSquare, Wrench, X } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

export function InspectorPanel() {
  const { state, close } = useArtifact()
  const part = state.part
  const [copied, setCopied] = useState(false)

  if (!part) return null

  // Get content to copy based on part type
  const getContentToCopy = (): string => {
    switch (part.type) {
      case 'stream-files':
        // Only copy the currently selected/viewed file
        const selectedFile = part.selectedFile || Object.keys(part.files)[0]
        return part.files[selectedFile] || ''
      case 'reasoning':
        return part.reasoningText;
      case 'text':
        return part.text
      case 'tool-invocation':
        return JSON.stringify(part.toolInvocation, null, 2)
      default:
        return ''
    }
  }

  const handleCopy = async () => {
    const content = getContentToCopy()
    if (!content) return

    try {
      await navigator.clipboard.writeText(content)
      setCopied(true)
      toast.success('Content copied to clipboard')
      setTimeout(() => setCopied(false), 2000)
    } catch (error) {
      toast.error('Failed to copy content')
    }
  }

  // Get the icon and title based on part type
  const getIconAndTitle = () => {
    switch (part.type) {
      case 'tool-invocation':
        return {
          icon: <Wrench size={14} strokeWidth={1.5} />,
          title: part.toolInvocation.toolName
        }
      case 'reasoning':
        return {
          icon: <LightbulbIcon size={14} strokeWidth={1.5} />,
          title: 'Reasoning'
        }
      case 'stream-files':
        const fileCount = Object.keys(part.files).length
        return {
          icon: <FileText size={14} strokeWidth={1.5} />,
          title: fileCount === 1 ? 'Artifact' : `${fileCount} Artifacts`
        }
      case 'text':
        return {
          icon: <MessageSquare size={14} strokeWidth={1.5} />,
          title: 'Text'
        }
      default:
        return {
          icon: <MessageSquare size={14} strokeWidth={1.5} />,
          title: 'Content'
        }
    }
  }

  const { icon, title } = getIconAndTitle()

  return (
    <TooltipProvider>
      <div className="inspector-panel h-full flex flex-col overflow-hidden px-1 relative rounded-lg border border-fill-2 bg-card" style={{ zIndex: 30 }}>
        <div className="flex items-center justify-between px-4 py-2.5 border-b border-fill-2 bg-card sticky top-0 z-50">
          <h3 className="flex items-center gap-2 pointer-events-none">
            <div className="bg-muted p-1.5 rounded-md flex items-center gap-2">
              {icon}
            </div>
            <span className="text-sm font-medium font-mono capitalize">{title}</span>
          </h3>
          <div className="flex items-center gap-1 relative z-50" data-vaul-no-drag style={{ pointerEvents: 'auto' }}>
            <TooltipButton
              variant="ghost"
              size="icon"
              onClick={(e) => {
                e.preventDefault()
                e.stopPropagation()
                handleCopy()
              }}
              aria-label="Copy content"
              tooltipContent="Copy to clipboard"
              className="h-6 w-6 rounded-sm opacity-70 ring-offset-background transition-opacity hover:opacity-100 focus:outline-hidden disabled:pointer-events-none cursor-pointer"
              style={{ pointerEvents: 'auto', cursor: 'pointer' }}
            >
              {copied ? (
                <Check size={16} strokeWidth={1.5} className={statusTextClass.success} />
              ) : (
                <Copy size={16} strokeWidth={1.5} />
              )}
            </TooltipButton>
            <TooltipButton
              variant="ghost"
              size="icon"
              onClick={(e) => {
                e.preventDefault()
                e.stopPropagation()
                close()
              }}
              aria-label="Close panel"
              tooltipContent="Close"
              className="h-6 w-6 rounded-sm opacity-70 ring-offset-background transition-opacity hover:opacity-100 focus:outline-hidden disabled:pointer-events-none cursor-pointer"
              style={{ pointerEvents: 'auto', cursor: 'pointer' }}
            >
              <X size={16} strokeWidth={1.5} />
            </TooltipButton>
          </div>
        </div>
        <div
          data-vaul-no-drag
          className="flex-1 overflow-y-auto"
        >
          <ArtifactContent part={part} />
        </div>
      </div>
    </TooltipProvider>
  )
}
