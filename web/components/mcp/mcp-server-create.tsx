// Modified for the self-hosted version of ModuleX.
'use client'

import { McpBuiltinSelector } from '@/components/mcp/mcp-builtin-selector'
import { McpWorkflowSelector } from '@/components/mcp/mcp-workflow-selector'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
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
import { Textarea } from '@/components/ui/textarea'
import { mcpPublishingAPI } from '@/lib/api/mcp-publishing'
import {
  buildCreateMcpServerRequest,
  createInitialMcpServerDraft,
  recoverAmbiguousMcpServerCreation,
  validateMcpCreateScope,
} from '@/lib/mcp/create-server'
import { mcpPublishingErrorMessage } from '@/lib/mcp/error-messages'
import {
  toOptionalExpiryIso,
  validateKeyName,
  validateRateLimit,
  validateServerBasics,
} from '@/lib/mcp/validation'
import { cn } from '@/lib/utils'
import { useSettingsDialogStore } from '@/stores/settings-dialog-store'
import type {
  CreateMcpServerDraft,
  McpServer,
  OneTimeMcpKey,
} from '@/types/mcp-publishing'
import {
  MCP_MAX_TOOLS_PER_SERVER,
  McpApiError,
} from '@/types/mcp-publishing'
import {
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  Check,
  ChevronDown,
  KeyRound,
  Loader2,
  ServerCog,
  SlidersHorizontal,
  Workflow,
  Wrench,
} from 'lucide-react'
import { useState, type ReactNode } from 'react'

const STEPS = ['Basics', 'Setup'] as const
type AdvancedSection = 'workflow' | 'builtins' | 'key'

function maximumExpiryDate(): string {
  const date = new Date()
  date.setUTCDate(date.getUTCDate() + 364)
  return date.toISOString().slice(0, 10)
}

function SummaryRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between gap-4 px-3 py-2">
      <dt className="shrink-0 text-xs text-(--text-secondary)">{label}</dt>
      <dd className="min-w-0 text-right text-xs text-(--text-primary)">{value}</dd>
    </div>
  )
}

function DisclosureRow({
  title,
  summary,
  icon,
  open,
  onOpen,
  disabled = false,
  children,
}: {
  title: string
  summary: string
  icon: ReactNode
  open: boolean
  onOpen: () => void
  disabled?: boolean
  children: ReactNode
}) {
  return (
    <section className="border-b border-fill-2 last:border-b-0">
      <button
        type="button"
        className="flex h-9 w-full items-center gap-2.5 px-3 text-left text-xs focus:outline-none focus-visible:shadow-focus disabled:pointer-events-none disabled:text-(--text-tier-3)"
        aria-expanded={open}
        disabled={disabled}
        onClick={onOpen}
      >
        <span className="text-(--text-secondary)">{icon}</span>
        <span className="font-medium text-(--text-primary)">{title}</span>
        <span className="ml-auto min-w-0 truncate text-(--text-secondary)">{summary}</span>
        <ChevronDown
          size={14}
          strokeWidth={1.5}
          className={cn(
            'shrink-0 text-(--text-tier-3) transition-transform duration-fast',
            open && 'rotate-180'
          )}
          aria-hidden
        />
      </button>
      {open ? <div className="border-t border-fill-2 bg-fill-3 px-3 py-2">{children}</div> : null}
    </section>
  )
}

interface McpServerCreateProps {
  organizationId: string
  step: 1 | 2
  onStepChange: (step: 1 | 2) => void
  onCancel: () => void
  onCreated: (server: McpServer, key: OneTimeMcpKey) => void
  onOpenServer: (serverId: string) => void
  onSecretOperationStart: (organizationId: string) => string
  onSecretOperationEnd: (operationId: string) => void
}

export function McpServerCreate({
  organizationId,
  step,
  onStepChange,
  onCancel,
  onCreated,
  onOpenServer,
  onSecretOperationStart,
  onSecretOperationEnd,
}: McpServerCreateProps) {
  const [draft, setDraft] = useState<CreateMcpServerDraft>(createInitialMcpServerDraft)
  const [advancedSection, setAdvancedSection] = useState<AdvancedSection | null>('workflow')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [submitError, setSubmitError] = useState<McpApiError | null>(null)
  const [recoveredServer, setRecoveredServer] = useState<McpServer | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const openSettings = useSettingsDialogStore(state => state.openSettings)
  const maxExpiry = maximumExpiryDate()

  const updateAdvanced = (next: Partial<CreateMcpServerDraft['advanced']>) => {
    setDraft(current => ({
      ...current,
      advanced: { ...current.advanced, ...next },
    }))
  }

  const openAdvancedSection = (section: AdvancedSection) => {
    if (recoveredServer) return
    setSubmitError(null)
    setAdvancedSection(section)
  }

  const showSubmitError = (error: McpApiError) => {
    if (draft.mode === 'advanced') setAdvancedSection(null)
    setSubmitError(error)
  }

  const validateBasics = () => {
    const result = validateServerBasics(draft.name, draft.description)
    setErrors(result.errors)
    if (Object.keys(result.errors).length > 0) return false
    setDraft(current => ({
      ...current,
      name: result.name,
      description: result.description,
    }))
    return true
  }

  const validateSetup = () => {
    const scopeError = validateMcpCreateScope(draft)
    if (draft.mode === 'general') {
      setErrors(scopeError ? { workflowTools: scopeError } : {})
      return !scopeError
    }

    const keyName = validateKeyName(draft.advanced.initialKeyName)
    const rateError = validateRateLimit(draft.advanced.rateLimitPerMinute)
    const expiry = draft.advanced.keyExpiryMode === 'default'
      ? { value: undefined }
      : draft.advanced.keyExpiresOn
        ? toOptionalExpiryIso(draft.advanced.keyExpiresOn)
        : { error: 'Choose an expiration date.' }
    const nextErrors: Record<string, string> = {}

    if (keyName.error) nextErrors.initialKeyName = keyName.error
    if (rateError) nextErrors.rateLimitPerMinute = rateError
    if (expiry.error) nextErrors.keyExpiresOn = expiry.error
    if (scopeError) nextErrors.workflowTools = scopeError
    setErrors(nextErrors)
    if (Object.keys(nextErrors).length > 0) {
      setAdvancedSection(nextErrors.workflowTools ? 'workflow' : 'key')
      return false
    }
    updateAdvanced({ initialKeyName: keyName.value ?? draft.advanced.initialKeyName })
    return true
  }

  const createServer = async () => {
    if (recoveredServer || !validateSetup()) return
    const basics = validateServerBasics(draft.name, draft.description)
    if (Object.keys(basics.errors).length > 0) {
      setErrors(basics.errors)
      onStepChange(1)
      return
    }

    setSubmitError(null)
    setRecoveredServer(null)
    setIsSubmitting(true)
    const operationId = onSecretOperationStart(organizationId)
    const requestDraft = {
      ...draft,
      name: basics.name,
      description: basics.description,
      advanced: draft.mode === 'advanced'
        ? {
            ...draft.advanced,
            initialKeyName:
              validateKeyName(draft.advanced.initialKeyName).value ??
              draft.advanced.initialKeyName,
          }
        : draft.advanced,
    }
    const initialKeyName = requestDraft.mode === 'general'
      ? 'Primary client'
      : requestDraft.advanced.initialKeyName

    try {
      const response = await mcpPublishingAPI.createServer(
        organizationId,
        buildCreateMcpServerRequest(requestDraft)
      )
      onCreated(response.server, response.initial_key)
    } catch (error) {
      const apiError = error instanceof McpApiError
        ? error
        : new McpApiError(0, 'NETWORK_ERROR', 'The server could not be created.')
      if (apiError.status === 0) {
        try {
          const recovery = await recoverAmbiguousMcpServerCreation({
            organizationId,
            serverName: basics.name,
            initialKeyName,
            api: mcpPublishingAPI,
          })
          if (recovery.status === 'recovered') {
            setRecoveredServer(recovery.server)
            showSubmitError(
              new McpApiError(
                0,
                'CREATION_RECOVERED_WITHOUT_SECRET',
                'The server was created, but the initial key can no longer be displayed. Open the server and create a new key.'
              )
            )
            return
          }
        } catch {
          showSubmitError(apiError)
          return
        }
      }
      showSubmitError(apiError)
    } finally {
      onSecretOperationEnd(operationId)
      setIsSubmitting(false)
    }
  }

  const submitMessage = submitError ? mcpPublishingErrorMessage(submitError) : undefined
  const keyErrorMessage = [
    errors.initialKeyName,
    errors.rateLimitPerMinute,
    errors.keyExpiresOn,
  ].filter(Boolean).join(' ')

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
      <div className="shrink-0 border-b border-fill-2 pb-2.5">
        <button
          type="button"
          onClick={onCancel}
          className="mb-2 flex min-h-8 items-center gap-1.5 text-xs text-(--text-secondary) hover:text-(--text-primary) focus:outline-none focus-visible:shadow-focus"
        >
          <ArrowLeft size={14} strokeWidth={1.5} aria-hidden />
          MCP servers
        </button>
        <div className="grid grid-cols-2 gap-1" aria-label="Create server progress">
          {STEPS.map((label, index) => {
            const number = index + 1
            const complete = number < step
            const current = number === step
            return (
              <div key={label} className="min-w-0">
                <div
                  className={cn(
                    'h-0.5 rounded-full bg-fill-2',
                    number <= step && 'bg-(--border-strong)'
                  )}
                />
                <span className={cn(
                  'mt-1 flex items-center gap-1 text-2xs text-(--text-tier-3)',
                  current && 'font-medium text-(--text-primary)'
                )}>
                  {complete ? <Check size={12} strokeWidth={1.5} aria-hidden /> : null}
                  {label}
                </span>
              </div>
            )
          })}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-auto overscroll-contain py-3 md:overflow-hidden">
        {step === 1 ? (
          <div className="mx-auto w-full max-w-md">
            <div className="mb-4">
              <h3
                data-mcp-focus-heading
                tabIndex={-1}
                className="text-sm font-medium text-(--text-primary) focus:outline-none"
              >
                Server details
              </h3>
              <p className="mt-1 text-xs text-(--text-secondary)">
                Create a private MCP endpoint for this organization.
              </p>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="mcp-server-name">
                Server name <span className="text-destructive" aria-hidden>*</span>
              </Label>
              <Input
                id="mcp-server-name"
                name="mcp-server-name"
                autoComplete="off"
                required
                value={draft.name}
                onChange={event => setDraft(current => ({ ...current, name: event.target.value }))}
                aria-invalid={Boolean(errors.name)}
                aria-describedby={errors.name ? 'mcp-server-name-error' : undefined}
              />
              {errors.name ? <p id="mcp-server-name-error" role="alert" className="text-xs text-destructive">{errors.name}</p> : null}
            </div>
            <div className="mt-4 space-y-1.5">
              <Label htmlFor="mcp-server-description">
                Description <span className="text-(--text-tier-3)">(optional)</span>
              </Label>
              <Textarea
                id="mcp-server-description"
                name="mcp-server-description"
                autoComplete="off"
                rows={3}
                value={draft.description}
                onChange={event => setDraft(current => ({ ...current, description: event.target.value }))}
                aria-invalid={Boolean(errors.description)}
                aria-describedby={errors.description ? 'mcp-server-description-error' : undefined}
              />
              {errors.description ? <p id="mcp-server-description-error" role="alert" className="text-xs text-destructive">{errors.description}</p> : null}
            </div>
          </div>
        ) : (
          <div className="mx-auto flex h-full w-full max-w-xl flex-col">
            <div className="mb-2 flex shrink-0 items-start justify-between gap-4">
              <div>
                <h3
                  data-mcp-focus-heading
                  tabIndex={-1}
                  className="text-sm font-medium text-(--text-primary) focus:outline-none"
                >
                  Server setup
                </h3>
                <p className="text-2xs text-(--text-secondary)">
                  Start ready to use, or customize access and credentials.
                </p>
              </div>
              <span className="rounded-md bg-fill-2 px-2 py-1 text-2xs text-(--text-secondary)">
                Private
              </span>
            </div>

            <RadioGroup
              value={draft.mode}
              disabled={Boolean(recoveredServer)}
              onValueChange={mode => {
                if (recoveredServer) return
                setSubmitError(null)
                setErrors(current => ({
                  ...current,
                  workflowTools: '',
                }))
                setDraft(current => ({
                  ...current,
                  mode: mode as CreateMcpServerDraft['mode'],
                }))
              }}
              className="grid shrink-0 grid-cols-2 gap-0 overflow-hidden rounded-lg border border-fill-2 bg-card"
              aria-label="MCP server setup mode"
            >
              {([
                ['general', 'General', 'Recommended defaults'],
                ['advanced', 'Advanced', 'Customize access'],
              ] as const).map(([mode, label, description], index) => {
                const selected = draft.mode === mode
                return (
                  <label
                    key={mode}
                    className={cn(
                      'flex h-10 cursor-pointer items-center gap-2.5 px-3 text-left',
                      index > 0 && 'border-l border-fill-2',
                      selected ? 'bg-fill-1' : 'hover:bg-fill-3'
                    )}
                  >
                    <RadioGroupItem
                      value={mode}
                      aria-label={label}
                      className="hover:before:border-(--text-tier-2) data-[state=checked]:bg-(--text-tier-1) [&_svg]:fill-(--dialog-surface) [&_svg]:text-(--dialog-surface)"
                    />
                    <span className="min-w-0">
                      <span className="block text-xs font-medium text-(--text-primary)">{label}</span>
                      <span className="block truncate text-2xs text-(--text-secondary)">{description}</span>
                    </span>
                  </label>
                )
              })}
            </RadioGroup>

            {draft.mode === 'general' ? (
              <div className="mt-2 flex min-h-0 flex-1 flex-col">
                <dl className="divide-y divide-fill-2 rounded-lg border border-fill-2 bg-card">
                  <SummaryRow
                    label="Workflow access"
                    value="All current and future compatible live workflows"
                  />
                  <SummaryRow label="Built-in tools" value="All 7 tools enabled" />
                  <SummaryRow
                    label="Initial key"
                    value="Primary client · Expires in 90 days · 180 requests/min"
                  />
                </dl>
                <div className="mt-2 flex gap-2 rounded-lg border border-(--status-warning-br) bg-(--status-warning-0) px-3 py-2">
                  <AlertCircle size={14} strokeWidth={1.5} className="mt-0.5 shrink-0 text-(--status-warning-1)" aria-hidden />
                  <div className="min-w-0">
                    <p className="text-xs leading-4 text-(--text-secondary)">
                      This MCP server will automatically publish workflows that are currently deployed or deployed in the future. Each workflow’s latest live deployment will be used.
                    </p>
                    <p className="mt-1 text-xs leading-4 text-(--text-secondary)">
                      This does not permit arbitrary workflow execution by ID. Only workflows safely materialized by ModuleX are published.
                    </p>
                    <label className="mt-2 flex items-start gap-2 text-xs text-(--text-primary)">
                      <Checkbox
                        checked={draft.allDeployedAcknowledged}
                        onCheckedChange={next => {
                          setDraft(current => ({
                            ...current,
                            allDeployedAcknowledged: Boolean(next),
                          }))
                          setErrors(current => ({
                            ...current,
                            workflowTools: '',
                          }))
                        }}
                        aria-describedby={errors.workflowTools ? 'mcp-general-scope-error' : undefined}
                      />
                      <span>
                        I understand that existing keys will automatically gain access to workflows deployed in the future.
                      </span>
                    </label>
                    {errors.workflowTools ? (
                      <p
                        id="mcp-general-scope-error"
                        role="alert"
                        className="mt-1 text-xs text-destructive"
                      >
                        {errors.workflowTools}
                      </p>
                    ) : null}
                  </div>
                </div>
              </div>
            ) : (
              <div className="mt-2 min-h-0 flex-1">
                <div className="overflow-hidden rounded-lg border border-fill-2 bg-card">
                  <DisclosureRow
                    title="Workflow access"
                    summary={draft.advanced.workflowScope === 'all_deployed' ? 'All deployed' : 'Selected'}
                    icon={<Workflow size={14} strokeWidth={1.5} aria-hidden />}
                    open={advancedSection === 'workflow'}
                    onOpen={() => openAdvancedSection('workflow')}
                    disabled={Boolean(recoveredServer)}
                  >
                    <div className="grid grid-cols-2 gap-2">
                      {([
                        ['all_deployed', 'All deployed workflows'],
                        ['selected', 'Selected workflows'],
                      ] as const).map(([scope, label]) => (
                        <button
                          key={scope}
                          type="button"
                          aria-pressed={draft.advanced.workflowScope === scope}
                          onClick={() => {
                            updateAdvanced({ workflowScope: scope })
                            setErrors(current => ({
                              ...current,
                              workflowTools: '',
                            }))
                          }}
                          className={cn(
                            'flex min-h-8 items-center gap-2 rounded-md border border-fill-2 px-2 text-left text-xs focus:outline-none focus-visible:shadow-focus',
                            draft.advanced.workflowScope === scope
                              ? 'bg-fill-1 font-medium'
                              : 'hover:bg-fill-3'
                          )}
                        >
                          {draft.advanced.workflowScope === scope
                            ? <Check size={14} strokeWidth={1.5} className="text-(--text-primary)" aria-hidden />
                            : <span className="size-3.5" />}
                          {label}
                        </button>
                      ))}
                    </div>
                    {draft.advanced.workflowScope === 'selected' ? (
                      <div className="mt-2">
                        <McpWorkflowSelector
                          organizationId={organizationId}
                          enabled
                          value={draft.advanced.workflowTools}
                          maxSelections={
                            MCP_MAX_TOOLS_PER_SERVER -
                            draft.advanced.builtinTools.length
                          }
                          onChange={workflowTools => {
                            updateAdvanced({ workflowTools })
                            setErrors(current => ({
                              ...current,
                              workflowTools: '',
                            }))
                          }}
                        />
                        {errors.workflowTools ? <p role="alert" className="mt-1.5 text-xs text-destructive">{errors.workflowTools}</p> : null}
                      </div>
                    ) : (
                      <div className="mt-2 rounded-md border border-(--status-warning-br) bg-(--status-warning-0) px-2.5 py-2">
                        <p className="text-xs leading-4 text-(--text-secondary)">
                          This MCP server will automatically publish workflows that are currently deployed or deployed in the future. Each workflow’s latest live deployment will be used.
                        </p>
                        <p className="mt-1 text-xs leading-4 text-(--text-secondary)">
                          This does not permit arbitrary workflow execution by ID. Only workflows safely materialized by ModuleX are published.
                        </p>
                        <label className="mt-2 flex items-start gap-2 text-xs text-(--text-primary)">
                          <Checkbox
                            checked={draft.allDeployedAcknowledged}
                            onCheckedChange={next => {
                              setDraft(current => ({
                                ...current,
                                allDeployedAcknowledged: Boolean(next),
                              }))
                              setErrors(current => ({
                                ...current,
                                workflowTools: '',
                              }))
                            }}
                            aria-describedby={errors.workflowTools ? 'mcp-advanced-scope-error' : undefined}
                          />
                          <span>
                            I understand that existing keys will automatically gain access to workflows deployed in the future.
                          </span>
                        </label>
                        {errors.workflowTools ? (
                          <p
                            id="mcp-advanced-scope-error"
                            role="alert"
                            className="mt-1 text-xs text-destructive"
                          >
                            {errors.workflowTools}
                          </p>
                        ) : null}
                      </div>
                    )}
                  </DisclosureRow>

                  <DisclosureRow
                    title="Built-in tools"
                    summary={`${draft.advanced.builtinTools.length} of 7 enabled`}
                    icon={<Wrench size={14} strokeWidth={1.5} aria-hidden />}
                    open={advancedSection === 'builtins'}
                    onOpen={() => openAdvancedSection('builtins')}
                    disabled={Boolean(recoveredServer)}
                  >
                    <McpBuiltinSelector
                      value={draft.advanced.builtinTools}
                      onChange={builtinTools => updateAdvanced({ builtinTools })}
                    />
                  </DisclosureRow>

                  <DisclosureRow
                    title="Initial key"
                    summary={`${draft.advanced.initialKeyName || 'Unnamed'} · ${draft.advanced.rateLimitPerMinute}/min`}
                    icon={<KeyRound size={14} strokeWidth={1.5} aria-hidden />}
                    open={advancedSection === 'key'}
                    onOpen={() => openAdvancedSection('key')}
                    disabled={Boolean(recoveredServer)}
                  >
                    <div className={cn(
                      'grid gap-2',
                      draft.advanced.keyExpiryMode === 'custom'
                        ? 'sm:grid-cols-[minmax(0,1fr)_8rem_9rem_7rem]'
                        : 'sm:grid-cols-[minmax(0,1fr)_9rem_8rem]'
                    )}>
                      <div className="space-y-1">
                        <Label htmlFor="mcp-key-name">Key name</Label>
                        <Input
                          id="mcp-key-name"
                          name="mcp-key-name"
                          autoComplete="off"
                          value={draft.advanced.initialKeyName}
                          onChange={event => updateAdvanced({ initialKeyName: event.target.value })}
                          aria-invalid={Boolean(errors.initialKeyName)}
                          aria-describedby={keyErrorMessage ? 'mcp-key-settings-error' : undefined}
                        />
                      </div>
                      <div className="space-y-1">
                        <Label htmlFor="mcp-key-expiry-mode">Expiration</Label>
                        <Select
                          value={draft.advanced.keyExpiryMode}
                          onValueChange={value => updateAdvanced({
                            keyExpiryMode: value as 'default' | 'custom',
                          })}
                        >
                          <SelectTrigger
                            id="mcp-key-expiry-mode"
                            className="h-9 w-full text-xs"
                            aria-label="Key expiration"
                          >
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value="default">Default · 90 days</SelectItem>
                            <SelectItem value="custom">Custom date</SelectItem>
                          </SelectContent>
                        </Select>
                      </div>
                      <div className="space-y-1">
                        <Label htmlFor="mcp-key-limit">Requests/min</Label>
                        <Input
                          id="mcp-key-limit"
                          name="mcp-key-limit"
                          autoComplete="off"
                          inputMode="numeric"
                          type="number"
                          min={1}
                          max={1000}
                          value={draft.advanced.rateLimitPerMinute}
                          onChange={event => updateAdvanced({
                            rateLimitPerMinute: Number(event.target.value),
                          })}
                          aria-invalid={Boolean(errors.rateLimitPerMinute)}
                          aria-describedby={keyErrorMessage ? 'mcp-key-settings-error' : undefined}
                        />
                      </div>
                      {draft.advanced.keyExpiryMode === 'custom' ? (
                        <div className="space-y-1">
                          <Label htmlFor="mcp-key-expiry">Expires on</Label>
                          <Input
                            id="mcp-key-expiry"
                            name="mcp-key-expiry"
                            autoComplete="off"
                            type="date"
                            value={draft.advanced.keyExpiresOn}
                            max={maxExpiry}
                            onChange={event => updateAdvanced({ keyExpiresOn: event.target.value })}
                            aria-invalid={Boolean(errors.keyExpiresOn)}
                            aria-describedby={keyErrorMessage ? 'mcp-key-settings-error' : undefined}
                          />
                        </div>
                      ) : null}
                    </div>
                    {keyErrorMessage ? (
                      <p
                        id="mcp-key-settings-error"
                        role="alert"
                        className="mt-1 text-2xs leading-4 text-destructive"
                      >
                        {keyErrorMessage}
                      </p>
                    ) : draft.advanced.keyExpiryMode === 'custom' ? (
                      <p className="mt-1 text-2xs text-(--text-secondary)">
                        Expiration can be up to 365 days from today.
                      </p>
                    ) : null}
                  </DisclosureRow>
                </div>
              </div>
            )}

            {submitError ? (
              <div role="alert" className="mt-2 flex shrink-0 items-start gap-2 rounded-lg border border-(--status-danger-br) bg-(--status-danger-0) px-3 py-2">
                <AlertCircle size={14} strokeWidth={1.5} className="mt-0.5 shrink-0 text-(--status-danger-1)" aria-hidden />
                <div className="min-w-0 flex-1">
                  <p className="text-xs font-medium">Server creation did not finish</p>
                  <p className="text-xs text-(--text-secondary)">{submitMessage}</p>
                  {submitError.correlationId ? <p className="font-mono text-2xs text-(--text-tier-3)">Reference: {submitError.correlationId}</p> : null}
                </div>
                {recoveredServer ? <Button variant="outline" size="sm" onClick={() => onOpenServer(recoveredServer.id)}>Open server</Button> : null}
              </div>
            ) : null}
          </div>
        )}
      </div>

      <div className="flex shrink-0 items-end justify-between gap-3 border-t border-fill-2 pt-2.5">
        <Button
          variant="outline"
          className="min-h-11 md:min-h-0"
          onClick={() => {
            setErrors({})
            if (step === 2) onStepChange(1)
            else onCancel()
          }}
          disabled={isSubmitting}
        >
          <ArrowLeft size={14} strokeWidth={1.5} aria-hidden />
          {step === 1 ? 'Cancel' : 'Back'}
        </Button>
        {step === 1 ? (
          <Button
            variant="secondary"
            className="min-h-11 md:min-h-0"
            onClick={() => {
              if (validateBasics()) onStepChange(2)
            }}
          >
            Continue
            <ArrowRight size={14} strokeWidth={2} aria-hidden />
          </Button>
        ) : (
          <div className="flex items-end gap-3">
            <Button
              className="min-h-11 md:min-h-0"
              onClick={createServer}
              disabled={isSubmitting || Boolean(recoveredServer)}
            >
              {isSubmitting
                ? <Loader2 size={14} strokeWidth={1.5} className="animate-spin" aria-hidden />
                : draft.mode === 'general'
                  ? <ServerCog size={14} strokeWidth={2} aria-hidden />
                  : <SlidersHorizontal size={14} strokeWidth={2} aria-hidden />}
              {isSubmitting ? 'Creating…' : 'Create MCP server'}
            </Button>
          </div>
        )}
      </div>
    </div>
  )
}
