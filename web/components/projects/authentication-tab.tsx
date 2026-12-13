// Modified for the self-hosted version of ModuleX.
'use client'

import * as React from 'react'
import { Loader2, Users } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { QueryErrorState } from '@/components/ui/query-error-state'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { FormSection } from '@/components/projects/field'
import {
  hasVerifierErrors,
  initialVerifierState,
  validateVerifier,
  verifierStateFromRecord,
  VerifierFields,
  type VerifierFieldErrors,
  type VerifierFormState,
} from '@/components/projects/verifier-fields'
import {
  EXTERNAL_USERS_PAGE_SIZE,
  useProjectExternalUsers,
  useUpdateVerifier,
} from '@/hooks/use-projects'
import { isProjectApiError } from '@/lib/api/projects'
import type { ProjectDetail } from '@/types/projects'

function formatTimestamp(value: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString()
}

export function AuthenticationTab({ project }: { project: ProjectDetail }) {
  const updateVerifier = useUpdateVerifier(project.id)
  const [page, setPage] = React.useState(0)
  const usersQuery = useProjectExternalUsers(project.id, page)

  const serverState = React.useMemo<VerifierFormState>(
    () =>
      project.verifier
        ? verifierStateFromRecord(project.verifier)
        : initialVerifierState(project.verifier_provider),
    [project.verifier, project.verifier_provider]
  )

  const [form, setForm] = React.useState<VerifierFormState>(serverState)
  const [errors, setErrors] = React.useState<VerifierFieldErrors>({})

  // Re-seed when the server snapshot changes (first load, or after a save).
  React.useEffect(() => {
    setForm(serverState)
    setErrors({})
  }, [serverState])

  const dirty = JSON.stringify(form) !== JSON.stringify(serverState)

  const handleSave = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const nextErrors = validateVerifier(form)
    setErrors(nextErrors)
    if (hasVerifierErrors(nextErrors)) return

    try {
      await updateVerifier.mutateAsync({
        issuer: form.issuer.trim(),
        jwks_uri: form.jwks_uri.trim(),
        audience: form.audience.trim() || null,
        aud_policy: form.aud_policy,
        algorithms: form.algorithms,
        leeway_seconds: Number(form.leeway_seconds),
      })
      toast.success('Authentication updated')
    } catch (error) {
      if (isProjectApiError(error)) {
        if (error.code === 'invalid_issuer') {
          setErrors(current => ({ ...current, issuer: error.message }))
          return
        }
        if (error.code === 'invalid_jwks_uri') {
          setErrors(current => ({ ...current, jwks_uri: error.message }))
          return
        }
      }
      toast.error('Failed to update authentication', {
        description: error instanceof Error ? error.message : undefined,
      })
    }
  }

  const users = usersQuery.data?.items ?? []
  const total = usersQuery.data?.total ?? 0
  const hasNextPage = (page + 1) * EXTERNAL_USERS_PAGE_SIZE < total

  return (
    <div className="space-y-6">
      <Card className="p-4">
        <form noValidate onSubmit={handleSave} className="space-y-4">
          <FormSection
            title="Verify user tokens"
            description="This installation checks each request with the provider you selected when creating the project."
          >
            <VerifierFields
              state={form}
              onChange={setForm}
              errors={errors}
              providerLocked
              disabled={updateVerifier.isPending}
              idPrefix="auth-verifier"
            />
          </FormSection>

          <div className="flex justify-end gap-2 border-t border-fill-2 pt-4">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={!dirty || updateVerifier.isPending}
              onClick={() => {
                setForm(serverState)
                setErrors({})
              }}
            >
              Discard
            </Button>
            <Button type="submit" size="sm" disabled={!dirty || updateVerifier.isPending}>
              {updateVerifier.isPending && (
                <Loader2 size={14} className="animate-spin" aria-hidden="true" />
              )}
              Save changes
            </Button>
          </div>
        </form>
      </Card>

      <FormSection
        title="External users"
        description="Users appear here when your app sends their first authenticated request."
      >
        {usersQuery.error ? (
          <QueryErrorState
            description={(usersQuery.error as Error).message}
            onRetry={() => {
              void usersQuery.refetch()
            }}
          />
        ) : usersQuery.isLoading ? (
          <Skeleton className="h-40 w-full rounded-xl" />
        ) : (
          <>
            <div className="overflow-hidden rounded-xl border border-fill-2 bg-card">
              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead className="h-9 px-3">Subject</TableHead>
                    <TableHead className="h-9 px-3">Email</TableHead>
                    <TableHead className="h-9 px-3">Name</TableHead>
                    <TableHead className="h-9 px-3">First seen</TableHead>
                    <TableHead className="h-9 px-3">Last seen</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {users.length === 0 ? (
                    <TableRow className="hover:bg-transparent">
                      <TableCell colSpan={5} className="h-24 text-center text-muted-foreground">
                        <Users
                          size={16}
                          strokeWidth={1.5}
                          aria-hidden="true"
                          className="mx-auto mb-2"
                        />
                        No external users have called this project yet
                      </TableCell>
                    </TableRow>
                  ) : (
                    users.map(user => (
                      <TableRow key={user.id} className="h-10">
                        <TableCell className="px-3 py-2 font-mono text-xs">{user.subject}</TableCell>
                        {/* Firebase phone and anonymous auth carry no email. */}
                        <TableCell className="px-3 py-2">{user.email || '—'}</TableCell>
                        <TableCell className="px-3 py-2">{user.display_name || '—'}</TableCell>
                        <TableCell className="px-3 py-2 font-mono text-xs">
                          {formatTimestamp(user.first_seen_at)}
                        </TableCell>
                        <TableCell className="px-3 py-2 font-mono text-xs">
                          {formatTimestamp(user.last_seen_at)}
                        </TableCell>
                      </TableRow>
                    ))
                  )}
                </TableBody>
              </Table>
            </div>

            {(page > 0 || hasNextPage) && (
              <div className="flex items-center justify-between pt-2">
                <span className="text-xs text-(--text-tier-3)">
                  {total} {total === 1 ? 'user' : 'users'}
                </span>
                <div className="flex gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={page === 0}
                    onClick={() => setPage(current => Math.max(0, current - 1))}
                  >
                    Previous
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={!hasNextPage}
                    onClick={() => setPage(current => current + 1)}
                  >
                    Next
                  </Button>
                </div>
              </div>
            )}
          </>
        )}
      </FormSection>
    </div>
  )
}
