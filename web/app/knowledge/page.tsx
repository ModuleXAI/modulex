"use client"

import * as React from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { AnimatePresence, motion } from 'motion/react'
import { Database, FileText, Plus, Search } from 'lucide-react'
import { toast } from 'sonner'

import { HeadBar } from '@/components/shell/head-bar'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { QueryErrorState } from '@/components/ui/query-error-state'
import { Skeleton } from '@/components/ui/skeleton'
import { CreateKBDialog } from '@/components/knowledge/create-kb-dialog'
import { KBDetailHeader } from '@/components/knowledge/kb-detail-header'
import { DocumentsTab } from '@/components/knowledge/documents-tab'
import { SearchTest } from '@/components/knowledge/search-test'
import { DocumentPreviewPanel } from '@/components/knowledge/document-preview-panel'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'

import { useKnowledgeBases } from '@/hooks/use-knowledge-bases'
import {
  useKnowledgeBase,
  useKBDocuments,
  useDeleteDocument,
  useRetryDocument,
} from '@/hooks/use-kb-documents'
import { track } from '@/lib/analytics'
import { getErrorMessage } from '@/lib/utils/get-error-message'
import { cn } from '@/lib/utils'
import type { KBDocument } from '@/types/knowledge-bases'

const TABS = [
  { id: 'documents', label: 'Documents', icon: FileText },
  { id: 'search', label: 'Search test', icon: Search },
] as const

type TabId = (typeof TABS)[number]['id']

function DetailSkeleton() {
  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <Skeleton className="h-5 w-56" />
        <Skeleton className="h-3 w-80" />
      </div>
      <div className="flex gap-8">
        {[...Array(4)].map((_, i) => (
          <div key={i} className="space-y-1.5">
            <Skeleton className="h-2.5 w-16" />
            <Skeleton className="h-4 w-12" />
          </div>
        ))}
      </div>
      <Skeleton className="h-9 w-full max-w-xs" />
      <Skeleton className="h-16 w-full rounded-lg" />
      <div className="space-y-2">
        {[...Array(3)].map((_, i) => (
          <Skeleton key={i} className="h-16 w-full rounded-lg" />
        ))}
      </div>
    </div>
  )
}

export default function KnowledgePage() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const pathname = usePathname()

  const {
    knowledgeBases,
    loading: listLoading,
    error: listError,
    refetch: refetchList,
  } = useKnowledgeBases()

  // URL-driven selection with the ratified no-bounce fallback: no ?kb= means
  // the first KB by list order, derived at render.
  const selectedKBId = searchParams.get('kb')
  const effectiveKBId = selectedKBId ?? knowledgeBases[0]?.id ?? null

  const detailQuery = useKnowledgeBase(effectiveKBId)
  const kb = detailQuery.data ?? null
  const documentsQuery = useKBDocuments(effectiveKBId)
  const hasProcessingDocs = !!documentsQuery.data?.some(
    d => d.status === 'pending' || d.status === 'processing'
  )

  const [activeTab, setActiveTab] = React.useState<TabId>('documents')
  const [createDialogOpen, setCreateDialogOpen] = React.useState(false)
  const [previewDocId, setPreviewDocId] = React.useState<string | null>(null)
  const [docToDelete, setDocToDelete] = React.useState<KBDocument | null>(null)

  const deleteDocument = useDeleteDocument(effectiveKBId ?? '')
  const retryDocument = useRetryDocument(effectiveKBId ?? '')

  const clearKBFromURL = React.useCallback(() => {
    const params = new URLSearchParams(searchParams.toString())
    params.delete('kb')
    const queryString = params.toString()
    router.replace(queryString ? `${pathname}?${queryString}` : pathname)
  }, [searchParams, router, pathname])

  // Reset per-KB view state when the selection changes.
  React.useEffect(() => {
    setActiveTab('documents')
    setPreviewDocId(null)
  }, [effectiveKBId])

  // An explicitly selected KB that fails to load (deleted, wrong org) falls
  // back to the first KB by clearing the param.
  React.useEffect(() => {
    if (detailQuery.isError && selectedKBId) {
      toast.error(getErrorMessage(detailQuery.error, 'Failed to load knowledge base'))
      clearKBFromURL()
    }
  }, [detailQuery.isError, detailQuery.error, selectedKBId, clearKBFromURL])

  // On org switch the RQ queries re-key and refetch themselves; just drop any
  // stranded selection from the URL.
  React.useEffect(() => {
    const onOrgChange = () => clearKBFromURL()
    window.addEventListener('organization-changed', onOrgChange)
    window.addEventListener('organization-cleared', onOrgChange)
    return () => {
      window.removeEventListener('organization-changed', onOrgChange)
      window.removeEventListener('organization-cleared', onOrgChange)
    }
  }, [clearKBFromURL])

  const handleRetryDocument = React.useCallback(
    (docId: string) => {
      retryDocument.mutate(docId, {
        onSuccess: () => toast.success('Processing restarted'),
        onError: e => toast.error(getErrorMessage(e, 'Failed to retry document')),
      })
    },
    [retryDocument]
  )

  const previewDoc = previewDocId
    ? (documentsQuery.data?.find(d => d.id === previewDocId) ?? null)
    : null

  return (
    <>
      <HeadBar label="Knowledge" showPanelButton />
      {/* Artifact-style split: opening a preview docks a panel on the right and
          narrows the content column; each side owns its scroll. */}
      <div className="flex min-h-0 flex-1 gap-3 overflow-hidden px-3 sm:px-4 lg:px-6">
        <div
          className={cn(
            'flex min-h-0 flex-col overflow-hidden py-2',
            previewDoc
              ? 'hidden lg:flex lg:w-[42%] lg:shrink-0'
              : 'mx-auto w-full max-w-4xl'
          )}
        >
          {listLoading || (effectiveKBId && !kb && detailQuery.isFetching) ? (
            <DetailSkeleton />
          ) : listError ? (
            <QueryErrorState
              description={getErrorMessage(listError, 'Failed to load knowledge bases')}
              onRetry={() => refetchList()}
            />
          ) : !kb ? (
            <div className="flex min-h-[50vh] items-center justify-center">
              <EmptyState
                icon={Database}
                title="No knowledge bases yet"
                description="Knowledge bases store documents for AI-powered semantic search. Create your first one to get started"
                className="border-none"
                action={
                  <Button
                    variant="secondary"
                    size="sm"
                    className="mt-1 gap-1.5"
                    onClick={() => {
                      track('knowledge_base_create_clicked')
                      setCreateDialogOpen(true)
                    }}
                  >
                    <Plus size={14} strokeWidth={2} aria-hidden="true" />
                    Create knowledge base
                  </Button>
                }
              />
            </div>
          ) : (
            <div className="flex min-h-0 flex-1 flex-col gap-4">
              {/* Header + tabs are pinned; only the tab body scrolls. */}
              <KBDetailHeader
                kb={kb}
                processing={hasProcessingDocs}
                onDeleted={clearKBFromURL}
              />

              <div role="tablist" aria-label="Knowledge base sections" className="flex items-center gap-4 border-b border-fill-2">
                {TABS.map(tab => {
                  const active = activeTab === tab.id
                  return (
                    <button
                      key={tab.id}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      onClick={() => setActiveTab(tab.id)}
                      className={cn(
                        'relative flex h-9 items-center gap-1.5 text-xs font-medium transition-colors focus:outline-none focus-visible:shadow-focus',
                        active ? 'text-foreground' : 'text-muted-foreground hover:text-foreground'
                      )}
                    >
                      <tab.icon size={14} strokeWidth={1.5} aria-hidden="true" />
                      {tab.label}
                      {active && (
                        <motion.span
                          layoutId="kb-tab-underline"
                          className="absolute inset-x-0 -bottom-px h-0.5 rounded-full bg-primary"
                          transition={{ duration: 0.15, ease: [0.6, 0.6, 0, 1] }}
                        />
                      )}
                    </button>
                  )
                })}
              </div>

              <AnimatePresence initial={false} mode="wait">
                <motion.div
                  key={`${kb.id}-${activeTab}`}
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  transition={{ duration: 0.15, ease: [0.6, 0.6, 0, 1] }}
                  className="flex min-h-0 flex-1 flex-col"
                >
                  {activeTab === 'documents' ? (
                    <DocumentsTab
                      kb={kb}
                      onPreview={setPreviewDocId}
                      onDeleteRequest={setDocToDelete}
                      onRetryDocument={handleRetryDocument}
                    />
                  ) : (
                    <SearchTest knowledgeBaseId={kb.id} onOpenDocument={setPreviewDocId} />
                  )}
                </motion.div>
              </AnimatePresence>
            </div>
          )}

        </div>

        <AnimatePresence>
          {previewDoc && kb && (
            <DocumentPreviewPanel
              key={previewDoc.id}
              kbId={kb.id}
              doc={previewDoc}
              onClose={() => setPreviewDocId(null)}
              onRetry={handleRetryDocument}
              onDelete={doc => setDocToDelete(doc)}
              className="my-2 min-w-0 flex-1"
            />
          )}
        </AnimatePresence>
      </div>

      <CreateKBDialog
        open={createDialogOpen}
        onOpenChange={setCreateDialogOpen}
        onSuccess={refetchList}
      />

      <AlertDialog open={!!docToDelete} onOpenChange={open => { if (!open) setDocToDelete(null) }}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete document?</AlertDialogTitle>
            <AlertDialogDescription>
              This permanently deletes{' '}
              <span className="font-mono">{docToDelete?.filename}</span> and its indexed
              chunks from this knowledge base.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              onClick={() => {
                if (docToDelete) {
                  const doomed = docToDelete
                  deleteDocument.mutate(doomed.id, {
                    onSuccess: () => toast.success('Document deleted'),
                    onError: e =>
                      toast.error(getErrorMessage(e, 'Failed to delete document')),
                  })
                  if (previewDocId === doomed.id) setPreviewDocId(null)
                }
                setDocToDelete(null)
              }}
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}
