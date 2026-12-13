// Modified for the self-hosted version of ModuleX.
'use client'

import * as React from 'react'
import { useRouter } from 'next/navigation'
import { Loader2 } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Separator } from '@/components/ui/separator'
import { Textarea } from '@/components/ui/textarea'
import { NodeFileSelector } from '@/components/workflow/node-file-selector'
import { Field, FormSection } from '@/components/projects/field'
import {
  hasVerifierErrors,
  initialVerifierState,
  validateVerifier,
  VerifierFields,
  type VerifierFieldErrors,
  type VerifierFormState,
} from '@/components/projects/verifier-fields'
import { useCreateProject } from '@/hooks/use-projects'
import { isWorkspaceLimitError } from '@/lib/api/limit-error'
import { isProjectApiError } from '@/lib/api/projects'
import { handleWorkspaceLimit } from '@/lib/limits/notice'
import { projectPath } from '@/lib/routes'
import { suggestSlug, validateSlug } from '@/lib/projects/slug'
import { hostingHints } from '@/lib/projects/status'
import type { CreateProjectInput, ProjectHosting } from '@/types/projects'

export function CreateProjectDialog({
  open,
  onOpenChange,
  hosting,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  hosting?: ProjectHosting
}) {
  const router = useRouter()
  const createProject = useCreateProject()

  const [name, setName] = React.useState('')
  const [slug, setSlug] = React.useState('')
  // Once the admin edits the slug themselves, the name stops driving it.
  const [slugTouched, setSlugTouched] = React.useState(false)
  const [description, setDescription] = React.useState('')
  const [logoFileId, setLogoFileId] = React.useState<string | null>(null)
  const [verifier, setVerifier] = React.useState<VerifierFormState>(() => initialVerifierState())

  const [nameError, setNameError] = React.useState<string | null>(null)
  const [slugError, setSlugError] = React.useState<string | null>(null)
  const [verifierErrors, setVerifierErrors] = React.useState<VerifierFieldErrors>({})

  const submitting = createProject.isPending

  React.useEffect(() => {
    if (!open) return
    setName('')
    setSlug('')
    setSlugTouched(false)
    setDescription('')
    setLogoFileId(null)
    setVerifier(initialVerifierState())
    setNameError(null)
    setSlugError(null)
    setVerifierErrors({})
  }, [open])

  const handleNameChange = (value: string) => {
    setName(value)
    if (nameError) setNameError(null)
    if (!slugTouched) {
      const suggestion = suggestSlug(value)
      setSlug(suggestion)
      if (slugError) setSlugError(null)
    }
  }

  const handleSlugChange = (value: string) => {
    setSlugTouched(true)
    setSlug(value)
    if (slugError) setSlugError(null)
  }

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()

    const nextNameError = name.trim() ? null : 'Name is required'
    const nextSlugError = validateSlug(slug)
    const nextVerifierErrors = validateVerifier(verifier)

    setNameError(nextNameError)
    setSlugError(nextSlugError)
    setVerifierErrors(nextVerifierErrors)

    if (nextNameError || nextSlugError || hasVerifierErrors(nextVerifierErrors)) return

    const input: CreateProjectInput = {
      slug: slug.trim(),
      name: name.trim(),
      description: description.trim() || undefined,
      logo_file_id: logoFileId || undefined,
      verifier: {
        provider: verifier.provider,
        issuer: verifier.issuer.trim(),
        jwks_uri: verifier.jwks_uri.trim(),
        audience: verifier.audience.trim() || undefined,
        aud_policy: verifier.aud_policy,
        algorithms: verifier.algorithms,
        leeway_seconds: Number(verifier.leeway_seconds),
      },
    }

    try {
      const project = await createProject.mutateAsync(input)
      toast.success('Project created')
      onOpenChange(false)
      router.push(projectPath(project.id))
    } catch (error) {
      if (isWorkspaceLimitError(error)) {
        handleWorkspaceLimit(error, {
          resourceLabel: 'project',
        })
        return
      }

      if (isProjectApiError(error)) {
        switch (error.code) {
          case 'slug_conflict':
            setSlugError('That slug is already used by another project in this organization')
            return
          case 'invalid_slug':
            setSlugError(error.message)
            return
          case 'invalid_issuer':
            setVerifierErrors(current => ({ ...current, issuer: error.message }))
            return
          case 'invalid_jwks_uri':
            setVerifierErrors(current => ({ ...current, jwks_uri: error.message }))
            return
        }
      }

      toast.error('Failed to create project', {
        description: error instanceof Error ? error.message : undefined,
      })
    }
  }

  return (
    <Dialog open={open} onOpenChange={next => !submitting && onOpenChange(next)}>
      <DialogContent className="flex max-h-[calc(100dvh-4rem)] w-[calc(100vw-2rem)] max-w-[560px] flex-col overflow-hidden p-0">
        <form noValidate onSubmit={handleSubmit} className="flex min-h-0 flex-1 flex-col">
          <DialogHeader className="shrink-0 space-y-1 p-5 pb-3">
            <DialogTitle className="text-base font-medium">New project</DialogTitle>
            <DialogDescription>
              Set up an API for your app. After creating the project, choose which workflows or
              assistants it can call.
            </DialogDescription>
          </DialogHeader>

          <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 pb-5">
            {hosting && (
              <p className="rounded-lg bg-fill-3 px-3 py-2 text-xs text-(--text-secondary)">
                {hostingHints[hosting]}
              </p>
            )}
            <div className="space-y-4">
              <Field id="project-name" label="Name" required error={nameError}>
                {field => (
                  <Input
                    {...field}
                    value={name}
                    onChange={event => handleNameChange(event.target.value)}
                    placeholder="Acme API"
                    autoComplete="off"
                    autoFocus
                    disabled={submitting}
                  />
                )}
              </Field>

              <Field
                id="project-slug"
                label="Slug"
                required
                error={slugError}
                hint="Lowercase letters, digits and single hyphens. Unique within this organization."
              >
                {field => (
                  <Input
                    {...field}
                    value={slug}
                    onChange={event => handleSlugChange(event.target.value)}
                    onBlur={() => slug && setSlugError(validateSlug(slug))}
                    placeholder="acme-api"
                    className="font-mono"
                    autoComplete="off"
                    spellCheck={false}
                    disabled={submitting}
                  />
                )}
              </Field>

              <Field id="project-description" label="Description" optional>
                {field => (
                  <Textarea
                    {...field}
                    value={description}
                    onChange={event => setDescription(event.target.value)}
                    placeholder="What this project serves"
                    rows={2}
                    className="resize-none"
                    disabled={submitting}
                  />
                )}
              </Field>

              <Field
                id="project-logo"
                label="Logo"
                optional
                hint="Picked from this organization's files."
              >
                {field => (
                  <NodeFileSelector
                    id={field.id}
                    value={logoFileId}
                    onChange={setLogoFileId}
                    disabled={submitting}
                    aria-describedby={field['aria-describedby']}
                  />
                )}
              </Field>
            </div>

            <Separator />

            <FormSection
              title="Authentication"
              description="Your app or identity provider signs a token for each user. This installation checks that token on every request. Choose the provider now. You can update its settings later."
            >
              <VerifierFields
                state={verifier}
                onChange={setVerifier}
                errors={verifierErrors}
                disabled={submitting}
              />
            </FormSection>
          </div>

          <DialogFooter className="shrink-0 border-t border-fill-2 p-4">
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
              disabled={submitting}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={submitting}>
              {submitting && <Loader2 size={14} className="animate-spin" aria-hidden="true" />}
              Create project
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
