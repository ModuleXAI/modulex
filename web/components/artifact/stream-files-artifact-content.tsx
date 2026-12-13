// Modified for the self-hosted version of ModuleX.
'use client'

import { detectArtifactType } from '@/lib/streaming/research-stream-parser'
import { cn } from '@/lib/utils'
import { Code, File, FileJson, FileText } from 'lucide-react'
import { useEffect, useState } from 'react'
import remarkGfm from 'remark-gfm'
import { Button } from '../ui/button'
import { MemoizedReactMarkdown } from '../ui/markdown'
import { useArtifact } from './artifact-context'
import { motion } from 'motion/react'

interface StreamFilesArtifactContentProps {
  files: Record<string, string>
  initialSelectedFile?: string
}

// Get icon based on file type
function getFileIcon(fileName: string) {
  const ext = fileName.split('.').pop()?.toLowerCase()
  switch (ext) {
    case 'md':
      return FileText
    case 'json':
      return FileJson
    case 'js':
    case 'ts':
    case 'tsx':
    case 'jsx':
      return Code
    default:
      return File
  }
}

export function StreamFilesArtifactContent({
  files,
  initialSelectedFile
}: StreamFilesArtifactContentProps) {
  const fileEntries = Object.entries(files)
  const { update } = useArtifact()

  const getDefaultFile = () => {
    if (initialSelectedFile && files[initialSelectedFile]) {
      return initialSelectedFile
    }
    // Priority: final_report.md > report.md > first .md file > first file
    const fileNames = Object.keys(files)
    return fileNames.find(f => f.includes('final_report')) ||
           fileNames.find(f => f.includes('report')) ||
           fileNames.find(f => f.endsWith('.md')) ||
           fileNames[0] || ''
  }

  const [selectedFile, setSelectedFile] = useState<string>(getDefaultFile)

  // Update selected file when initialSelectedFile changes
  useEffect(() => {
    if (initialSelectedFile && files[initialSelectedFile]) {
      setSelectedFile(initialSelectedFile)
    }
  }, [initialSelectedFile, files])

  // Handle tab change - update both local state and context
  const handleFileChange = (fileName: string) => {
    setSelectedFile(fileName)
    // Update artifact context so chat cards can reflect the change
    update({
      type: 'stream-files',
      files,
      selectedFile: fileName
    })
  }

  const currentContent = files[selectedFile] || ''
  const artifactType = detectArtifactType(selectedFile)

  return (
    <div className="flex flex-col h-full">
      {/* File tabs/selector */}
      {fileEntries.length > 1 && (
        <div className="shrink-0 border-b border-fill-2 px-4 pt-3 pb-3">
          <div className="flex flex-wrap gap-2">
            {fileEntries.map(([fileName]) => {
              const Icon = getFileIcon(fileName)
              const isSelected = selectedFile === fileName

              return (
                <Button
                  key={fileName}
                  variant={isSelected ? 'outline' : 'outline'}
                  onClick={() => handleFileChange(fileName)}
                  className={cn(
                    'h-8 gap-2 px-3 text-xs uppercase tracking-wider',
                    isSelected && 'shadow-xs border-fill-2 bg-fill-1',
                    !isSelected && 'border-fill-2 hover:bg-fill-2'
                  )}
                >
                  <Icon className="h-3.5 w-3.5 shrink-0" />
                  <span className="truncate max-w-[200px]">
                    {fileName.split('/').pop()}
                  </span>
                {isSelected && (
                    <motion.div
                    aria-hidden="true"
                    className="w-1.5 h-1.5 rounded-full bg-primary motion-safe:animate-pulse"
                    animate={{ scale: [1, 1.3, 1]}}
                    style={{
                      opacity: 0.7
                    }}
                    transition={{ duration: 2, repeat: Infinity }}
                  />
                )}
              </Button>
            )
            })}
          </div>
        </div>
      )}

      {/* File content */}
      <div className="flex-1 overflow-auto px-5 py-5">
        {artifactType === 'markdown' ? (
          <div className={cn(
            // Base prose styling with improved colors
            'prose prose-sm max-w-none',
            // Light mode colors - vibrant and clear
            'prose-headings:text-foreground prose-headings:font-semibold',
            'prose-h1:text-2xl prose-h1:mb-4 prose-h1:mt-6 prose-h1:pb-2 prose-h1:border-b',
            'prose-h2:text-xl prose-h2:mb-3 prose-h2:mt-5',
            'prose-h3:text-lg prose-h3:mb-2 prose-h3:mt-4',
            'prose-p:text-foreground prose-p:leading-7 prose-p:mb-4',
            'prose-a:text-primary prose-a:no-underline hover:prose-a:underline',
            'prose-strong:text-foreground prose-strong:font-semibold',
            'prose-em:text-foreground',
            'prose-code:text-foreground prose-code:bg-muted prose-code:px-1.5 prose-code:py-0.5 prose-code:rounded prose-code:font-mono prose-code:text-sm',
            'prose-pre:bg-muted prose-pre:text-foreground prose-pre:border prose-pre:border-border',
            'prose-blockquote:border-l-primary prose-blockquote:text-muted-foreground prose-blockquote:italic',
            'prose-ul:text-foreground prose-ol:text-foreground',
            'prose-li:text-foreground prose-li:my-1',
            'prose-table:text-foreground prose-thead:border-b prose-thead:border-border',
            'prose-td:border-border prose-th:border-border',
            'prose-hr:border-border',
            'dark:prose-invert'
          )}>
            <MemoizedReactMarkdown
              remarkPlugins={[remarkGfm]}
            >
              {currentContent}
            </MemoizedReactMarkdown>
          </div>
        ) : artifactType === 'json' ? (
          <pre className="rounded-lg border border-fill-2 bg-fill-3 p-4 text-xs font-mono text-foreground overflow-x-auto">
            {(() => {
              try {
                return JSON.stringify(JSON.parse(currentContent), null, 2)
              } catch {
                return currentContent
              }
            })()}
          </pre>
        ) : (
          <pre className="rounded-lg border border-fill-2 bg-fill-3 p-4 text-sm font-mono text-foreground whitespace-pre-wrap leading-relaxed">
            {currentContent}
          </pre>
        )}
      </div>
    </div>
  )
}
