// Modified for the self-hosted version of ModuleX.
'use client'

import * as React from 'react'
import { Info, Loader2 } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Separator } from '@/components/ui/separator'
import { Textarea } from '@/components/ui/textarea'
import {
  CredentialAllowlist,
  useOrgCredentialOptions,
} from '@/components/projects/credential-allowlist'
import { Field, FormSection } from '@/components/projects/field'
import {
  PinnedArgumentsEditor,
  type PlaceholderStatus,
} from '@/components/projects/pinned-arguments-editor'
import { RequestSchemaPreview } from '@/components/projects/request-schema-preview'
import { useKnowledgeBases } from '@/hooks/use-knowledge-bases'
import { useOrgWorkflows, useWorkflowDeployments } from '@/hooks/use-project-bindings'
import {
  useCreateEndpoint,
  useEndpointCredentials,
  usePinnedArgumentPlaceholders,
  useUpdateEndpoint,
} from '@/hooks/use-projects'
import { projectsAPI, isProjectApiError } from '@/lib/api/projects'
import {
  buildPinnedArgumentsPayload,
  readPinnedArguments,
  resolveGrantedIntegrations,
  validatePinnedArguments,
  type PinnedArgumentDraft,
  type PinnedArgumentRowError,
} from '@/lib/projects/pinned-arguments'
import { validateSlug } from '@/lib/projects/slug'
import type {
  AssistantConfig,
  BindingMode,
  CreateEndpointInput,
  EndpointKind,
  ProjectEndpoint,
} from '@/types/projects'

const TIMEOUT_MIN = 1
const TIMEOUT_MAX = 180
const TIMEOUT_DEFAULT = 120

/**
 * Create/edit an endpoint. Two shapes behind one dialog because they share the
 * name/kind/timeout spine; what differs is the binding (a workflow deployment)
 * versus the capability envelope (an assistant's prompt, credentials and KBs).
 *
 * `kind` and the bound workflow are set once at creation — the PATCH contract
 * accepts neither — so both render locked in edit mode.
 */
export function EndpointDialog({
  projectId,
  endpoint,
  open,
  onOpenChange,
}: {
  projectId: string
  /** Absent = create. */
  endpoint?: ProjectEndpoint | null
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const isEdit = !!endpoint
  const createEndpoint = useCreateEndpoint(projectId)
  const updateEndpoint = useUpdateEndpoint(projectId)

  const [name, setName] = React.useState('')
  const [kind, setKind] = React.useState<EndpointKind>('workflow')
  const [workflowId, setWorkflowId] = React.useState<string | null>(null)
  const [bindingMode, setBindingMode] = React.useState<BindingMode>('live')
  const [pinnedDeploymentId, setPinnedDeploymentId] = React.useState<string | null>(null)
  const [systemPrompt, setSystemPrompt] = React.useState('')
  const [knowledgeBaseIds, setKnowledgeBaseIds] = React.useState<string[]>([])
  const [credentialIds, setCredentialIds] = React.useState<string[]>([])
  const [pinnedArguments, setPinnedArguments] = React.useState<PinnedArgumentDraft>({})
  const [timeout, setTimeoutSeconds] = React.useState(String(TIMEOUT_DEFAULT))

  const [nameError, setNameError] = React.useState<string | null>(null)
  const [workflowError, setWorkflowError] = React.useState<string | null>(null)
  const [timeoutError, setTimeoutError] = React.useState<string | null>(null)
  const [pinErrors, setPinErrors] = React.useState<Record<string, PinnedArgumentRowError>>({})
  const [saving, setSaving] = React.useState(false)

  const workflowsQuery = useOrgWorkflows(open)
  const workflows = workflowsQuery.data?.workflows ?? []
  const deploymentsQuery = useWorkflowDeployments(
    workflowId,
    open && kind === 'workflow' && bindingMode === 'pinned'
  )
  const deployments = deploymentsQuery.data?.deployments ?? []

  const { knowledgeBases } = useKnowledgeBases()

  const grantedQuery = useEndpointCredentials(
    projectId,
    endpoint?.id ?? null,
    open && isEdit && endpoint?.kind === 'assistant'
  )
  const grantedIds = React.useMemo(
    () => (grantedQuery.data ?? []).map(item => item.credential_id),
    [grantedQuery.data]
  )

  /**
   * Derived from `credentialIds` — the CHECKBOX state — not from `grantedIds`,
   * the persisted grants. On create the endpoint is POSTed before any grant call
   * lands, so persisted grants would still be empty here and every pin the admin
   * just typed would be serialized away.
   */
  const { options: credentialOptions } = useOrgCredentialOptions()
  const grantedIntegrations = React.useMemo(
    () => resolveGrantedIntegrations(credentialIds, credentialOptions),
    [credentialIds, credentialOptions]
  )

  const grantedIntegrationNames = React.useMemo(
    () => grantedIntegrations.map(integration => integration.name),
    [grantedIntegrations]
  )

  const placeholdersQuery = usePinnedArgumentPlaceholders(open && kind === 'assistant')
  const placeholders = React.useMemo(() => placeholdersQuery.data ?? [], [placeholdersQuery.data])
  const placeholderTokens = React.useMemo(
    () => placeholders.map(placeholder => placeholder.token),
    [placeholders]
  )
  const placeholderStatus: PlaceholderStatus = placeholdersQuery.isError
    ? 'error'
    : placeholdersQuery.isSuccess
      ? 'ready'
      : 'loading'

  React.useEffect(() => {
    if (!open) return
    setNameError(null)
    setWorkflowError(null)
    setTimeoutError(null)
    setPinErrors({})

    if (endpoint) {
      setName(endpoint.name)
      setKind(endpoint.kind)
      setWorkflowId(endpoint.workflow_id)
      setBindingMode(endpoint.binding_mode)
      setPinnedDeploymentId(endpoint.pinned_deployment_id)
      setSystemPrompt(endpoint.assistant_config?.system_prompt ?? '')
      setKnowledgeBaseIds(endpoint.assistant_config?.knowledge_base_ids ?? [])
      setPinnedArguments(readPinnedArguments(endpoint.assistant_config))
      setTimeoutSeconds(String(endpoint.timeout_seconds ?? TIMEOUT_DEFAULT))
      return
    }

    setName('')
    setKind('workflow')
    setWorkflowId(null)
    setBindingMode('live')
    setPinnedDeploymentId(null)
    setSystemPrompt('')
    setKnowledgeBaseIds([])
    setCredentialIds([])
    setPinnedArguments({})
    setTimeoutSeconds(String(TIMEOUT_DEFAULT))
  }, [open, endpoint])

  // In edit mode the granted set is server state; seed the checkboxes from it
  // once it arrives so the diff on save is against what is actually granted.
  React.useEffect(() => {
    if (open && isEdit) setCredentialIds(grantedIds)
  }, [open, isEdit, grantedIds])

  /**
   * Switching to `live` clears any pin the admin had selected. Keeping it in
   * state would leave the form describing a binding it isn't going to create,
   * and the schema route rejects live+pin outright — deliberately, because the
   * old silent behaviour served the LIVE contract while the admin believed they
   * were looking at the pinned one.
   */
  const selectBindingMode = (mode: BindingMode) => {
    setBindingMode(mode)
    if (mode === 'live') setPinnedDeploymentId(null)
  }

  const validate = (): boolean => {
    const nextNameError = isEdit ? null : validateSlug(name, 'Endpoint name')
    const nextWorkflowError =
      kind === 'workflow' && !workflowId ? 'Select the workflow this endpoint runs' : null
    const timeoutValue = Number(timeout)
    const nextTimeoutError =
      timeout.trim() === '' ||
      Number.isNaN(timeoutValue) ||
      timeoutValue < TIMEOUT_MIN ||
      timeoutValue > TIMEOUT_MAX
        ? `Enter a timeout between ${TIMEOUT_MIN} and ${TIMEOUT_MAX} seconds`
        : null

    const nextPinErrors =
      kind === 'assistant'
        ? validatePinnedArguments(pinnedArguments, grantedIntegrationNames, placeholderTokens)
        : {}

    setNameError(nextNameError)
    setWorkflowError(nextWorkflowError)
    setTimeoutError(nextTimeoutError)
    setPinErrors(nextPinErrors)

    return (
      !nextNameError &&
      !nextWorkflowError &&
      !nextTimeoutError &&
      Object.keys(nextPinErrors).length === 0
    )
  }

  /**
   * PATCH now merges `assistant_config` key by key, so echoing the stored keys
   * back is no longer required. The spread stays anyway: it is correct under
   * both semantics, and the dialog is the only writer of this object, so the
   * lost-update it could theoretically cause has no second writer to race.
   *
   * `pinned_arguments` is sent complete every time. The merge is top-level only,
   * so the whole map is replaced — which is what makes un-ticking a credential
   * actually drop its pins rather than leave them behind.
   */
  const assistantConfig = (): AssistantConfig => ({
    ...(endpoint?.assistant_config ?? {}),
    system_prompt: systemPrompt.trim(),
    knowledge_base_ids: knowledgeBaseIds,
    pinned_arguments: buildPinnedArgumentsPayload({
      draft: pinnedArguments,
      // The CHECKBOX state, never `grantedIds` — on create the endpoint is
      // POSTed before any grant lands, so the persisted list is empty here.
      // Watched by endpoint-dialog.test.tsx, which fails on that exact swap.
      tickedCredentialIds: credentialIds,
      credentials: credentialOptions,
    }),
  })

  /**
   * Credential grants are their own endpoints, not part of assistant_config, so
   * they are applied as a diff after the endpoint itself is saved. A grant that
   * fails is reported without discarding the endpoint write that succeeded.
   */
  const syncCredentials = async (endpointId: string, previous: string[]) => {
    const next = new Set(credentialIds)
    const before = new Set(previous)
    const toGrant = credentialIds.filter(id => !before.has(id))
    const toRevoke = previous.filter(id => !next.has(id))

    const results = await Promise.allSettled([
      ...toGrant.map(id => projectsAPI.grantCredential(projectId, endpointId, id)),
      ...toRevoke.map(id => projectsAPI.revokeCredential(projectId, endpointId, id)),
    ])

    const failed = results.filter(result => result.status === 'rejected').length
    if (failed > 0) {
      toast.error('Some credential grants did not apply', {
        description: `${failed} of ${results.length} changes failed. Reopen the endpoint to retry.`,
      })
    }
  }

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!validate()) return

    setSaving(true)
    try {
      if (endpoint) {
        await updateEndpoint.mutateAsync({
          endpointId: endpoint.id,
          input: {
            ...(endpoint.kind === 'workflow'
              ? {
                  binding_mode: bindingMode,
                  pinned_deployment_id: bindingMode === 'pinned' ? pinnedDeploymentId : null,
                }
              : { assistant_config: assistantConfig() }),
            timeout_seconds: Number(timeout),
          },
        })
        if (endpoint.kind === 'assistant') await syncCredentials(endpoint.id, grantedIds)
        toast.success('Endpoint updated')
      } else {
        const input: CreateEndpointInput = {
          name: name.trim(),
          kind,
          timeout_seconds: Number(timeout),
          ...(kind === 'workflow'
            ? {
                workflow_id: workflowId as string,
                binding_mode: bindingMode,
                ...(bindingMode === 'pinned' && pinnedDeploymentId
                  ? { pinned_deployment_id: pinnedDeploymentId }
                  : {}),
              }
            : { assistant_config: assistantConfig() }),
        }
        const created = await createEndpoint.mutateAsync(input)
        if (kind === 'assistant' && credentialIds.length > 0) {
          await syncCredentials(created.id, [])
        }
        toast.success('Endpoint created')
      }

      onOpenChange(false)
    } catch (error) {
      if (isProjectApiError(error)) {
        switch (error.code) {
          case 'endpoint_name_conflict':
            setNameError('An endpoint with this name already exists in this project')
            return
          case 'invalid_slug':
            setNameError(error.message)
            return
          case 'workflow_not_found':
            setWorkflowError('That workflow no longer exists in this organization')
            return
          case 'deployment_required':
            setWorkflowError('Choose the deployment to pin, or switch to live')
            return
          // Both mean the payload we built was wrong, not the admin's input —
          // the create path only sends a pin when the mode is `pinned`.
          case 'pinned_deployment_not_allowed':
          case 'invalid_binding_mode':
            setWorkflowError('Could not save this binding. Re-pick the workflow and try again')
            return
          case 'deployment_not_found':
            setWorkflowError('That deployment no longer exists — pick another or use live')
            return
          // The backend runs the real resolver with stand-in identities, so its
          // message names the exact integration and argument. Repeating it beats
          // anything this form could infer — and it is the only report for a
          // structured pin, which is not editable here.
          case 'invalid_pinned_arguments':
            toast.error('A pinned argument was refused', { description: error.message })
            return
        }
      }
      toast.error(isEdit ? 'Failed to update endpoint' : 'Failed to create endpoint', {
        description: error instanceof Error ? error.message : undefined,
      })
    } finally {
      setSaving(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={next => !saving && onOpenChange(next)}>
      <DialogContent className="flex max-h-[calc(100dvh-4rem)] w-[calc(100vw-2rem)] max-w-[560px] flex-col overflow-hidden p-0">
        <form noValidate onSubmit={handleSubmit} className="flex min-h-0 flex-1 flex-col">
          <DialogHeader className="shrink-0 space-y-1 p-5 pb-3">
            <DialogTitle className="text-base font-medium">
              {isEdit ? 'Edit endpoint' : 'New endpoint'}
            </DialogTitle>
            <DialogDescription>
              {isEdit
                ? 'The endpoint kind and its bound workflow are fixed after creation.'
                : 'Your app calls /api/v1/{name} at the project address using a signed user token.'}
            </DialogDescription>
          </DialogHeader>

          <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 pb-5">
            <Field
              id="endpoint-name"
              label="Name"
              required={!isEdit}
              error={nameError}
              hint={
                isEdit
                  ? undefined
                  : 'Lowercase letters, digits and single hyphens. Unique within this project.'
              }
            >
              {field => (
                <Input
                  {...field}
                  value={name}
                  onChange={event => setName(event.target.value)}
                  onBlur={() => !isEdit && name && setNameError(validateSlug(name, 'Endpoint name'))}
                  placeholder="hello-world"
                  className="font-mono"
                  autoComplete="off"
                  spellCheck={false}
                  disabled={saving || isEdit}
                  readOnly={isEdit}
                />
              )}
            </Field>

            <Field id="endpoint-kind" label="Kind" required>
              {field => (
                <Select
                  value={kind}
                  onValueChange={value => setKind(value as EndpointKind)}
                  disabled={saving || isEdit}
                >
                  <SelectTrigger id={field.id}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="workflow">Workflow</SelectItem>
                    <SelectItem value="assistant">Assistant</SelectItem>
                  </SelectContent>
                </Select>
              )}
            </Field>

            <Separator />

            {kind === 'workflow' ? (
              <FormSection
                title="Workflow binding"
                description="Which deployment this endpoint runs when an external caller hits it."
              >
                <Field id="endpoint-workflow" label="Workflow" required error={workflowError}>
                  {field => (
                    <Select
                      value={workflowId ?? ''}
                      onValueChange={value => {
                        setWorkflowId(value)
                        setPinnedDeploymentId(null)
                        setWorkflowError(null)
                      }}
                      disabled={saving || isEdit}
                    >
                      <SelectTrigger id={field.id} aria-invalid={field['aria-invalid']}>
                        <SelectValue placeholder="Select workflow" />
                      </SelectTrigger>
                      <SelectContent>
                        {workflows.map(workflow => (
                          <SelectItem key={workflow.id} value={workflow.id}>
                            {workflow.name}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  )}
                </Field>

                <fieldset className="space-y-1.5" disabled={saving}>
                  <legend className="px-1 text-xs font-medium text-foreground">Binding mode</legend>
                  <RadioGroup
                    value={bindingMode}
                    onValueChange={value => selectBindingMode(value as BindingMode)}
                    className="pt-1"
                  >
                    <div className="flex items-start gap-2 px-1">
                      <RadioGroupItem value="live" id="binding-live" className="mt-0.5" />
                      <div className="space-y-0.5">
                        <Label htmlFor="binding-live" className="px-0">
                          Live
                        </Label>
                        <p className="text-xs text-(--text-tier-3)">
                          Follows whatever deployment is active. Redeploying the workflow updates
                          this endpoint automatically.
                        </p>
                      </div>
                    </div>
                    <div className="flex items-start gap-2 px-1">
                      <RadioGroupItem value="pinned" id="binding-pinned" className="mt-0.5" />
                      <div className="space-y-0.5">
                        <Label htmlFor="binding-pinned" className="px-0">
                          Pinned
                        </Label>
                        <p className="text-xs text-(--text-tier-3)">
                          Locks the endpoint to one deployment until you change it.
                        </p>
                      </div>
                    </div>
                  </RadioGroup>
                </fieldset>

                {bindingMode === 'pinned' && (
                  <Field
                    id="endpoint-deployment"
                    label="Deployment"
                    hint={
                      deploymentsQuery.isLoading
                        ? 'Loading deployments…'
                        : deployments.length === 0
                          ? 'This workflow has no deployments yet.'
                          : undefined
                    }
                  >
                    {field => (
                      <Select
                        value={pinnedDeploymentId ?? ''}
                        onValueChange={setPinnedDeploymentId}
                        disabled={saving || deployments.length === 0}
                      >
                        <SelectTrigger id={field.id}>
                          <SelectValue placeholder="Select deployment" />
                        </SelectTrigger>
                        <SelectContent>
                          {deployments.map(deployment => (
                            <SelectItem key={deployment.id} value={deployment.id}>
                              {deployment.version}
                              {deployment.is_live ? ' · live' : ''}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    )}
                  </Field>
                )}

                <div className="space-y-1.5">
                  <Label className="px-1">Request body</Label>
                  <RequestSchemaPreview
                    projectId={projectId}
                    source={
                      endpoint
                        ? { kind: 'saved', endpointId: endpoint.id }
                        : {
                            kind: 'draft',
                            workflowId,
                            bindingMode,
                            pinnedDeploymentId,
                          }
                    }
                  />
                  <p className="px-1 text-xs text-(--text-tier-3)">
                    The contract external callers must satisfy. Resolved from the bound deployment
                    — change it in the workflow builder.
                  </p>
                </div>
              </FormSection>
            ) : (
              <FormSection
                title="Assistant"
                description="What this endpoint can do on behalf of an external caller."
              >
                <Field id="endpoint-prompt" label="System prompt" optional>
                  {field => (
                    <Textarea
                      {...field}
                      value={systemPrompt}
                      onChange={event => setSystemPrompt(event.target.value)}
                      placeholder="You are a support assistant for…"
                      rows={4}
                      className="resize-none"
                      disabled={saving}
                    />
                  )}
                </Field>

                <div className="space-y-1.5">
                  <Label className="px-1">Credentials</Label>
                  <CredentialAllowlist
                    selectedIds={credentialIds}
                    onChange={setCredentialIds}
                    disabled={saving}
                  />
                </div>

                <div className="space-y-1.5">
                  <Label className="px-1">
                    Scope to the caller <span className="text-(--text-tier-3)">(optional)</span>
                  </Label>
                  <p className="px-1 text-xs text-(--text-secondary)">
                    Without a scope, the assistant reaches everything a granted credential can
                    reach. Pin an argument to the identity on the caller&apos;s verified token and
                    the assistant can only reach that person&apos;s own data through it.
                  </p>
                  <PinnedArgumentsEditor
                    integrations={grantedIntegrations}
                    placeholders={placeholders}
                    placeholderStatus={placeholderStatus}
                    draft={pinnedArguments}
                    onChange={setPinnedArguments}
                    errors={pinErrors}
                    onErrorsChange={setPinErrors}
                    disabled={saving}
                  />
                  <p className="px-1 text-xs text-(--text-tier-3)">
                    Pinning constrains arguments, not queries. An action that takes a free-form
                    filter can still reach past a pin.
                  </p>
                </div>

                <div className="space-y-1.5">
                  <Label className="px-1">
                    Knowledge bases <span className="text-(--text-tier-3)">(optional)</span>
                  </Label>
                  {knowledgeBases.length === 0 ? (
                    <p className="px-1 text-xs text-(--text-tier-3)">
                      This organization has no knowledge bases yet.
                    </p>
                  ) : (
                    <div className="max-h-40 divide-y divide-fill-2 overflow-y-auto rounded-lg bg-fill-3">
                      {knowledgeBases.map(kb => {
                        const checkboxId = `kb-${kb.id}`
                        return (
                          <div key={kb.id} className="flex items-center gap-2 px-3 py-2">
                            <Checkbox
                              id={checkboxId}
                              checked={knowledgeBaseIds.includes(kb.id)}
                              disabled={saving}
                              onCheckedChange={checked =>
                                setKnowledgeBaseIds(current =>
                                  checked === true
                                    ? [...current, kb.id]
                                    : current.filter(id => id !== kb.id)
                                )
                              }
                            />
                            <Label htmlFor={checkboxId} className="min-w-0 flex-1 truncate px-0">
                              {kb.name}
                            </Label>
                          </div>
                        )
                      })}
                    </div>
                  )}
                </div>

                <div className="flex items-start gap-2 rounded-lg bg-fill-3 p-3">
                  <Info
                    size={14}
                    strokeWidth={1.5}
                    aria-hidden="true"
                    className="mt-0.5 shrink-0 text-(--text-secondary)"
                  />
                  <p className="text-xs text-(--text-secondary)">
                    Actions that would need human approval (deleting data, raw SQL) are refused, not
                    queued — there is no one to approve them.
                  </p>
                </div>
              </FormSection>
            )}

            <Separator />

            <Field
              id="endpoint-timeout"
              label="Timeout"
              error={timeoutError}
              hint={`Seconds before the call is abandoned (${TIMEOUT_MIN}–${TIMEOUT_MAX}).`}
            >
              {field => (
                <Input
                  {...field}
                  type="number"
                  inputMode="numeric"
                  min={TIMEOUT_MIN}
                  max={TIMEOUT_MAX}
                  value={timeout}
                  onChange={event => setTimeoutSeconds(event.target.value)}
                  className="w-32 font-mono"
                  disabled={saving}
                />
              )}
            </Field>
          </div>

          <DialogFooter className="shrink-0 border-t border-fill-2 p-4">
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
              disabled={saving}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={saving}>
              {saving && <Loader2 size={14} className="animate-spin" aria-hidden="true" />}
              {isEdit ? 'Save changes' : 'Create endpoint'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
