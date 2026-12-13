'use client'

import { Loader2 } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { useEndpointSchema, useEndpointSchemaPreview } from '@/hooks/use-projects'
import { isProjectApiError } from '@/lib/api/projects'
import { formatDefault, readRequestSchema } from '@/lib/projects/endpoint-schema'
import type { BindingMode } from '@/types/projects'

/**
 * Which binding to resolve the contract for: a saved endpoint row, or a draft
 * binding that has no row yet (the create dialog).
 */
export type SchemaSource =
  | { kind: 'saved'; endpointId: string }
  | {
      kind: 'draft'
      workflowId: string | null
      bindingMode: BindingMode
      pinnedDeploymentId: string | null
    }

function Note({ children }: { children: React.ReactNode }) {
  return <p className="rounded-lg bg-fill-3 p-3 text-xs text-(--text-secondary)">{children}</p>
}

/** Both routes answer with the same codes; neither is a request failure. */
function messageForError(error: unknown): string | null {
  if (!isProjectApiError(error)) return null
  switch (error.code) {
    case 'not_a_workflow_endpoint':
      return 'Assistant endpoints take a message rather than a request schema.'
    case 'endpoint_unavailable':
      return 'This endpoint has no live deployment. Deploy the workflow to publish its request contract — until then, calls to it cannot be served.'
    case 'workflow_not_found':
      return 'That workflow no longer exists in this organization.'
    case 'deployment_not_found':
      return 'That deployment no longer exists on this workflow.'
    case 'deployment_required':
      return 'Choose the deployment to pin, and its request contract appears here.'
    // The API layer drops the pin unless the mode is `pinned`, so these two
    // codes mean the request we built was wrong, not the admin's input.
    case 'pinned_deployment_not_allowed':
    case 'invalid_binding_mode':
      return 'Could not resolve the request schema for this binding.'
    default:
      return null
  }
}

/**
 * The endpoint's request body contract, read-only — this is what external
 * callers must satisfy, so it is presented as a fact about the binding, never as
 * an editable form.
 *
 * Both routes resolve through the runtime's own snapshot, so the preview is the
 * real contract and nothing is filtered client-side. The contract is
 * time-varying — a `live`-bound endpoint follows whichever deployment is active,
 * so a redeploy changes it with no edit to the endpoint — which is why the
 * deployment version sits above the field list rather than in a tooltip.
 */
export function RequestSchemaPreview({
  projectId,
  source,
}: {
  projectId: string
  source: SchemaSource
}) {
  const isSaved = source.kind === 'saved'

  // Both hooks always run; `enabled` decides which one actually fetches.
  const savedQuery = useEndpointSchema(
    projectId,
    isSaved ? source.endpointId : null,
    isSaved
  )
  const draftQuery = useEndpointSchemaPreview(
    projectId,
    {
      workflowId: isSaved ? null : source.workflowId,
      bindingMode: isSaved ? 'live' : source.bindingMode,
      pinnedDeploymentId: isSaved ? null : source.pinnedDeploymentId,
    },
    !isSaved
  )

  const query = isSaved ? savedQuery : draftQuery

  if (!isSaved && !source.workflowId) {
    return <Note>Select a workflow to see the request contract external callers must satisfy.</Note>
  }
  if (!isSaved && source.bindingMode === 'pinned' && !source.pinnedDeploymentId) {
    return <Note>Choose the deployment to pin, and its request contract appears here.</Note>
  }

  if (query.isLoading) {
    return (
      <div className="flex items-center gap-2 rounded-lg bg-fill-3 p-3 text-xs text-(--text-secondary)">
        <Loader2 size={12} className="animate-spin" aria-hidden="true" />
        Loading request schema…
      </div>
    )
  }

  if (query.error) {
    return <Note>{messageForError(query.error) ?? 'Could not load the request schema.'}</Note>
  }

  if (!query.data) return null

  const { schema, deployment_version, deployment_name, binding_mode } = query.data
  const fields = readRequestSchema(schema)

  return (
    <div className="space-y-1.5">
      <div className="flex items-center gap-2">
        <Badge variant="outline" className="font-mono">
          {deployment_version}
        </Badge>
        <span className="truncate text-xs text-(--text-tier-3)">
          {deployment_name} · {binding_mode === 'pinned' ? 'pinned' : 'live'} binding
        </span>
      </div>

      {fields.length === 0 ? (
        <Note>This deployment takes no request body fields.</Note>
      ) : (
        <ul className="divide-y divide-fill-2 overflow-hidden rounded-lg bg-fill-3">
          {fields.map(field => {
            const formattedDefault = field.hasDefault
              ? formatDefault(field.defaultValue)
              : null

            return (
              <li key={field.name} className="flex items-start gap-2 px-3 py-2">
                <span className="font-mono text-xs text-(--text-primary)">{field.name}</span>
                <Badge variant="outline" className="font-mono">
                  {field.type}
                </Badge>

                {/* Why a parameter is optional, not just that it is: the default
                    is what the endpoint uses when the caller omits the field. */}
                {(!field.required || formattedDefault !== null) && (
                  <span className="flex shrink-0 items-baseline gap-1 text-xs text-(--text-tier-3)">
                    {!field.required && <span>optional</span>}
                    {formattedDefault !== null && (
                      <>
                        {!field.required && <span aria-hidden="true">—</span>}
                        <span>defaults to</span>
                        <span
                          className="inline-block max-w-32 truncate align-bottom font-mono"
                          title={formattedDefault}
                        >
                          {formattedDefault}
                        </span>
                      </>
                    )}
                  </span>
                )}

                {field.description && (
                  <span className="min-w-0 flex-1 truncate text-xs text-(--text-tier-3)">
                    {field.description}
                  </span>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
