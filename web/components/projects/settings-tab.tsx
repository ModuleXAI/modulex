'use client'

import * as React from 'react'
import { useRouter } from 'next/navigation'
import { Globe, Loader2, Plus, X } from 'lucide-react'
import { toast } from 'sonner'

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
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { CopyButton } from '@/components/projects/copy-button'
import { DomainCheckResult } from '@/components/projects/domain-check-result'
import { Field, FormSection } from '@/components/projects/field'
import { useDeleteProject, useUpdateProject, useVerifyCustomDomain } from '@/hooks/use-projects'
import { isProjectApiError } from '@/lib/api/projects'
import { normalizeOrigin, projectHostname, validateOrigin } from '@/lib/projects/origins'
import { domainStatusKind, domainStatusLabel, projectBaseUrl } from '@/lib/projects/status'
import { ROUTES } from '@/lib/routes'
import { statusBadgeClass } from '@/lib/status-styles'
import { cn } from '@/lib/utils'
import type { CustomDomainCheck, ProjectDetail } from '@/types/projects'

/**
 * The reason a binding failed, when the server states one.
 *
 * Read off `settings`, which is a free-form blob, so this narrows rather than
 * trusting a declared field.
 *
 * Both `custom_domain_error` and `custom_domain_status = 'failed'` are written
 * by the reconciler in the backend repo's
 * `.github/workflows/projects-custom-domains.yml` — psql inside a GitHub Actions
 * job, not Python. Searching the backend's source for either name finds nothing,
 * which is exactly why this looked like dead code once already. It is live: the
 * same workflow clears the key on success and sets it, truncated to 400 chars,
 * on failure.
 */
function domainFailureReason(project: ProjectDetail): string | null {
  const reason = project.settings?.custom_domain_error
  return typeof reason === 'string' && reason.trim() ? reason : null
}

export function SettingsTab({ project }: { project: ProjectDetail }) {
  const router = useRouter()
  const updateProject = useUpdateProject(project.id)
  const verifyDomain = useVerifyCustomDomain(project.id)
  const deleteProject = useDeleteProject()

  const baseUrl = projectBaseUrl(project)
  const hostname = projectHostname(project.base_url)
  const verification = project.custom_domain_verification

  // ---- Custom domain ----
  const [domain, setDomain] = React.useState(project.custom_domain ?? '')
  const [domainError, setDomainError] = React.useState<string | null>(null)
  const [check, setCheck] = React.useState<CustomDomainCheck | null>(null)

  React.useEffect(() => {
    setDomain(project.custom_domain ?? '')
    setDomainError(null)
    // The diagnosis belongs to the domain it was run against; keeping it across
    // a change would describe records for a name nobody is looking at.
    setCheck(null)
  }, [project.custom_domain])

  /**
   * Save the domain if it changed, then check its DNS.
   *
   * These are two calls because they are two different things: PATCH stores the
   * name and resets the status to `pending`, and only the verify endpoint reads
   * the customer's records. Sending the PATCH alone — which is what this button
   * used to do — left the project unable to leave `pending` at all.
   *
   * No client-side apex check before either: label counting cannot tell
   * `acme.co.uk` from `api.acme.com`, and the API answers with the precise
   * refusal and a concrete suggestion.
   */
  const submitDomain = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const value = domain.trim().toLowerCase()

    if (!value) {
      setDomainError('Enter the domain your customers will call')
      return
    }
    if (!/^[a-z0-9.-]+\.[a-z]{2,}$/.test(value)) {
      setDomainError('Enter a hostname such as api.example.com — no scheme, no path')
      return
    }

    try {
      if (value !== project.custom_domain) {
        await updateProject.mutateAsync({ custom_domain: value })
      }

      const result = await verifyDomain.mutateAsync()
      setCheck(result)

      // A check that does not pass is a normal answer, not an error: the admin
      // presses this repeatedly while DNS propagates. It must not read as a
      // failure, and it must not sound final.
      if (result.ok) {
        toast.success('DNS records verified')
      } else {
        toast('DNS is not ready yet', {
          description: 'The records below show what is still missing.',
        })
      }
    } catch (error) {
      if (isProjectApiError(error) && error.code === 'custom_domain_conflict') {
        setDomainError('That domain is already claimed by another project')
        return
      }
      toast.error('Failed to check the domain', {
        description: error instanceof Error ? error.message : undefined,
      })
    }
  }

  const clearDomain = async () => {
    try {
      await updateProject.mutateAsync({ clear_custom_domain: true })
      setCheck(null)
      toast.success('Custom domain removed')
    } catch (error) {
      toast.error('Failed to remove domain', {
        description: error instanceof Error ? error.message : undefined,
      })
    }
  }

  // ---- Allowed origins ----
  const origins = project.settings?.allowed_origins ?? []
  const [newOrigin, setNewOrigin] = React.useState('')
  const [originError, setOriginError] = React.useState<string | null>(null)

  const saveOrigins = async (next: string[]) => {
    try {
      await updateProject.mutateAsync({
        settings: { ...(project.settings ?? {}), allowed_origins: next },
      })
    } catch (error) {
      toast.error('Failed to update allowed origins', {
        description: error instanceof Error ? error.message : undefined,
      })
      throw error
    }
  }

  const addOrigin = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const error = validateOrigin(newOrigin)
    setOriginError(error)
    if (error) return

    const normalized = normalizeOrigin(newOrigin)
    if (origins.includes(normalized)) {
      setOriginError('That origin is already allowed')
      return
    }

    try {
      await saveOrigins([...origins, normalized])
      setNewOrigin('')
      toast.success('Origin added')
    } catch {
      /* toast already raised */
    }
  }

  const removeOrigin = async (origin: string) => {
    try {
      await saveOrigins(origins.filter(item => item !== origin))
      toast.success('Origin removed')
    } catch {
      /* toast already raised */
    }
  }

  // ---- Danger zone ----
  const [deleteOpen, setDeleteOpen] = React.useState(false)
  const [deleteConfirmation, setDeleteConfirmation] = React.useState('')

  React.useEffect(() => {
    if (!deleteOpen) setDeleteConfirmation('')
  }, [deleteOpen])

  /**
   * Type-to-confirm on the SUBDOMAIN LABEL, not the slug. Deleting a project is
   * only half-irreversible: the slug is freed and reusable inside the org
   * immediately, while the hostname is burned forever — including where no
   * projects apex is configured, since the label is minted and tombstoned
   * regardless of whether a `base_url` can be composed from it.
   *
   * Deliberately no fallback to the slug. Degrading to the reversible half would
   * ask the admin to acknowledge the wrong thing — the very confusion this token
   * exists to prevent. The label is non-null per the API contract, so an empty
   * one means the record is incomplete: block the delete and say so rather than
   * silently accepting a weaker confirmation.
   */
  const confirmToken = (project.subdomain_label ?? '').trim()
  const canDelete = confirmToken.length > 0
  const canConfirmDelete = (): boolean =>
    canDelete && deleteConfirmation.trim() === confirmToken

  const confirmDelete = async () => {
    try {
      await deleteProject.mutateAsync(project.id)
      toast.success('Project deleted')
      setDeleteOpen(false)
      router.push(ROUTES.PROJECTS)
    } catch (error) {
      toast.error('Failed to delete project', {
        description: error instanceof Error ? error.message : undefined,
      })
    }
  }

  // Verify is a two-call sequence; the button stays busy for both halves.
  const saving = updateProject.isPending || verifyDomain.isPending

  return (
    <div className="space-y-6">
      <Card className="space-y-4 p-4">
        <FormSection
          title="Base URL"
          description="The hostname ModuleX minted for this project. External callers reach every endpoint under it."
        >
          {baseUrl ? (
            <div className="flex items-center gap-1 rounded-lg bg-fill-3 px-3 py-2">
              <span className="min-w-0 flex-1 truncate font-mono text-xs">{baseUrl}</span>
              <CopyButton value={baseUrl} label="base URL" />
            </div>
          ) : (
            <p className="rounded-lg bg-fill-3 px-3 py-2 text-xs text-(--text-secondary)">
              Pending — this environment has no projects apex configured yet.
            </p>
          )}
        </FormSection>
      </Card>

      {/* An environment that offers no custom domains gets no section at all —
          distinct from `custom_domain_verification: null`, which only means no
          domain is configured yet. `base_url` being null is a third, unrelated
          signal (no projects apex) and must not be reused here. */}
      {project.custom_domains_supported && (
      <Card className="space-y-4 p-4">
        <FormSection
          title="Custom domain"
          description="Serve this project from your own hostname instead of the ModuleX subdomain."
        >
          <div className="flex items-center gap-2">
            <Badge
              className={cn(
                'before:border-transparent',
                statusBadgeClass[domainStatusKind[project.custom_domain_status]]
              )}
            >
              {domainStatusLabel[project.custom_domain_status]}
            </Badge>
            {project.custom_domain && (
              <span className="font-mono text-xs text-(--text-secondary)">
                {project.custom_domain}
              </span>
            )}
          </div>

          {/* `verifying` is work in flight, not a stalled spinner. Without saying
              so the badge reads as hung, and an admin who has already done
              everything asked goes looking for a step that does not exist. */}
          {project.custom_domain_status === 'verifying' && (
            <p className="text-xs text-(--text-secondary)">
              DNS looks right. The certificate is being issued — that usually takes 5 to 20
              minutes and needs nothing further from you. Reload this page to see when it goes
              live.
            </p>
          )}

          <form noValidate onSubmit={submitDomain} className="space-y-3">
            <Field id="custom-domain" label="Domain" error={domainError}>
              {field => (
                <div className="flex gap-2">
                  <Input
                    {...field}
                    value={domain}
                    onChange={event => {
                      setDomain(event.target.value)
                      setDomainError(null)
                    }}
                    placeholder="api.example.com"
                    className="font-mono"
                    autoComplete="off"
                    spellCheck={false}
                    disabled={saving}
                  />
                  <Button type="submit" size="sm" disabled={saving}>
                    {saving && <Loader2 size={14} className="animate-spin" aria-hidden="true" />}
                    Verify
                  </Button>
                  {project.custom_domain && (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={saving}
                      onClick={clearDomain}
                    >
                      Remove
                    </Button>
                  )}
                </div>
              )}
            </Field>
          </form>

          {check && <DomainCheckResult check={check} />}

          {/* Records are served, never derived. A null verification means the
              project has no domain yet or the environment does not offer them —
              either way there is no record table worth rendering. */}
          {!check &&
            verification &&
            (project.custom_domain_status === 'pending' ||
              project.custom_domain_status === 'verifying') && (
              <div className="space-y-3 rounded-lg bg-fill-3 p-3">
                <p className="text-xs text-(--text-secondary)">
                  We&apos;ll provision this domain and let you know when it is live. In the
                  meantime, add these records at your DNS provider.
                </p>

                <div className="space-y-2">
                  <div className="flex items-center gap-2">
                    <Badge variant="outline" className="font-mono">
                      CNAME
                    </Badge>
                    <span className="shrink-0 font-mono text-xs text-(--text-secondary)">
                      {project.custom_domain}
                    </span>
                    <span className="text-xs text-(--text-tier-3)">→</span>
                    <span className="min-w-0 flex-1 truncate font-mono text-xs">
                      {verification.cname_target}
                    </span>
                    <CopyButton value={verification.cname_target} label="CNAME target" />
                  </div>

                  <div className="flex items-center gap-2">
                    <Badge variant="outline" className="font-mono">
                      TXT
                    </Badge>
                    <span className="shrink-0 font-mono text-xs text-(--text-secondary)">
                      {verification.txt_name}
                    </span>
                    <span className="text-xs text-(--text-tier-3)">→</span>
                    <span className="min-w-0 flex-1 truncate font-mono text-xs">
                      {verification.txt_value}
                    </span>
                    <CopyButton value={verification.txt_value} label="TXT value" />
                  </div>
                </div>
              </div>
            )}

          {/* `failed` means a binding we attempted and could not complete — not a
              DNS check that did not pass, which leaves the status alone. The
              reason is the server's to state; `custom_domain_error` is not
              populated today, so the fallback has to stand on its own rather
              than trail off into a blank. */}
          {project.custom_domain_status === 'failed' && (
            <p className="rounded-lg bg-(--status-danger-0) p-3 text-xs text-(--status-danger-1)">
              {domainFailureReason(project) ??
                'We could not finish setting up this domain. Press Verify to re-check the records.'}
            </p>
          )}
        </FormSection>
      </Card>
      )}

      <Card className="space-y-4 p-4">
        <FormSection
          title="Allowed origins"
          description="Origins your web app calls this project from. Without a match, browser calls are refused; server-to-server calls are unaffected."
        >
          {origins.length > 0 && (
            <ul className="divide-y divide-fill-2 overflow-hidden rounded-lg bg-fill-3">
              {origins.map(origin => (
                <li key={origin} className="flex items-center gap-2 px-3 py-2">
                  <Globe
                    size={14}
                    strokeWidth={1.5}
                    aria-hidden="true"
                    className="shrink-0 text-(--text-secondary)"
                  />
                  <span className="min-w-0 flex-1 truncate font-mono text-xs">{origin}</span>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    aria-label={`Remove ${origin}`}
                    disabled={saving}
                    onClick={() => removeOrigin(origin)}
                  >
                    <X size={14} strokeWidth={1.5} aria-hidden="true" />
                  </Button>
                </li>
              ))}
            </ul>
          )}

          <form noValidate onSubmit={addOrigin}>
            <Field id="new-origin" label="Add an origin" error={originError}>
              {field => (
                <div className="flex gap-2">
                  <Input
                    {...field}
                    value={newOrigin}
                    onChange={event => {
                      setNewOrigin(event.target.value)
                      setOriginError(null)
                    }}
                    placeholder="https://app.example.com"
                    className="font-mono"
                    autoComplete="off"
                    spellCheck={false}
                    disabled={saving}
                  />
                  <Button type="submit" variant="outline" size="sm" disabled={saving}>
                    <Plus size={14} strokeWidth={2} aria-hidden="true" />
                    Add
                  </Button>
                </div>
              )}
            </Field>
          </form>
        </FormSection>
      </Card>

      <Card className="space-y-3 border-(--status-danger-br) p-4">
        <div className="space-y-1">
          <h3 className="text-sm font-medium text-(--status-danger-1)">Danger zone</h3>
          {/* Unconditional: the hostname is reserved forever whether or not this
              environment has an apex to compose a base_url from. `hostname` here
              is only which form to DISPLAY, never whether the warning applies. */}
          <p className="text-xs text-(--text-secondary)">
            Deleting this project frees its slug for reuse, but its hostname{' '}
            <span className="font-mono">{hostname ?? project.subdomain_label}</span> is permanently
            reserved and can never be reused, by you or anyone else.
          </p>
        </div>
        <div className="space-y-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="border-(--status-danger-br) text-(--status-danger-1)"
            disabled={!canDelete}
            onClick={() => setDeleteOpen(true)}
          >
            Delete project
          </Button>
          {!canDelete && (
            <p className="text-xs text-(--text-tier-3)">
              This project is missing its subdomain label, so deletion cannot be confirmed. Contact
              support rather than retrying.
            </p>
          )}
        </div>
      </Card>

      <AlertDialog open={deleteOpen} onOpenChange={setDeleteOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete project?</AlertDialogTitle>
            <AlertDialogDescription>
              <span className="font-medium">{project.name}</span> and all of its endpoints stop
              answering immediately. This hostname is permanently reserved and can never be reused,
              by you or anyone else. The slug <span className="font-mono">{project.slug}</span> will
              be free to use again.
            </AlertDialogDescription>
          </AlertDialogHeader>

          <div className="space-y-1.5">
            <Label htmlFor="delete-confirmation">
              Type <span className="font-mono">{confirmToken}</span> to confirm
            </Label>
            <Input
              id="delete-confirmation"
              value={deleteConfirmation}
              onChange={event => setDeleteConfirmation(event.target.value)}
              className="font-mono"
              autoComplete="off"
              spellCheck={false}
            />
          </div>

          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-on-accent hover:bg-destructive/90"
              disabled={!canConfirmDelete() || deleteProject.isPending}
              onClick={event => {
                event.preventDefault()
                void confirmDelete()
              }}
            >
              {deleteProject.isPending && (
                <Loader2 size={14} className="animate-spin" aria-hidden="true" />
              )}
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
