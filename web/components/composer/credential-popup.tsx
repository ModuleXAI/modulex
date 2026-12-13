// Modified for the self-hosted version of ModuleX.
'use client'

import { useEffect, useRef, useState } from 'react'
import { motion } from 'motion/react'
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  Clock,
  ExternalLink,
  Key,
  Loader2,
  Lock,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ToolLogo } from '@/components/ui/tool-logo'
import { cn } from '@/lib/utils'
import { defaultProviderIconName, isIconifyName } from '@/lib/icons'
import { credentialsAPI } from '@/lib/api/credentials'
import { useChatStore } from '@/components/composer/chat-store-context'
import { SkipHint } from '@/components/composer/ui/skip-hint'
import { isOAuthCallbackResultMessage } from '@/types/credentials'
import type {
  CredentialAuthOption,
  CredentialAuthType,
  CredentialRequest,
} from '@/lib/types/composer'

interface CredentialPopupProps {
  request: CredentialRequest
  answered: boolean
}

// Backend state TTL for composer linkage is 5 min. If the user takes longer,
// the auto-resume path can't fire — FE pre-empts with a timeout response so
// the agent sees an explicit failure instead of waiting indefinitely.
const OAUTH_TIMEOUT_MS = 5 * 60 * 1000

const DEFAULT_OAUTH_REDIRECT =
  (typeof window === 'undefined' ? '' : window.location.origin) + '/backend/credentials/oauth2/callback'

export function CredentialPopup({ request, answered }: CredentialPopupProps) {
  // Skip the chooser screen when there's only one auth_option — the picker
  // would just show a single button. Back from the sub-state still returns
  // to the picker (where Skip is also reachable when required === false).
  const [selectedAuthType, setSelectedAuthType] = useState<string | null>(
    request.auth_options.length === 1
      ? request.auth_options[0].auth_type
      : null
  )

  const useStore = useChatStore()
  const submittingUserInput = useStore((s) => s.submittingUserInput)
  const userInputError = useStore((s) => s.userInputError)
  const pendingRequestId = useStore((s) => s.pendingRequestId)
  const submit = useStore((s) => s.submitUserInputResponse)
  const clearError = useStore((s) => s.clearUserInputError)

  const isActive = pendingRequestId === request.request_id
  const error = isActive ? userInputError : null

  useEffect(() => {
    if (error?.status === 409) {
      const handle = setTimeout(() => clearError(), 2000)
      return () => clearTimeout(handle)
    }
  }, [error?.status, clearError])

  if (answered) {
    return <CredentialShell answered request={request} />
  }

  if (error) {
    return (
      <CredentialShell request={request} accent={accentForStatus(error.status)}>
        <ErrorRow status={error.status} message={error.message} />
      </CredentialShell>
    )
  }

  const selectedOption = selectedAuthType
    ? request.auth_options.find((o) => o.auth_type === selectedAuthType) ?? null
    : null

  // Skip is offered on every state (picker + OAuth2 sub-state + form-based
  // sub-state) when the agent flagged the credential as optional. Suppressing
  // when required === true keeps the agent's hard-prerequisite path intact.
  const onSkip: (() => void) | undefined = request.required
    ? undefined
    : () => submit({ kind: 'skipped', reason: 'user closed widget' })

  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.18 }}
    >
      <CredentialShell accent="prompt" request={request}>
        {!selectedOption && (
          <AuthTypePicker
            request={request}
            disabled={submittingUserInput}
            onPick={setSelectedAuthType}
            onSkip={onSkip}
          />
        )}

        {selectedOption && selectedOption.auth_type === 'oauth2' && (
          <OAuth2Branch
            request={request}
            option={selectedOption}
            onBack={() => setSelectedAuthType(null)}
            onSkip={onSkip}
          />
        )}

        {selectedOption && selectedOption.auth_type !== 'oauth2' && (
          <FormBasedBranch
            request={request}
            option={selectedOption}
            onBack={() => setSelectedAuthType(null)}
            onSkip={onSkip}
          />
        )}
      </CredentialShell>
    </motion.div>
  )
}

// -----------------------------------------------------------------------------
// Shell + header
// -----------------------------------------------------------------------------

type Accent = 'prompt' | 'stale' | 'forbidden' | 'concurrency' | 'error' | 'none'

function accentForStatus(status: number): Accent {
  if (status === 410) return 'stale'
  if (status === 403) return 'forbidden'
  if (status === 409) return 'concurrency'
  return 'error'
}

function CredentialShell({
  children,
  answered,
  accent = 'none',
  request,
}: {
  children?: React.ReactNode
  answered?: boolean
  accent?: Accent
  request: CredentialRequest
}) {
  // Figma widget chrome (2:3062/2:3733): bordered --composer-widget-bg card;
  // error accents keep a destructive hairline.
  return (
    <div
      role="region"
      aria-label={`Add credential for ${request.integration_display_name}`}
      data-composer-prompt={accent}
      data-answered={answered || undefined}
      className={cn(
        'rounded-[10px] bg-(--composer-widget-bg) text-card-foreground overflow-hidden min-w-0 max-w-full p-[13px]',
        accent === 'forbidden' || accent === 'error'
          ? 'border border-destructive/40'
          : 'border border-(--peek-card-border)',
        answered && 'opacity-55'
      )}
    >
      <div className="min-w-0 max-w-full space-y-2.5">
        <CredentialHeader request={request} dim={answered} />
        {!answered && children}
      </div>
    </div>
  )
}

function CredentialHeader({
  request,
  dim,
}: {
  request: CredentialRequest
  dim?: boolean
}) {
  // Answered state (Figma 2:3062/2:3733): inline small logo + "Connect {tool}"
  // on one line, 11px muted sub-line. The 55% dim lives on the shell.
  if (dim) {
    const iconLogo = isIconifyName(request.integration_logo)
      ? request.integration_logo
      : defaultProviderIconName(request.integration_name)
    return (
      <div className="min-w-0 max-w-full">
        <div className="flex items-center gap-2 min-w-0">
          <ToolLogo
            toolName={request.integration_name}
            logo={iconLogo}
            alt={request.integration_display_name}
            customSize={15}
            rounded={false}
          />
          <span className="text-sm font-medium truncate">
            Connect {request.integration_display_name}
          </span>
        </div>
        <p className="pt-1 text-xs text-(--peek-muted) wrap-break-word wrap-anywhere">
          {request.message}
        </p>
      </div>
    )
  }

  // Active anatomy kept: logo tile with an alert overlay badge, then the
  // title line, then the request message.
  return (
    <div className="space-y-2 min-w-0 max-w-full">
      <div className="relative inline-flex">
        <IntegrationLogo
          logo={request.integration_logo}
          name={request.integration_name}
          alt={request.integration_display_name}
          dim={dim}
          size="lg"
        />
        {!dim && (
          <span
            aria-hidden="true"
            className="absolute -bottom-1 -right-1 flex h-3.5 w-3.5 items-center justify-center rounded-[5px] text-white"
            style={{ backgroundColor: 'var(--status-warning-1)' }}
          >
            <AlertTriangle size={9} strokeWidth={2.5} />
          </span>
        )}
      </div>
      <div className="min-w-0">
        <div
          className={cn(
            'text-sm font-semibold wrap-break-word wrap-anywhere',
            dim && 'text-muted-foreground'
          )}
        >
          Connect {request.integration_display_name}
        </div>
        {request.pending_node_name && (
          <div className="text-xs text-muted-foreground leading-tight wrap-break-word">
            for{' '}
            <span className="font-mono text-2xs">
              {request.pending_node_name}
            </span>
          </div>
        )}
      </div>
      <p className="text-xs text-muted-foreground wrap-break-word wrap-anywhere">
        {request.message}
      </p>
    </div>
  )
}

function IntegrationLogo({
  logo,
  name,
  alt,
  dim,
  size = 'md',
}: {
  logo: string | null
  name: string
  alt: string
  dim?: boolean
  size?: 'sm' | 'md' | 'lg'
}) {
  const box = size === 'sm' ? 'w-4 h-4' : size === 'lg' ? 'w-10 h-10' : 'w-7 h-7'
  const px = size === 'sm' ? 16 : size === 'lg' ? 40 : 28

  // Resolve through the same Iconify pipeline the Integrations tab uses
  // (ToolLogo → resolveIconName), which renders both the local `modulex:` set
  // and the remote `logos:` brand set. Prefer the backend-supplied Iconify
  // name; fall back to the `modulex:` slug convention when it's absent or a
  // non-Iconify value (URL/null). ToolLogo drops to the placeholder if neither
  // icon can be resolved.
  const iconLogo = isIconifyName(logo) ? logo : defaultProviderIconName(name)

  return (
    <div
      className={cn(
        'flex-shrink-0 rounded-[10px] bg-(--peek-chip-bg) border border-(--peek-chip-border) flex items-center justify-center overflow-hidden',
        box,
        dim && 'opacity-60'
      )}
    >
      <ToolLogo
        toolName={name}
        logo={iconLogo}
        alt={alt}
        customSize={Math.round(px * 0.72)}
        rounded={false}
      />
    </div>
  )
}

// -----------------------------------------------------------------------------
// Auth type picker
// -----------------------------------------------------------------------------

function AuthTypePicker({
  request,
  disabled,
  onPick,
  onSkip,
}: {
  request: CredentialRequest
  disabled?: boolean
  onPick: (authType: string) => void
  onSkip?: () => void
}) {
  return (
    <div className="space-y-2 min-w-0 max-w-full">
      <div className="grid gap-1 min-w-0">
        {request.auth_options.map((opt) => (
          <AuthTypeRow
            key={opt.auth_type}
            option={opt}
            disabled={disabled}
            onClick={() => onPick(opt.auth_type)}
          />
        ))}
      </div>
      {onSkip && (
        <div className="flex justify-start pt-0.5 min-w-0">
          <SkipHint onClick={onSkip} disabled={disabled} />
        </div>
      )}
    </div>
  )
}

function AuthTypeRow({
  option,
  disabled,
  onClick,
}: {
  option: CredentialAuthOption
  disabled?: boolean
  onClick: () => void
}) {
  const Icon = iconForAuthType(option.auth_type)
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={cn(
        // Peek-chip chrome (was .surface-trigger — its unlayered bg/border
        // would override the widget retone); focus-visible mirrors hover.
        'group flex items-center gap-2 rounded-[7px] px-2 py-1.5 text-left min-w-0 max-w-full',
        'bg-(--peek-chip-bg) border border-(--peek-chip-border)',
        'transition-colors duration-fast',
        'hover:bg-fill-2 hover:border-(--border-default)',
        'focus-visible:bg-fill-2 focus-visible:border-(--border-default)',
        'disabled:opacity-50 disabled:cursor-not-allowed'
      )}
    >
      {/* Lead with the auth-method icon — the integration logo is reserved for
          the top-left Connect header so it isn't repeated on every row. */}
      <Icon
        size={14}
        strokeWidth={1.5}
        className="flex-shrink-0 text-muted-foreground"
        aria-hidden="true"
      />
      <div className="flex-1 min-w-0">
        <div className="text-xs font-medium leading-tight truncate">
          {option.display_name}
        </div>
        <div className="text-2xs text-muted-foreground font-mono leading-tight">
          {option.auth_type}
        </div>
      </div>
      {option.test_supported && (
        <ShieldCheck
          size={11}
          strokeWidth={1.75}
          className="flex-shrink-0 text-(--status-success-1)"
          aria-label="Backend validates this credential"
        />
      )}
    </button>
  )
}

function iconForAuthType(authType: CredentialAuthType) {
  switch (authType) {
    case 'oauth2':
      return ExternalLink
    case 'api_key':
      return Key
    case 'bearer_token':
      return Key
    case 'custom':
      return Lock
    default:
      return Key
  }
}

// -----------------------------------------------------------------------------
// OAuth2 branch
// -----------------------------------------------------------------------------

function OAuth2Branch({
  request,
  option,
  onBack,
  onSkip,
}: {
  request: CredentialRequest
  option: CredentialAuthOption
  onBack: () => void
  onSkip?: () => void
}) {
  const useStore = useChatStore()
  const currentChatId = useStore((s) => s.currentChatId)
  // The chat is mid-run here (awaiting a credential), so link OAuth to the model the
  // run started with — same source resume uses — falling back to the live selection.
  const activeRunLLM = useStore((s) => s.activeRunLLM)
  const liveSelectedLLM = useStore((s) => s.selectedLLM)
  const selectedLLM = activeRunLLM ?? liveSelectedLLM
  const submit = useStore((s) => s.submitUserInputResponse)
  const submittingUserInput = useStore((s) => s.submittingUserInput)

  const [inFlight, setInFlight] = useState(false)
  const [localError, setLocalError] = useState<string | null>(null)

  const popupRef = useRef<Window | null>(null)
  const messageHandlerRef = useRef<((event: MessageEvent) => void) | null>(null)
  const closePollRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const cleanup = () => {
    if (messageHandlerRef.current) {
      window.removeEventListener('message', messageHandlerRef.current)
      messageHandlerRef.current = null
    }
    if (closePollRef.current) {
      clearInterval(closePollRef.current)
      closePollRef.current = null
    }
    if (timeoutRef.current) {
      clearTimeout(timeoutRef.current)
      timeoutRef.current = null
    }
    if (popupRef.current && !popupRef.current.closed) {
      popupRef.current.close()
    }
    popupRef.current = null
  }

  useEffect(() => {
    return cleanup
  }, [])

  const reportFailure = async (
    errorCode: string,
    errorMessage: string,
    retryable: boolean
  ) => {
    cleanup()
    await submit({
      kind: 'credential_failed',
      integration_name: request.integration_name,
      auth_type: 'oauth2',
      error_code: errorCode,
      error_message: errorMessage,
      retryable,
    })
  }

  const onConnect = async () => {
    setLocalError(null)
    if (!currentChatId) {
      setLocalError('No active chat — cannot link credential to composer.')
      return
    }
    if (!selectedLLM) {
      setLocalError('No LLM selected — cannot link credential to composer.')
      return
    }

    setInFlight(true)
    try {
      const initiate = await credentialsAPI.initiateOAuth2({
        integration_name: request.integration_name,
        use_modulex_oauth: true,
        redirect_uri: DEFAULT_OAUTH_REDIRECT,
        composer_chat_id: currentChatId,
        composer_request_id: request.request_id,
        composer_llm_config: selectedLLM,
      })

      const width = 600
      const height = 700
      const left = window.screenX + (window.outerWidth - width) / 2
      const top = window.screenY + (window.outerHeight - height) / 2
      const popup = window.open(
        initiate.authorization_url,
        'oauth_popup',
        `width=${width},height=${height},left=${left},top=${top},popup=yes`
      )
      popupRef.current = popup

      if (!popup) {
        setInFlight(false)
        setLocalError('Popup blocked — allow popups for this site and retry.')
        return
      }

      const handleMessage = (event: MessageEvent) => {
        if (event.origin !== window.location.origin) return
        if (!isOAuthCallbackResultMessage(event.data)) return

        if (event.data.type === 'oauth_callback_success') {
          // Trust backend auto-resume — backend's OAuth callback fires the
          // composer resume server-side and emits a `run_resumed` SSE event on
          // the old run's channel before the new run's task starts publishing.
          // The store's _handleSSEEvent handler picks up `run_resumed` and
          // swaps the SSE channel. The FE just needs to close the popup here.
          cleanup()
          toast.success(
            `${request.integration_display_name} connected — composer resuming…`
          )
          // submittingUserInput will flip via the SSE swap; no /resume call.
        } else {
          void reportFailure(
            event.data.errorCode ?? 'oauth_error',
            event.data.message,
            true
          )
        }
      }
      messageHandlerRef.current = handleMessage
      window.addEventListener('message', handleMessage)

      // If the user closes the popup without completing, the backend never
      // hits the callback path and the FE needs to release the agent.
      closePollRef.current = setInterval(() => {
        if (popupRef.current && popupRef.current.closed) {
          if (closePollRef.current) {
            clearInterval(closePollRef.current)
            closePollRef.current = null
          }
          // If a success message already cleaned us up, popupRef is null —
          // this branch only fires for genuine "closed without success".
          if (messageHandlerRef.current) {
            void reportFailure(
              'popup_closed',
              'User closed the OAuth popup without completing.',
              true
            )
          }
        }
      }, 500)

      timeoutRef.current = setTimeout(() => {
        if (messageHandlerRef.current) {
          void reportFailure(
            'timeout',
            'OAuth flow timed out before completion.',
            true
          )
        }
      }, OAUTH_TIMEOUT_MS)
    } catch (e) {
      setInFlight(false)
      const message = e instanceof Error ? e.message : 'Failed to start OAuth'
      setLocalError(message)
    }
  }

  return (
    <div className="space-y-2">
      <SelectedOptionHeader option={option} onBack={onBack} disabled={inFlight} />

      {option.setup_instructions && option.setup_instructions.length > 0 && (
        <SetupInstructions items={option.setup_instructions} />
      )}

      {localError && <LocalError message={localError} />}

      <div className="flex flex-wrap items-center justify-end gap-x-2 gap-y-1 pt-0.5 min-w-0">
        {onSkip && (
          <SkipHint
            onClick={() => {
              cleanup()
              onSkip()
            }}
            disabled={submittingUserInput}
            className="mr-auto"
          />
        )}
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={onConnect}
          disabled={inFlight || submittingUserInput}
          className="h-8 flex-shrink-0 gap-1.5 rounded-[10px] border-(--peek-chip-border) bg-(--peek-chip-bg) px-3 text-xs font-medium text-foreground"
        >
          {inFlight ? (
            <>
              <Loader2
                size={11}
                strokeWidth={1.5}
                className="motion-safe:animate-spin flex-shrink-0"
                aria-hidden="true"
              />
              <span className="truncate max-w-40">Waiting…</span>
            </>
          ) : (
            <>
              <Key
                size={12}
                strokeWidth={1.5}
                className="flex-shrink-0"
                aria-hidden="true"
              />
              <span className="truncate max-w-48">
                Continue with {request.integration_display_name}
              </span>
            </>
          )}
        </Button>
      </div>
    </div>
  )
}

// -----------------------------------------------------------------------------
// Form-based branch (api_key / bearer_token / custom)
// -----------------------------------------------------------------------------

function FormBasedBranch({
  request,
  option,
  onBack,
  onSkip,
}: {
  request: CredentialRequest
  option: CredentialAuthOption
  onBack: () => void
  onSkip?: () => void
}) {
  const useStore = useChatStore()
  const submit = useStore((s) => s.submitUserInputResponse)
  const submittingUserInput = useStore((s) => s.submittingUserInput)

  const [values, setValues] = useState<Record<string, string>>({})
  const [posting, setPosting] = useState(false)
  const [localError, setLocalError] = useState<string | null>(null)

  const fields = option.fields ?? []
  const requiredFieldsFilled = fields
    .filter((f) => f.required !== false)
    .every((f) => (values[f.name] ?? '').trim().length > 0)
  const canSubmit =
    !posting && !submittingUserInput && (fields.length === 0 || requiredFieldsFilled)

  const onSubmit = async () => {
    if (!canSubmit) return
    setPosting(true)
    setLocalError(null)
    try {
      const credentialId = await createCredentialForOption(
        request.integration_name,
        option,
        values
      )
      await submit({
        kind: 'credential_added',
        credential_id: credentialId,
        integration_name: request.integration_name,
        auth_type: option.auth_type,
      })
    } catch (e) {
      setPosting(false)
      const message =
        e instanceof Error ? e.message : 'Failed to create credential'
      setLocalError(message)
    }
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (canSubmit) void onSubmit()
      }}
      className="space-y-2"
    >
      <SelectedOptionHeader
        option={option}
        onBack={onBack}
        disabled={posting || submittingUserInput}
      />

      {option.setup_instructions && option.setup_instructions.length > 0 && (
        <SetupInstructions items={option.setup_instructions} />
      )}

      {fields.length > 0 && (
        <div className="space-y-1.5">
          {fields.map((field) => {
            const fieldId = `${request.request_id}-${field.name}`
            return (
              <div key={field.name} className="space-y-0.5">
                <Label
                  htmlFor={fieldId}
                  className="text-xs text-muted-foreground"
                >
                  {field.label ?? field.name}
                  {field.required !== false && (
                    <span className="text-destructive ml-0.5">*</span>
                  )}
                </Label>
                <Input
                  id={fieldId}
                  type={field.type === 'password' ? 'password' : 'text'}
                  value={values[field.name] ?? ''}
                  onChange={(e) =>
                    setValues((prev) => ({
                      ...prev,
                      [field.name]: e.target.value,
                    }))
                  }
                  placeholder={field.placeholder}
                  disabled={posting || submittingUserInput}
                  className="text-xs h-8"
                />
              </div>
            )
          })}
        </div>
      )}

      {localError && <LocalError message={localError} />}

      <div className="flex flex-wrap items-center justify-end gap-x-2 gap-y-1 pt-0.5 min-w-0">
        {onSkip && (
          <SkipHint
            onClick={onSkip}
            disabled={posting || submittingUserInput}
            className="mr-auto"
          />
        )}
        <Button
          type="submit"
          variant="outline"
          size="sm"
          disabled={!canSubmit}
          className="h-8 flex-shrink-0 gap-1.5 rounded-[10px] border-(--peek-chip-border) bg-(--peek-chip-bg) px-3 text-xs font-medium text-foreground"
        >
          {posting ? (
            <>
              <Loader2
                size={11}
                strokeWidth={1.5}
                className="motion-safe:animate-spin flex-shrink-0"
                aria-hidden="true"
              />
              <span className="truncate max-w-40">Saving…</span>
            </>
          ) : (
            <>
              <Key
                size={12}
                strokeWidth={1.5}
                className="flex-shrink-0"
                aria-hidden="true"
              />
              <span className="truncate max-w-48">
                Save credential
              </span>
            </>
          )}
        </Button>
      </div>
    </form>
  )
}

async function createCredentialForOption(
  integrationName: string,
  option: CredentialAuthOption,
  values: Record<string, string>
): Promise<string> {
  // Keyed by the schema field name VERBATIM; drop empties so no blank keys are sent
  // (an empty optional field, e.g. an unset base_url, must not reach auth_data).
  const authData: Record<string, string> = {}
  for (const field of option.fields ?? []) {
    const value = (values[field.name] ?? '').trim()
    if (value !== '') authData[field.name] = value
  }

  switch (option.auth_type) {
    case 'api_key': {
      const result = await credentialsAPI.createAPIKey({
        integration_name: integrationName,
        auth_data: authData,
      })
      return result.credential_id
    }
    case 'bearer_token': {
      const result = await credentialsAPI.createBearer({
        integration_name: integrationName,
        auth_data: authData,
      })
      return result.credential_id
    }
    case 'custom': {
      const result = await credentialsAPI.createCustom({
        integration_name: integrationName,
        auth_type: option.auth_type,
        auth_data: authData,
      })
      return result.credential_id
    }
    default:
      throw new Error(
        `Unsupported auth_type for form-based credential: ${option.auth_type}`
      )
  }
}

// -----------------------------------------------------------------------------
// Shared subcomponents
// -----------------------------------------------------------------------------

function SelectedOptionHeader({
  option,
  onBack,
  disabled,
}: {
  option: CredentialAuthOption
  onBack: () => void
  disabled?: boolean
}) {
  return (
    <div className="flex items-center gap-1.5">
      <Button
        type="button"
        variant="ghost"
        size="sm"
        onClick={onBack}
        disabled={disabled}
        className="h-6 px-1 text-xs text-muted-foreground"
      >
        <ArrowLeft size={12} strokeWidth={1.5} aria-hidden="true" />
        <span>Back</span>
      </Button>
      <span className="text-xs text-muted-foreground">
        Using <span className="font-mono text-2xs">{option.display_name}</span>
      </span>
    </div>
  )
}

function SetupInstructions({ items }: { items: string[] }) {
  return (
    <ul className="space-y-0.5 rounded-sm border border-(--peek-card-border) bg-(--peek-chip-bg) p-2 text-xs text-muted-foreground leading-relaxed">
      {items.map((item, idx) => (
        <li key={idx} className="flex gap-1.5">
          <span aria-hidden="true">•</span>
          <span>{item}</span>
        </li>
      ))}
    </ul>
  )
}

function LocalError({ message }: { message: string }) {
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex items-start gap-1.5 rounded-sm border border-destructive/30 bg-destructive/5 p-1.5"
    >
      <AlertCircle
        size={12}
        strokeWidth={1.5}
        className="mt-0.5 flex-shrink-0 text-destructive"
        aria-hidden="true"
      />
      <p className="text-xs text-destructive leading-relaxed">{message}</p>
    </div>
  )
}

function ErrorRow({ status, message }: { status: number; message: string }) {
  const { Icon, copy, spinning } = errorPresentation(status, message)
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex items-start gap-2 rounded-sm border border-(--peek-card-border) bg-(--peek-chip-bg) p-2"
    >
      <Icon
        size={14}
        strokeWidth={1.5}
        className={cn(
          'mt-0.5 flex-shrink-0 text-muted-foreground',
          spinning && 'motion-safe:animate-spin'
        )}
        aria-hidden="true"
      />
      <p className="text-xs text-muted-foreground leading-relaxed">{copy}</p>
    </div>
  )
}

type ErrorPresentation = {
  Icon: typeof AlertCircle
  copy: string
  spinning?: boolean
}

function errorPresentation(status: number, message: string): ErrorPresentation {
  if (status === 410) {
    return {
      Icon: Clock,
      copy: 'This credential request is no longer active. Please send a new message.',
    }
  }
  if (status === 403) {
    return {
      Icon: ShieldAlert,
      copy: 'This credential request was made for a different user.',
    }
  }
  if (status === 409) {
    return {
      Icon: Loader2,
      copy: 'Another response is being processed…',
      spinning: true,
    }
  }
  if (status === 400) {
    return {
      Icon: AlertCircle,
      copy: `Response could not be validated: ${message}`,
    }
  }
  if (status >= 500) {
    return {
      Icon: AlertCircle,
      copy: 'Server error. Please try again.',
    }
  }
  return { Icon: AlertCircle, copy: message }
}
