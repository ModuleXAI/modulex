// Modified for the self-hosted version of ModuleX.
'use client'

import { useState, useEffect, useCallback } from 'react'
import { useSettingsDialogStore } from '@/stores/settings-dialog-store'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from '@/components/ui/collapsible'
import { Loader2, AlertCircle, ChevronDown, Database, BookOpen, Layers, Settings2 } from 'lucide-react'
import { toast } from 'sonner'

import { knowledgeBasesAPI } from '@/lib/api/knowledge-bases'
import { isWorkspaceLimitError } from '@/lib/api/limit-error'
import { handleWorkspaceLimit } from '@/lib/limits/notice'
import { track } from '@/lib/analytics'
import { cn } from '@/lib/utils'
import type { CreateKnowledgeBaseRequest, EmbeddingConfig } from '@/types/knowledge-bases'
import { EmbeddingModelSelectorCompact } from './embedding-model-selector-compact'

interface CreateKBDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  onSuccess?: () => void
}

const CHUNK_SIZE_MIN = 100
const CHUNK_SIZE_MAX = 4000
const CHUNK_OVERLAP_MIN = 0
const CHUNK_OVERLAP_MAX = 1000

const clamp = (value: number, min: number, max: number) =>
  Math.min(Math.max(Math.round(value), min), max)

export function CreateKBDialog({ open, onOpenChange, onSuccess }: CreateKBDialogProps) {
  const openSettings = useSettingsDialogStore(state => state.openSettings)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [chunkSize, setChunkSize] = useState('1000')
  const [chunkOverlap, setChunkOverlap] = useState('200')
  const [chunkSizeError, setChunkSizeError] = useState<string | null>(null)
  const [chunkOverlapError, setChunkOverlapError] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const [advancedOpen, setAdvancedOpen] = useState(false)

  // Embedding config state
  const [embeddingConfig, setEmbeddingConfig] = useState<EmbeddingConfig | null>(null)
  const [embeddingError, setEmbeddingError] = useState<string | null>(null)

  // Reset form when dialog opens/closes
  useEffect(() => {
    if (open) {
      setName('')
      setDescription('')
      setChunkSize('1000')
      setChunkOverlap('200')
      setChunkSizeError(null)
      setChunkOverlapError(null)
      setEmbeddingConfig(null)
      setEmbeddingError(null)
      setAdvancedOpen(false)
    }
  }, [open])

  const handleChunkSizeBlur = () => {
    if (chunkSize.trim() === '' || Number.isNaN(Number(chunkSize))) {
      setChunkSizeError(`Enter a chunk size between ${CHUNK_SIZE_MIN} and ${CHUNK_SIZE_MAX}.`)
      return
    }
    setChunkSize(String(clamp(Number(chunkSize), CHUNK_SIZE_MIN, CHUNK_SIZE_MAX)))
    setChunkSizeError(null)
  }

  const handleChunkOverlapBlur = () => {
    if (chunkOverlap.trim() === '' || Number.isNaN(Number(chunkOverlap))) {
      setChunkOverlapError(`Enter an overlap between ${CHUNK_OVERLAP_MIN} and ${CHUNK_OVERLAP_MAX}.`)
      return
    }
    let next = clamp(Number(chunkOverlap), CHUNK_OVERLAP_MIN, CHUNK_OVERLAP_MAX)
    const size = Number(chunkSize)
    if (chunkSize.trim() !== '' && !Number.isNaN(size) && next >= size) {
      next = Math.max(CHUNK_OVERLAP_MIN, size - 1)
    }
    setChunkOverlap(String(next))
    setChunkOverlapError(null)
  }

  const validateChunking = (): { size: number; overlap: number } | null => {
    const size = Number(chunkSize)
    const overlap = Number(chunkOverlap)
    let valid = true

    if (chunkSize.trim() === '' || Number.isNaN(size) || size < CHUNK_SIZE_MIN || size > CHUNK_SIZE_MAX) {
      setChunkSizeError(`Enter a chunk size between ${CHUNK_SIZE_MIN} and ${CHUNK_SIZE_MAX}.`)
      valid = false
    } else {
      setChunkSizeError(null)
    }

    if (chunkOverlap.trim() === '' || Number.isNaN(overlap) || overlap < CHUNK_OVERLAP_MIN || overlap > CHUNK_OVERLAP_MAX) {
      setChunkOverlapError(`Enter an overlap between ${CHUNK_OVERLAP_MIN} and ${CHUNK_OVERLAP_MAX}.`)
      valid = false
    } else if (valid && overlap >= size) {
      setChunkOverlapError('Overlap must be less than the chunk size. Lower the overlap or raise the chunk size.')
      valid = false
    } else {
      setChunkOverlapError(null)
    }

    return valid ? { size, overlap } : null
  }

  const handleCreate = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()

    if (!name.trim()) {
      toast.error('Name is required')
      return
    }

    const chunking = validateChunking()
    if (!chunking) {
      setAdvancedOpen(true)
      return
    }

    setCreating(true)
    setEmbeddingError(null)

    try {
      const request: CreateKnowledgeBaseRequest = {
        name: name.trim(),
        description: description.trim() || undefined,
        chunking_config: {
          strategy: 'recursive',
          chunk_size: chunking.size,
          chunk_overlap: chunking.overlap,
        },
      }

      // Add embedding config if model is selected
      if (embeddingConfig?.model_id) {
        request.embedding_config = {
          integration_name: embeddingConfig.integration_name,
          provider_id: embeddingConfig.provider_id,
          model_id: embeddingConfig.model_id,
          dimension: embeddingConfig.dimension,
          credential_id: embeddingConfig.credential_id || undefined,
        }
      }

      await knowledgeBasesAPI.create(request)
      track('knowledge_base_created')
      toast.success('Knowledge base created')

      onSuccess?.()
      onOpenChange(false)
    } catch (e: any) {
      const errorMessage = e?.message || 'Failed to create knowledge base'

      // Quota/limit denial: read the structured envelope (code/current/limit)
      // via the shared CTA mapper instead of regex-parsing the human string.
      if (isWorkspaceLimitError(e)) {
        handleWorkspaceLimit(e, {
          resourceLabel: 'knowledge base',
        })
      } else if (errorMessage.toLowerCase().includes('no embedding-capable credentials') ||
          errorMessage.toLowerCase().includes('embedding model support')) {
        setEmbeddingError('Please configure an embedding provider credential')
        setAdvancedOpen(true)
        toast.error('Please configure an embedding provider credential')
      } else {
        toast.error(errorMessage)
      }
    } finally {
      setCreating(false)
    }
  }

  const handleClose = (isOpen: boolean) => {
    if (!creating) {
      onOpenChange(isOpen)
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleClose}>
      <DialogContent className="w-[calc(100vw-2rem)] max-w-[720px] h-auto max-h-[calc(100dvh-2rem)] sm:max-h-[calc(100dvh-4rem)] md:h-[480px] overflow-hidden p-0">
        <div className="flex flex-col md:flex-row h-full max-h-[calc(100dvh-2rem)] sm:max-h-[calc(100dvh-4rem)] md:max-h-none">
          {/* Left Panel - Context/Visual - Hidden on mobile/tablet */}
          <div className="hidden lg:flex lg:w-[240px] xl:w-[260px] flex-col bg-muted border-r border-border p-5">
            <DialogHeader className="space-y-3">
              <div className="w-10 h-10 rounded-xl bg-primary/10 flex items-center justify-center">
                <Database size={16} strokeWidth={1.5} className="text-primary" />
              </div>
              <div>
                <DialogTitle className="text-base font-semibold">
                  Create knowledge base
                </DialogTitle>
                <DialogDescription className="text-xs text-muted-foreground mt-1">
                  Store and retrieve documents for AI-powered search
                </DialogDescription>
              </div>
            </DialogHeader>

            <div className="mt-6 space-y-3 flex-1">
              <div className="flex items-center gap-3">
                <div className="w-7 h-7 rounded-lg bg-card border border-border flex items-center justify-center shrink-0">
                  <BookOpen size={14} strokeWidth={1.5} className="text-muted-foreground" />
                </div>
                <div>
                  <p className="text-xs font-medium">Documents</p>
                  <p className="text-xs text-muted-foreground">PDF, TXT, MD, DOCX</p>
                </div>
              </div>

              <div className="flex items-center gap-3">
                <div className="w-7 h-7 rounded-lg bg-card border border-border flex items-center justify-center shrink-0">
                  <Layers size={14} strokeWidth={1.5} className="text-muted-foreground" />
                </div>
                <div>
                  <p className="text-xs font-medium">Smart Chunking</p>
                  <p className="text-xs text-muted-foreground">Auto-split for retrieval</p>
                </div>
              </div>

              <div className="flex items-center gap-3">
                <div className="w-7 h-7 rounded-lg bg-card border border-border flex items-center justify-center shrink-0">
                  <Settings2 size={14} strokeWidth={1.5} className="text-muted-foreground" />
                </div>
                <div>
                  <p className="text-xs font-medium">Embeddings</p>
                  <p className="text-xs text-muted-foreground">Local by default</p>
                </div>
              </div>
            </div>

            <div className="pt-4 border-t border-border">
              <p className="text-xs text-muted-foreground leading-relaxed">
                Knowledge bases enable semantic search across your documents.
              </p>
            </div>
          </div>

          {/* Right Panel - Form */}
          <form noValidate onSubmit={handleCreate} className="flex-1 flex flex-col min-h-0">
            {/* Mobile/Tablet Header */}
            <div className="lg:hidden p-4 pb-3 border-b border-border">
              <DialogHeader>
                <div className="flex items-center gap-2">
                  <div className="w-8 h-8 rounded-lg bg-primary/10 flex items-center justify-center">
                    <Database size={16} strokeWidth={1.5} className="text-primary" />
                  </div>
                  <div>
                    <DialogTitle className="text-sm font-semibold">
                      Create knowledge base
                    </DialogTitle>
                    <DialogDescription className="text-xs text-muted-foreground">
                      Store and retrieve documents
                    </DialogDescription>
                  </div>
                </div>
              </DialogHeader>
            </div>

            {/* Form Content */}
            <div className="flex-1 p-4 sm:p-5 lg:p-6 overflow-y-auto">
              <div className="space-y-3 sm:space-y-4">
                <div className="space-y-1.5">
                  <Label htmlFor="kb-name" className="text-xs font-medium">
                    Name <span className="text-destructive" aria-hidden="true">*</span>
                  </Label>
                  <Input
                    id="kb-name"
                    name="kbName"
                    autoComplete="off"
                    spellCheck={false}
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="My Knowledge Base"
                    required
                    className="h-9 text-sm border-(--field-border) hover:border-(--field-border) focus-visible:border-(--border-strong) bg-(--field-bg)"
                    disabled={creating}
                    autoFocus
                  />
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="kb-description" className="text-xs font-medium">
                    Description <span className="text-muted-foreground text-xs">(optional)</span>
                  </Label>
                  <Textarea
                    id="kb-description"
                    name="kbDescription"
                    autoComplete="off"
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    placeholder="Describe your knowledge base…"
                    rows={2}
                    className="text-sm border-(--field-border) hover:border-(--field-border) focus-visible:border-(--border-strong) bg-(--field-bg) resize-none min-h-[60px] sm:min-h-[72px]"
                    disabled={creating}
                  />
                </div>

                {/* Advanced settings — collapsed by default; defaults apply untouched */}
                <Collapsible
                  open={advancedOpen}
                  onOpenChange={setAdvancedOpen}
                  className="group/advanced"
                >
                  <div
                    className={cn(
                      'rounded-lg border border-(--field-border) bg-(--peek-bg) transition-colors',
                      advancedOpen && 'bg-(--field-section-bg)'
                    )}
                  >
                    <CollapsibleTrigger
                      type="button"
                      disabled={creating}
                      className="flex h-[34px] w-full cursor-pointer items-center justify-between gap-2 rounded-lg px-3 text-left focus-visible:shadow-focus"
                    >
                      <span className="flex min-w-0 items-center gap-2">
                        <Settings2 size={14} strokeWidth={1.5} className="text-muted-foreground" aria-hidden="true" />
                        <span className="truncate text-sm font-medium">Advanced settings</span>
                      </span>
                      <span className="flex shrink-0 items-center gap-2">
                        {!advancedOpen && (
                          <span className="text-2xs text-muted-foreground">Defaults applied</span>
                        )}
                        {embeddingError && !advancedOpen && (
                          <AlertCircle size={14} strokeWidth={1.5} className="text-destructive" aria-hidden="true" />
                        )}
                        <ChevronDown
                          size={14}
                          strokeWidth={1.5}
                          className="text-muted-foreground transition-transform duration-200 group-data-[state=open]/advanced:rotate-180"
                        />
                      </span>
                    </CollapsibleTrigger>

                    <CollapsibleContent>
                      <div className="space-y-4 px-3 pb-3 pt-1">
                        <div className="space-y-3">
                          <div className="flex items-center gap-2">
                            <div className="w-1 h-3.5 rounded-full bg-primary/60" />
                            <span className="text-2xs font-medium text-muted-foreground uppercase tracking-wider">Chunking</span>
                          </div>

                          <div className="grid grid-cols-2 items-start gap-3">
                            <div className="space-y-1.5">
                              <Label htmlFor="chunk-size" className="text-xs font-medium">
                                Chunk size <span className="text-destructive" aria-hidden="true">*</span>
                              </Label>
                              <Input
                                id="chunk-size"
                                name="chunkSize"
                                type="number"
                                inputMode="numeric"
                                value={chunkSize}
                                onChange={(e) => setChunkSize(e.target.value)}
                                onBlur={handleChunkSizeBlur}
                                min={CHUNK_SIZE_MIN}
                                max={CHUNK_SIZE_MAX}
                                required
                                aria-invalid={chunkSizeError ? true : undefined}
                                aria-describedby={chunkSizeError ? 'chunk-size-hint chunk-size-error' : 'chunk-size-hint'}
                                className={cn('h-9 text-sm border-(--field-border) hover:border-(--field-border) focus-visible:border-(--border-strong) bg-(--field-bg)', chunkSizeError && 'border-destructive')}
                                disabled={creating}
                              />
                              <p id="chunk-size-hint" className="text-xs text-muted-foreground">
                                {CHUNK_SIZE_MIN}–{CHUNK_SIZE_MAX}
                              </p>
                              {chunkSizeError && (
                                <p id="chunk-size-error" className="text-xs text-destructive">
                                  {chunkSizeError}
                                </p>
                              )}
                            </div>
                            <div className="space-y-1.5">
                              <Label htmlFor="chunk-overlap" className="text-xs font-medium">
                                Overlap <span className="text-destructive" aria-hidden="true">*</span>
                              </Label>
                              <Input
                                id="chunk-overlap"
                                name="chunkOverlap"
                                type="number"
                                inputMode="numeric"
                                value={chunkOverlap}
                                onChange={(e) => setChunkOverlap(e.target.value)}
                                onBlur={handleChunkOverlapBlur}
                                min={CHUNK_OVERLAP_MIN}
                                max={CHUNK_OVERLAP_MAX}
                                required
                                aria-invalid={chunkOverlapError ? true : undefined}
                                aria-describedby={chunkOverlapError ? 'chunk-overlap-hint chunk-overlap-error' : 'chunk-overlap-hint'}
                                className={cn('h-9 text-sm border-(--field-border) hover:border-(--field-border) focus-visible:border-(--border-strong) bg-(--field-bg)', chunkOverlapError && 'border-destructive')}
                                disabled={creating}
                              />
                              <p id="chunk-overlap-hint" className="text-xs text-muted-foreground">
                                {CHUNK_OVERLAP_MIN}–{CHUNK_OVERLAP_MAX}, less than chunk size
                              </p>
                              {chunkOverlapError && (
                                <p id="chunk-overlap-error" className="text-xs text-destructive">
                                  {chunkOverlapError}
                                </p>
                              )}
                            </div>
                          </div>
                        </div>

                        <div className="space-y-3">
                          <div className="flex items-center gap-2">
                            <div className="w-1 h-3.5 rounded-full bg-primary/60" />
                            <span className="text-2xs font-medium text-muted-foreground uppercase tracking-wider">Embedding</span>
                            <span className="text-xs text-muted-foreground">(optional)</span>
                            {embeddingError && (
                              <AlertCircle size={14} strokeWidth={1.5} className="text-destructive" aria-hidden="true" />
                            )}
                          </div>

                          <EmbeddingModelSelectorCompact
                            value={embeddingConfig}
                            onChange={setEmbeddingConfig}
                            disabled={creating}
                            error={embeddingError}
                          />
                        </div>
                      </div>
                    </CollapsibleContent>
                  </div>
                </Collapsible>
              </div>
            </div>

            {/* Footer */}
            <div className="border-t border-(--peek-footer-border) px-4 py-3 sm:px-5 sm:py-4 lg:px-6 bg-(--peek-footer-bg)">
              <div className="flex flex-col-reverse sm:flex-row sm:justify-end gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={() => handleClose(false)}
                  disabled={creating}
                  className="h-9 w-full px-4 text-xs sm:w-auto"
                >
                  Cancel
                </Button>
                <Button
                  type="submit"
                  size="sm"
                  disabled={creating || !name.trim()}
                  className="h-9 w-full gap-2 px-4 text-xs sm:w-auto"
                >
                  {creating ? (
                    <>
                      <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden="true" />
                      Creating…
                    </>
                  ) : (
                    'Create'
                  )}
                </Button>
              </div>
            </div>
          </form>
        </div>
      </DialogContent>
    </Dialog>
  )
}
