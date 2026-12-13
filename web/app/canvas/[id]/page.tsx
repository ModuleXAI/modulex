import type { Metadata } from 'next'
import { WorkflowPageClient } from './workflow-page-client'

export const metadata: Metadata = { title: 'Workflow builder' }

export default async function WorkflowPage({
  params
}: {
  params: Promise<{ id: string }>
}) {
  const resolvedParams = await params

  // No key prop - let client handle workflow transitions smoothly
  return <WorkflowPageClient />
}
