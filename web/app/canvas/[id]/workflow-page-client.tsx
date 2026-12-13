'use client'

import { useParams } from 'next/navigation'
import dynamic from 'next/dynamic'
import { AnimatedLogoLoader } from '@/components/organization-guard'

// Route-level code-split: the 5.5k-line WorkflowCanvas pulls in xyflow and the
// whole node-inspector/builder tree. Defer it to an on-demand chunk so the
// builder route's initial JS shrinks. ssr:false — the canvas is client-only.
const WorkflowCanvas = dynamic(
  () => import('@/components/workflow-canvas').then((m) => m.WorkflowCanvas),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-full w-full items-center justify-center bg-background">
        <AnimatedLogoLoader />
      </div>
    ),
  }
)

export function WorkflowPageClient() {
  const params = useParams()
  const workflowId = params?.id as string

  return (
    <div className="flex-1 h-full w-full">
      <WorkflowCanvas
        workflowId={workflowId}
        isNew={workflowId === 'new'}
      />
    </div>
  )
}
