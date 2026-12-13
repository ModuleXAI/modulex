import type { Metadata } from 'next'
import { redirect } from 'next/navigation'
import { ROUTES } from '@/lib/routes'

export const metadata: Metadata = { title: 'Workflow builder' }

export default function NewWorkflowRedirect() {
  redirect(ROUTES.CANVAS)
}
