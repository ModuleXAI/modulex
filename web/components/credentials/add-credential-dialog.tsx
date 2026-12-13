// Modified for the self-hosted version of ModuleX.
'use client'

import { isPublicTool } from '@/lib/public-tools'
import { track } from '@/lib/analytics'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group'
import { ScrollArea } from '@/components/ui/scroll-area'
import { credentialsAPI } from '@/lib/api/credentials'
import { ROUTES } from '@/lib/routes'
import { buildAuthDataFromSchema, getInvalidAuthFields, isSecretField } from '@/lib/utils/credential-auth'
import { statusBadgeClass, statusBorderClass, statusTextClass } from '@/lib/status-styles'
import { cn } from '@/lib/utils'
import { useAppOrganization } from '@/hooks/use-app-organization'
import { ToolLogo } from '@/components/ui/tool-logo'
import { readCredentials, refetchCredentials, credentialsForIntegration } from '@/hooks/use-credentials'
import { useIntegrations } from '@/hooks/use-integrations'
import { useCopyToClipboard } from '@/lib/hooks/use-copy-to-clipboard'
import type { TestTemporaryCredentialResponse, AuthFieldDefinition } from '@/types/credentials'
import { isOAuthCallbackResultMessage } from '@/types/credentials'
import { motion, AnimatePresence } from 'motion/react'
import {
  ArrowLeft,
  Check,
  CheckCircle2,
  ChevronRight,
  Clipboard,
  ExternalLink,
  Eye,
  EyeOff,
  Key,
  Loader2,
  Plus,
  Search,
  Shield,
  Star,
  Trash2,
  XCircle,
} from 'lucide-react'
import { useRouter } from 'next/navigation'
import { useEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { toast } from 'sonner'


// ============================================
// TYPES & INTERFACES
// ============================================

interface AuthSchema {
  auth_type: string
  display_name?: string
  description?: string
  setup_environment_variables?: AuthFieldDefinition[]
  fields?: AuthFieldDefinition[]
  setup_instructions?: string[]
  oauth_config?: any
  required_scopes?: string[]
  important_notes?: string[]
}

interface Tool {
  name: string
  display_name: string
  description: string
  logo?: string
  app_url?: string
  docs_url?: string
  categories?: string[]
  integration_type?: string
  version?: string
  status?: string
  recommended?: boolean
  actions?: {
    name: string
    display_name?: string
    description: string
    parameters?: Record<string, any>
  }[]
  auth_schemas?: AuthSchema[]
}

interface AddCredentialDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  onSuccess?: () => void
  preSelectedTool?: string
  preSelectedToolData?: Tool
}

interface ValidationState {
  status: 'idle' | 'valid' | 'invalid'
  message?: string
}

interface HeaderEntry {
  id: string
  key: string
  value: string
}

const STANDARD_AUTH_TYPES = ['oauth2', 'api_key', 'bearer_token'] as const
type StandardAuthType = typeof STANDARD_AUTH_TYPES[number]
type OAuthMethod = 'modulex' | 'custom'

const isStandardAuthType = (type: string): type is StandardAuthType =>
  STANDARD_AUTH_TYPES.includes(type as StandardAuthType)

// Featured tools (commonly used)
const FEATURED_TOOL_NAMES = ['slack', 'github', 'notion', 'linear', 'openai', 'anthropic']

const getAuthTypeLabel = (authType: string) => {
  switch (authType) {
    case 'oauth2': return 'OAuth'
    case 'api_key': return 'API Key'
    case 'bearer_token': return 'Bearer Token'
    default: return authType.split('_').map(w => w.charAt(0).toUpperCase() + w.slice(1)).join(' ')
  }
}

const getAuthTypeIcon = (authType: string) => {
  switch (authType) {
    case 'oauth2': return Shield
    case 'api_key': return Key
    case 'bearer_token': return Shield
    default: return Key
  }
}

// ============================================
// MAIN COMPONENT
// ============================================

export function AddCredentialDialog({
  open,
  onOpenChange,
  onSuccess,
  preSelectedTool,
  preSelectedToolData
}: AddCredentialDialogProps) {
  const router = useRouter()
  const searchInputRef = useRef<HTMLInputElement>(null)
  const authMethodGroupRef = useRef<HTMLDivElement>(null)
  const { copyToClipboard } = useCopyToClipboard({ timeout: 2000 })
  const { organization } = useAppOrganization()
  const orgName = organization?.name?.trim() || ''

  // Integrations list (React Query)
  const { integrations, loading } = useIntegrations()
  const tools = integrations as Tool[]

  // View state
  const [view, setView] = useState<'select' | 'configure'>(preSelectedTool ? 'configure' : 'select')
  const [searchQuery, setSearchQuery] = useState('')

  // Selection state
  const [selectedTool, setSelectedTool] = useState<string>(preSelectedTool || '')
  const [selectedToolData, setSelectedToolData] = useState<Tool | null>(preSelectedToolData || null)
  const [credentialType, setCredentialType] = useState<string>('')
  const [oauthMethod, setOAuthMethod] = useState<OAuthMethod>('custom')

  // Form state
  const [displayName, setDisplayName] = useState('')
  const [makeDefault, setMakeDefault] = useState(true)
  const [apiKey, setApiKey] = useState('')
  const [bearerToken, setBearerToken] = useState('')
  const [clientId, setClientId] = useState('')
  const [clientSecret, setClientSecret] = useState('')
  const [scope, setScope] = useState('')
  const [customFieldValues, setCustomFieldValues] = useState<Record<string, string>>({})
  const [headersEntries, setHeadersEntries] = useState<HeaderEntry[]>([])
  const [showPassword, setShowPassword] = useState(false)

  // Loading state
  const loadingDetail = false // No longer needed - tool data comes from store directly
  const [submitting, setSubmitting] = useState(false)
  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState<TestTemporaryCredentialResponse | null>(null)
  const [credentialTested, setCredentialTested] = useState(false)

  // Validation state
  const [validationStates, setValidationStates] = useState<Record<string, ValidationState>>({})
  const [touchedFields, setTouchedFields] = useState<Record<string, boolean>>({})

  // Helper functions
  const getFieldsFromSchema = (schema: AuthSchema): AuthFieldDefinition[] => {
    return schema.fields || schema.setup_environment_variables || []
  }

  const initializeCustomFields = (schema: AuthSchema) => {
    const fields = getFieldsFromSchema(schema)
    const initialValues: Record<string, string> = {}
    fields.forEach(field => {
      initialValues[field.name] = field.default || ''
    })
    setCustomFieldValues(initialValues)
  }

  const getCurrentAuthSchema = (): AuthSchema | undefined => {
    return selectedToolData?.auth_schemas?.find(s => s.auth_type === credentialType)
  }

  // Headers management
  const addHeaderEntry = () => {
    setHeadersEntries(prev => [...prev, { id: crypto.randomUUID(), key: '', value: '' }])
  }

  const updateHeaderEntry = (id: string, field: 'key' | 'value', value: string) => {
    setHeadersEntries(prev => prev.map(entry =>
      entry.id === id ? { ...entry, [field]: value } : entry
    ))
  }

  const removeHeaderEntry = (id: string) => {
    setHeadersEntries(prev => prev.filter(entry => entry.id !== id))
  }

  const getHeadersAsObject = (): Record<string, string> => {
    return headersEntries
      .filter(entry => entry.key.trim())
      .reduce((acc, entry) => ({ ...acc, [entry.key]: entry.value }), {})
  }

  // Build auth_data STRICTLY from the selected schema's field names — keyed by
  // setup_environment_variables[].name verbatim, no generic `api_key`, no empty/
  // duplicate keys. Shared by Test and Save. See lib/utils/credential-auth.ts.
  const buildCredentialAuthData = (): Record<string, string> => {
    const currentSchema = getCurrentAuthSchema()
    const schemaFields = currentSchema ? getFieldsFromSchema(currentSchema) : []

    if (credentialType === 'api_key') {
      const data = buildAuthDataFromSchema(schemaFields, (f) =>
        isSecretField(f, 'api_key') ? apiKey : customFieldValues[f.name]
      )
      // Graceful fallback only when the schema declares no identifiable secret field.
      if (apiKey.trim() && !schemaFields.some((f) => isSecretField(f, 'api_key'))) {
        data.api_key = apiKey.trim()
      }
      return data
    }

    if (credentialType === 'bearer_token') {
      const data = buildAuthDataFromSchema(schemaFields, (f) =>
        isSecretField(f, 'bearer_token') ? bearerToken : customFieldValues[f.name]
      )
      if (bearerToken.trim() && !schemaFields.some((f) => isSecretField(f, 'bearer_token'))) {
        data.bearer_token = bearerToken.trim()
      }
      return data
    }

    // Custom (non-standard) auth: key by field name, plus JSON-encoded headers.
    const data = buildAuthDataFromSchema(schemaFields, (f) => customFieldValues[f.name])
    const headersData = getHeadersAsObject()
    if (Object.keys(headersData).length > 0) data.headers = JSON.stringify(headersData)
    return data
  }

  // Required (or regex-failing) fields blocking Test/Save for the current auth type.
  const getAuthValidationErrors = (): AuthFieldDefinition[] => {
    const currentSchema = getCurrentAuthSchema()
    const schemaFields = currentSchema ? getFieldsFromSchema(currentSchema) : []
    if (credentialType === 'api_key') {
      return getInvalidAuthFields(schemaFields, (f) =>
        isSecretField(f, 'api_key') ? apiKey : customFieldValues[f.name]
      )
    }
    if (credentialType === 'bearer_token') {
      return getInvalidAuthFields(schemaFields, (f) =>
        isSecretField(f, 'bearer_token') ? bearerToken : customFieldValues[f.name]
      )
    }
    if (credentialType === 'oauth2') {
      const oauthEnvFields = schemaFields.filter(f => f.only_for_custom === false)
      return getInvalidAuthFields(oauthEnvFields, (f) => customFieldValues[f.name])
    }
    if (!isStandardAuthType(credentialType)) {
      return getInvalidAuthFields(schemaFields, (f) => customFieldValues[f.name])
    }
    return []
  }

  const handleFieldChange = (field: string, value: string, setter: (v: string) => void) => {
    setter(value)
    const schema = getCurrentAuthSchema()
    const fields = schema ? getFieldsFromSchema(schema) : []
    const relevant = field === 'api_key' || field === 'bearer_token'
      ? fields.filter(item => isSecretField(item, field))
      : fields.filter(item => item.name === field)
    const invalid = getInvalidAuthFields(relevant, () => value).length > 0
    const state: ValidationState = !value.trim()
      ? { status: 'idle' }
      : invalid
        ? { status: 'invalid', message: 'Check the format required by this provider.' }
        : relevant.some(item => item.validation_regex)
          ? { status: 'valid', message: 'Format matches' }
          : { status: 'idle' }
    setValidationStates(prev => ({ ...prev, [field]: state }))
  }

  const markTouched = (field: string) => {
    setTouchedFields(prev => ({ ...prev, [field]: true }))
  }

  const isFieldInvalid = (field: string) =>
    Boolean(touchedFields[field]) && validationStates[field]?.status === 'invalid'

  // Effects
  useEffect(() => {
    if (open) {
      if (preSelectedTool) {
        setView('configure')
        setSelectedTool(preSelectedTool)
        if (preSelectedToolData) {
          setSelectedToolData(preSelectedToolData)
          if (preSelectedToolData.auth_schemas && preSelectedToolData.auth_schemas.length > 0) {
            setCredentialType(preSelectedToolData.auth_schemas[0].auth_type)
          }
        }
      } else {
        setView('select')
        setSelectedTool('')
        setTimeout(() => searchInputRef.current?.focus(), 100)
      }
    }
  }, [open, preSelectedTool, preSelectedToolData])

  useEffect(() => {
    if (open && preSelectedTool && tools.length > 0 && !preSelectedToolData) {
      // Use data from integrations store instead of making a separate API call
      const toolFromStore = tools.find(t => t.name === preSelectedTool)
      if (toolFromStore) {
        setSelectedToolData(toolFromStore)
        if (toolFromStore.auth_schemas?.length) {
          const firstAuthType = toolFromStore.auth_schemas[0].auth_type
          setCredentialType(firstAuthType)
          if (!isStandardAuthType(firstAuthType)) {
            initializeCustomFields(toolFromStore.auth_schemas[0])
          }
        }
      }
    }
  }, [open, preSelectedTool, tools, preSelectedToolData])

  useEffect(() => {
    if (credentialType !== 'oauth2') {
      setTestResult(null)
      setCredentialTested(false)
    }
  }, [apiKey, bearerToken, credentialType, customFieldValues])

  useEffect(() => {
    if (credentialType && selectedToolData?.auth_schemas) {
      const schema = selectedToolData.auth_schemas.find(s => s.auth_type === credentialType)
      if (schema) initializeCustomFields(schema)
    }
  }, [credentialType, selectedToolData])

  // Handlers
  const resetForm = () => {
    setView(preSelectedTool ? 'configure' : 'select')
    setSearchQuery('')
    setCredentialType('')
    setOAuthMethod('custom')
    setSelectedTool(preSelectedTool || '')
    setSelectedToolData(preSelectedToolData || null)
    setDisplayName('')
    setMakeDefault(true)
    setApiKey('')
    setBearerToken('')
    setClientId('')
    setClientSecret('')
    setScope('')
    setCustomFieldValues({})
    setHeadersEntries([])
    setShowPassword(false)
    setTesting(false)
    setTestResult(null)
    setCredentialTested(false)
    setValidationStates({})
    setTouchedFields({})
  }

  const handleClose = () => {
    resetForm()
    onOpenChange(false)
  }

  const handleSelectTool = (tool: Tool) => {
    setSelectedTool(tool.name)
    setSelectedToolData(tool)

    // Use auth_schemas from the store data directly (already loaded with include_details=true)
    if (tool.auth_schemas?.length) {
      const firstAuthType = tool.auth_schemas[0].auth_type
      setCredentialType(firstAuthType)
      if (!isStandardAuthType(firstAuthType)) {
        initializeCustomFields(tool.auth_schemas[0])
      }
    }

    setView('configure')
  }

  const handleBack = () => {
    setView('select')
    setTestResult(null)
    setCredentialTested(false)
  }

  const handlePaste = async (setter: (v: string) => void, field: string) => {
    try {
      const text = await navigator.clipboard.readText()
      handleFieldChange(field, text.trim(), setter)
      toast.success('Pasted')
    } catch {
      toast.error('Failed to paste')
    }
  }

  const handleTestCredential = async (opts?: { silentSuccess?: boolean }): Promise<boolean> => {
    if (!selectedTool) return false

    if (credentialType === 'api_key' && !apiKey.trim()) { toast.error('Enter API key'); return false }
    if (credentialType === 'bearer_token' && !bearerToken.trim()) { toast.error('Enter token'); return false }
    const validationErrors = getAuthValidationErrors()
    if (validationErrors.length > 0) {
      toast.error(`Fill required fields: ${validationErrors.map(f => f.display_name || f.label || f.name).join(', ')}`)
      return false
    }
    // Sensitive values are included verbatim (the backend has no stored value to fall
    // back on for a not-yet-saved credential).
    const authData = buildCredentialAuthData()

    setTesting(true)
    setTestResult(null)

    try {
      const result = await credentialsAPI.testTemporary({
        integration_name: selectedTool,
        auth_type: credentialType,
        auth_data: authData,
      })
      setTestResult(result)
      setCredentialTested(true)
      if (result.is_valid) {
        if (!opts?.silentSuccess) toast.success('Credential verified')
      } else {
        toast.error('Test failed', { description: result.message })
      }
      return result.is_valid
    } catch (error: any) {
      toast.error('Test failed')
      setTestResult({
        is_valid: false,
        message: error?.message || 'Test failed',
        tested_at: new Date().toISOString(),
        test_method: 'api_call',
        integration_name: selectedTool,
        auth_type: credentialType,
      })
      return false
    } finally {
      setTesting(false)
    }
  }

  const handleSubmit = async () => {
    if (!selectedTool) return
    if (credentialType === 'oauth2') {
      const validationErrors = getAuthValidationErrors()
      if (validationErrors.length > 0) {
        toast.error(`Fill required fields: ${validationErrors.map(f => f.display_name || f.label || f.name).join(', ')}`)
        return
      }
    }
    setSubmitting(true)

    try {
      if (credentialType === 'oauth2') {
        const redirectUri = (typeof window === 'undefined' ? '' : window.location.origin) + '/backend/credentials/oauth2/callback'
        // Per-user setup EnvVars (only_for_custom === false, e.g. merchant_id),
        // keyed by raw EnvVar.name. The backend re-filters to its inject-flagged keys.
        const currentSchema = getCurrentAuthSchema()
        const envVarValues = (currentSchema ? getFieldsFromSchema(currentSchema) : [])
          .filter(f => f.only_for_custom === false)
          .reduce<Record<string, string>>((acc, f) => {
            const value = customFieldValues[f.name]?.trim()
            if (value) acc[f.name] = value
            return acc
          }, {})
        const oauthData = {
          integration_name: selectedTool,
          use_modulex_oauth: oauthMethod === 'modulex',
          redirect_uri: redirectUri,
          ...(displayName && { display_name: displayName }),
          ...(makeDefault && { make_default: makeDefault }),
          ...(oauthMethod === 'custom' && { custom_oauth_config: { client_id: clientId, client_secret: clientSecret } }),
          ...(scope && { scope }),
          ...(Object.keys(envVarValues).length > 0 && { env_var_values: envVarValues }),
        }
        const result = await credentialsAPI.initiateOAuth2(oauthData)

        // If called from a context with onSuccess (e.g. workflow builder),
        // use popup to avoid navigating away from the current page
        if (onSuccess) {
          const width = 600
          const height = 700
          const left = window.screenX + (window.outerWidth - width) / 2
          const top = window.screenY + (window.outerHeight - height) / 2

          // The OAuth callback page signals completion via postMessage, but that
          // only reaches us when the callback lands on this same origin. When it
          // doesn't (e.g. the backend redirects the popup to a different frontend
          // origin in local dev), the message is silently dropped and this dialog
          // would stay open after a successful connect. Snapshot the integration's
          // credentials now so the popup-closed fallback can confirm success by
          // detecting a newly created credential instead of relying on the message.
          const integrationName = selectedTool
          const knownGrouped = readCredentials()
          const credentialsKnown = knownGrouped !== null
          const knownCredentialIds = new Set(
            credentialsForIntegration(knownGrouped, integrationName).map((c) => c.credential_id)
          )

          const popup = window.open(
            result.authorization_url,
            'oauth_popup',
            `width=${width},height=${height},left=${left},top=${top},popup=yes`
          )

          let resolved = false

          const completeSuccess = (label: string, credentialId?: string) => {
            track('credential_created', {
              integration_name: label,
              credential_type: 'oauth2',
              credential_id: credentialId,
            })
            toast.success(`${label} connected`)
            onSuccess()
            handleClose()
          }

          // Primary signal: the callback page postMessage (works same-origin).
          const handleMessage = (event: MessageEvent) => {
            if (event.origin !== window.location.origin) return
            if (!isOAuthCallbackResultMessage(event.data)) return

            resolved = true
            window.removeEventListener('message', handleMessage)
            if (event.data.type === 'oauth_callback_success') {
              completeSuccess(event.data.integrationName ?? integrationName, event.data.credentialId ?? undefined)
            } else {
              toast.error(event.data.message || 'OAuth failed')
              setSubmitting(false)
            }
          }
          window.addEventListener('message', handleMessage)

          // Fallback: if the popup closes without a result message, re-check the
          // credential list. A newly created credential means the connect actually
          // succeeded (message lost cross-origin); otherwise treat it as cancelled
          // and keep the dialog open for retry.
          const checkPopup = setInterval(() => {
            if (resolved) {
              clearInterval(checkPopup)
              return
            }
            if (!popup || popup.closed) {
              clearInterval(checkPopup)
              window.removeEventListener('message', handleMessage)
              resolved = true
              void refetchCredentials().then((fresh) => {
                const created = credentialsForIntegration(fresh, integrationName).find(
                  (c) => !knownCredentialIds.has(c.credential_id)
                )
                if (credentialsKnown && created) {
                  completeSuccess(integrationName, created.credential_id)
                } else {
                  setSubmitting(false)
                }
              })
            }
          }, 500)

          return
        }

        // Default: full page redirect (integrations page flow)
        window.location.href = result.authorization_url
      } else if (credentialType === 'api_key') {
        await credentialsAPI.createAPIKey({
          integration_name: selectedTool,
          auth_data: buildCredentialAuthData(),
          display_name: displayName || undefined,
          make_default: makeDefault,
        })
        track('credential_created', { integration_name: selectedTool, credential_type: 'api_key' })
        toast.success('Credential created')
        if (!onSuccess) {
          router.push(ROUTES.INTEGRATIONS_CREDENTIALS)
        }
        onSuccess?.()
        handleClose()
      } else if (credentialType === 'bearer_token') {
        await credentialsAPI.createBearer({
          integration_name: selectedTool,
          auth_data: buildCredentialAuthData(),
          display_name: displayName || undefined,
          make_default: makeDefault,
        })
        track('credential_created', { integration_name: selectedTool, credential_type: 'bearer_token' })
        toast.success('Credential created')
        if (!onSuccess) {
          router.push(ROUTES.INTEGRATIONS_CREDENTIALS)
        }
        onSuccess?.()
        handleClose()
      } else {
        const authData = buildCredentialAuthData()
        await credentialsAPI.createCustom({
          integration_name: selectedTool,
          auth_type: credentialType,
          auth_data: authData,
          display_name: displayName || undefined,
          make_default: makeDefault,
        })
        track('credential_created', { integration_name: selectedTool, credential_type: credentialType })
        toast.success('Credential created')
        if (!onSuccess) {
          router.push(ROUTES.INTEGRATIONS_CREDENTIALS)
        }
        onSuccess?.()
        handleClose()
      }
    } catch (error: any) {
      toast.error('Credential creation failed', { description: error?.message })
    } finally {
      setSubmitting(false)
    }
  }

  // Derived data
  const featuredTools = useMemo(() =>
    tools.filter(t => !isPublicTool(t.name) && (FEATURED_TOOL_NAMES.includes(t.name.toLowerCase()) || t.recommended)),
    [tools]
  )

  const filteredTools = useMemo(() => {
    const connectors = tools.filter(t => !isPublicTool(t.name))
    if (!searchQuery) return connectors
    const q = searchQuery.toLowerCase()
    return connectors.filter(t =>
      t.name.toLowerCase().includes(q) ||
      t.display_name.toLowerCase().includes(q) ||
      t.categories?.some(c => c.toLowerCase().includes(q))
    )
  }, [tools, searchQuery])

  const availableAuthTypes = selectedToolData?.auth_schemas?.map(schema => ({
    value: schema.auth_type,
    label: getAuthTypeLabel(schema.auth_type),
    description: schema.description,
    Icon: getAuthTypeIcon(schema.auth_type),
  })) || []

  // Roving tabindex for the auth-method radiogroup: the checked option is the
  // group's single tab stop (first option if none checked), and arrow keys
  // move focus AND selection per the WAI-ARIA radio-group contract.
  const authMethodTabStop = Math.max(
    0,
    availableAuthTypes.findIndex(t => t.value === credentialType)
  )

  const handleAuthMethodKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const count = availableAuthTypes.length
    if (count < 2) return
    let nextIndex: number
    switch (e.key) {
      case 'ArrowDown':
      case 'ArrowRight':
        nextIndex = (authMethodTabStop + 1) % count
        break
      case 'ArrowUp':
      case 'ArrowLeft':
        nextIndex = (authMethodTabStop - 1 + count) % count
        break
      case 'Home':
        nextIndex = 0
        break
      case 'End':
        nextIndex = count - 1
        break
      default:
        return
    }
    e.preventDefault()
    setCredentialType(availableAuthTypes[nextIndex].value)
    const radios = authMethodGroupRef.current?.querySelectorAll<HTMLElement>('[role="radio"]')
    radios?.[nextIndex]?.focus()
  }

  const isTestableAuthType = credentialType !== 'oauth2'
  // Figma configure step (oauth2 — no test/form footer actions): the
  // primary action is a single full-width Continue inside the scroll column; the
  // pinned Cancel/Save-anyway footer only exists for testable form auth types.
  const usesInlineContinue = credentialType === 'oauth2'
  const testFailed = isTestableAuthType && credentialTested && testResult !== null && !testResult.is_valid
  const alreadyVerified = credentialTested && testResult?.is_valid === true
  const primaryActionDisabled =
    testing ||
    submitting ||
    (credentialType === 'api_key' && !apiKey.trim()) ||
    (credentialType === 'bearer_token' && !bearerToken.trim()) ||
    getAuthValidationErrors().length > 0

  // Single-click flow: for testable auth types, verify the credential first and
  // create it only if the test passes. oauth2 have no test step.
  const handleFormSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (testing || submitting) return
    if (isTestableAuthType && !alreadyVerified) {
      const verified = await handleTestCredential({ silentSuccess: true })
      if (!verified) return
    }
    await handleSubmit()
  }

  return (
    <Dialog open={open} onOpenChange={handleClose}>
      {/* !-modified chrome overrides are required: .uf-dialog-surface/.uf-dialog-close are
          unlayered CSS and beat layered Tailwind utilities. Figma's light border is literal
          #FFFFFF (invisible); --panel-border is the approved stand-in. The modal surface
          stays on the opaque dialog token while inner panel fills keep their own tokens. */}
      <DialogContent className="flex flex-col max-w-[500px] max-h-[70dvh] sm:max-h-[75dvh] p-0 gap-0 overflow-hidden rounded-[15px]! border-(--panel-border)! bg-(--dialog-surface)! shadow-(--dialog-shadow)! [&_.uf-dialog-close]:top-[12.5px] [&_.uf-dialog-close]:right-[18px] [&_.uf-dialog-close]:h-5! [&_.uf-dialog-close]:w-5! [&_.uf-dialog-close_svg]:size-[17px]">
        <DialogTitle className="sr-only">Add credential</DialogTitle>
        <div className="flex-1 min-h-0 flex flex-col">
          <AnimatePresence mode="wait">
            {view === 'select' ? (
              <motion.div
                key="select"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0, x: -20 }}
                transition={{ duration: 0.2 }}
                className="flex flex-col flex-1 min-h-0"
              >
              {/* Header */}
              <div className="flex items-center justify-between px-[18px] py-2.5 border-b border-(--panel-border)">
                <div>
                  <h2 className="text-sm font-medium">Add credential</h2>
                  <p className="text-xs text-muted-foreground hidden sm:block">Connect a tool to your workspace</p>
                </div>
              </div>

              {/* Search */}
              <div className="px-[18px] py-2 border-b border-(--panel-border)">
                <div className="relative">
                  <Search size={14} strokeWidth={1.5} className="absolute left-2 top-1/2 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
                  <Input
                    ref={searchInputRef}
                    type="search"
                    name="credentialToolSearch"
                    autoComplete="off"
                    spellCheck={false}
                    aria-label="Search tools"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Search…"
                    className="pl-8 h-8 rounded-[8px] text-xs bg-fill-3 border-0"
                  />
                </div>
              </div>

              {/* Content */}
              <div className="flex-1 min-h-0 overflow-y-auto">
                <div className="px-[18px] py-3 space-y-3">
                  {/* Featured */}
                  {!searchQuery && featuredTools.length > 0 && (
                    <div>
                      <div className="flex items-center gap-1 mb-1">
                        <Star size={14} strokeWidth={1.5} className="text-(--status-warning-1)" />
                        <h3 className="text-xs font-medium text-muted-foreground">Popular</h3>
                      </div>
                      <div className="grid grid-cols-3 gap-1 sm:gap-1.5">
                        {featuredTools.slice(0, 6).map((tool) => (
                          <motion.button
                            key={tool.name}
                            onClick={() => handleSelectTool(tool)}
                            className="group flex flex-col items-center gap-0.5 sm:gap-1.5 p-1 sm:p-2 rounded-[10px] border border-(--node-row-border) bg-(--node-row-bg) hover:bg-(--panel-row-hover) hover:border-(--node-border) focus-visible:bg-(--panel-row-hover) focus-visible:border-(--node-border) transition-colors"
                            whileHover={{ y: -1 }}
                            whileTap={{ scale: 0.98 }}
                          >
                            <ToolLogo
                              toolName={tool.name}
                              logo={tool.logo}
                              alt={tool.display_name}
                              size="lg"
                              className="w-4! h-4! sm:w-6! sm:h-6!"
                            />
                            <span className="text-xs font-medium text-center line-clamp-1">{tool.display_name}</span>
                          </motion.button>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* All Tools */}
                  <div>
                    <h3 className="text-xs font-medium text-muted-foreground mb-0.5 sm:mb-1.5">
                      {searchQuery ? `"${searchQuery}"` : 'All'}
                    </h3>
                    {loading ? (
                      <div className="flex items-center justify-center py-3 sm:py-6">
                        <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin text-muted-foreground" />
                      </div>
                    ) : filteredTools.length === 0 ? (
                      <div className="text-center py-3 sm:py-6 text-muted-foreground text-xs">
                        No integrations found
                      </div>
                    ) : (
                      <div className="space-y-0">
                        {filteredTools.map((tool) => (
                          <motion.button
                            key={tool.name}
                            onClick={() => handleSelectTool(tool)}
                            className="group w-full flex items-center gap-1 sm:gap-2 p-0.5 sm:p-1.5 rounded-[8px] hover:bg-(--panel-row-hover) focus-visible:bg-(--panel-row-hover) transition-colors"
                            whileTap={{ scale: 0.995 }}
                          >
                            <ToolLogo
                              toolName={tool.name}
                              logo={tool.logo}
                              alt={tool.display_name}
                              size="md"
                              className="shrink-0 w-3.5! h-3.5! sm:w-5! sm:h-5!"
                            />
                            <div className="flex-1 min-w-0 text-left">
                              <div className="font-medium text-xs">{tool.display_name}</div>
                            </div>
                            <ChevronRight size={12} strokeWidth={1.5} className="text-muted-foreground/40 group-hover:text-muted-foreground transition-colors" />
                          </motion.button>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            </motion.div>
          ) : (
            <motion.form
              key="configure"
              onSubmit={handleFormSubmit}
              initial={{ opacity: 0, x: 20 }}
              animate={{ opacity: 1, x: 0 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.2 }}
              className="flex flex-col flex-1 min-h-0"
            >
              {/* Header — Back always returns to the tool-select step, including
                  the preselected flow (Figma omits it there, but hiding it made
                  the tool list unreachable; navigation wins over 1:1 fidelity). */}
              <div className="flex h-[45px] shrink-0 items-center gap-1.5 border-b border-(--panel-border) px-[18px]">
                <Button type="button" variant="ghost" size="icon" aria-label="Back" onClick={handleBack} className="-ml-1 h-5 w-5 [&_svg]:size-3.5">
                  <ArrowLeft size={14} strokeWidth={1.5} aria-hidden="true" />
                </Button>
                {/* Title Case per approved Figma spec — deliberate deviation from the sentence-case convention */}
                <h2 className="text-sm font-medium">New Integration</h2>
              </div>

              {loadingDetail ? (
                <div className="flex-1 flex items-center justify-center">
                  <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin text-muted-foreground" />
                </div>
              ) : (
                <div className="flex-1 min-h-0 overflow-y-auto">
                  <div className="px-7 pt-7 pb-6">
                  {/* Hero (add_credential_dialog_*): ModuleX + integration logo
                      circles joined by a dot matrix, then the connect title. */}
                  {selectedToolData && (
                    <div className="flex flex-col items-center text-center">
                      <div className="flex items-center gap-5">
                        <span className="flex h-[72px] w-[72px] items-center justify-center rounded-full border border-(--panel-border)">
                          <span className="flex h-[59px] w-[59px] items-center justify-center rounded-full border border-(--node-chip-border) bg-(--node-row-bg)">
                            {/* modulex-logo-light.svg = dark mark for light bg; modulex-logo.svg = white mark */}
                            {/* eslint-disable-next-line @next/next/no-img-element */}
                            <img src="/modulex-logo-light.svg" alt="ModuleX" className="h-6 w-6 dark:hidden" />
                            {/* eslint-disable-next-line @next/next/no-img-element */}
                            <img src="/modulex-logo.svg" alt="ModuleX" className="hidden h-6 w-6 dark:block" />
                          </span>
                        </span>
                        <span aria-hidden="true" className="grid grid-cols-4 gap-1 opacity-65">
                          {Array.from({ length: 12 }).map((_, i) => (
                            <span key={i} className="h-0.5 w-0.5 rounded-full bg-(--accent-blue)" />
                          ))}
                        </span>
                        <span className="flex h-[72px] w-[72px] items-center justify-center rounded-full border border-(--panel-border)">
                          <span className="flex h-[59px] w-[59px] items-center justify-center rounded-full border border-(--node-chip-border) bg-(--node-row-bg)">
                            <ToolLogo
                              toolName={selectedToolData.name}
                              logo={selectedToolData.logo}
                              alt={selectedToolData.display_name}
                              customSize={24}
                            />
                          </span>
                        </span>
                      </div>
                      <h3 className="mt-5 text-[18px] font-medium tracking-[-0.02em] text-foreground">
                        {orgName
                          ? `Connect ${orgName} to ${selectedToolData.display_name}`
                          : `Connect ${selectedToolData.display_name}`}
                      </h3>
                      <p className="mt-2.5 max-w-[310px] text-[12.5px] leading-[1.35] text-(--peek-muted)">
                        Choose how you&apos;d like to connect {selectedToolData.display_name} to {orgName || 'ModuleX'}.
                      </p>
                    </div>
                  )}
                  <div className="mt-8 space-y-3">
                    {/* Auth Type Selection — sampled options group: one bordered
                        container, divided radio rows with icon chips, OAuth
                        carries the RECOMMENDED pill. */}
                    {availableAuthTypes.length > 1 && (
                      <div
                        ref={authMethodGroupRef}
                        role="radiogroup"
                        aria-label="Auth method"
                        onKeyDown={handleAuthMethodKeyDown}
                        className="divide-y divide-(--node-row-border) overflow-hidden rounded-[11px] border border-(--node-border) bg-white dark:bg-(--bg-elevated)"
                      >
                        {availableAuthTypes.map(({ value, label, description, Icon }, index) => {
                          const active = credentialType === value
                          return (
                            <button
                              key={value}
                              type="button"
                              role="radio"
                              aria-checked={active}
                              tabIndex={index === authMethodTabStop ? 0 : -1}
                              onClick={() => setCredentialType(value)}
                              className="flex min-h-[80px] w-full items-center gap-3.5 px-[18px] py-3 text-left transition-colors hover:bg-(--panel-row-hover) focus-visible:bg-(--panel-row-hover)"
                            >
                              <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-[10px] border border-(--node-chip-border) bg-(--node-chip-bg) text-foreground shadow-[0_1px_1px_rgba(0,0,0,0.05)] dark:shadow-none">
                                {/* 20px glyph per approved Figma spec — supersedes the 14px workhorse icon rule on this surface */}
                                <Icon size={20} strokeWidth={1.5} />
                              </span>
                              <span className="min-w-0 flex-1">
                                <span className="flex flex-wrap items-center gap-1.5">
                                  <span className="text-[12.5px] font-medium text-foreground">{label}</span>
                                  {value === 'oauth2' && (
                                    <span className="inline-flex items-center rounded-[5px] bg-(--accent-blue-soft) px-1.5 py-0.5 text-[9px] font-medium uppercase tracking-wider text-(--accent-blue) dark:text-(--selected-badge-fg)">
                                      Recommended
                                    </span>
                                  )}
                                </span>
                                {description && (
                                  <span className="mt-1 hidden text-xs text-muted-foreground sm:block">
                                    {description}
                                  </span>
                                )}
                              </span>
                              <span
                                aria-hidden="true"
                                className={cn(
                                  'flex h-5 w-5 shrink-0 items-center justify-center rounded-full border transition-colors',
                                  active ? 'border-(--accent-blue)' : 'border-(--node-row-border)'
                                )}
                              >
                                {active && <span className="h-2.5 w-2.5 rounded-full bg-(--accent-blue)" />}
                              </span>
                            </button>
                          )
                        })}
                      </div>
                    )}

                    {/* OAuth2 */}
                    {credentialType === 'oauth2' && (
                      <div className="space-y-1 sm:space-y-2">
                        <RadioGroup value={oauthMethod} onValueChange={(v) => setOAuthMethod(v as OAuthMethod)} className="grid gap-0.5 sm:gap-1">
                          <label className={cn(
                            'flex items-center gap-1 sm:gap-2 p-1 sm:p-1.5 rounded-[10px] border cursor-pointer transition-colors',
                            oauthMethod === 'modulex' ? 'border-(--accent-blue) bg-(--accent-blue-soft)/40' : 'border-(--node-row-border) hover:bg-(--panel-row-hover)'
                          )}>
                            <RadioGroupItem value="modulex" className="h-2.5 w-2.5 sm:h-3 sm:w-3" />
                            <div className="flex-1">
                              <div className="font-medium text-xs flex items-center gap-1">
                                Workspace OAuth app
                              </div>
                              <div className="text-xs text-muted-foreground hidden sm:block">Configured by the installation owner</div>
                            </div>
                          </label>
                          <label className={cn(
                            'flex items-center gap-1 sm:gap-2 p-1 sm:p-1.5 rounded-[10px] border cursor-pointer transition-colors',
                            oauthMethod === 'custom' ? 'border-(--accent-blue) bg-(--accent-blue-soft)/40' : 'border-(--node-row-border) hover:bg-(--panel-row-hover)'
                          )}>
                            <RadioGroupItem value="custom" className="h-2.5 w-2.5 sm:h-3 sm:w-3" />
                            <div className="flex-1">
                              <div className="font-medium text-xs">Custom</div>
                              <div className="text-xs text-muted-foreground hidden sm:block">Use your own credentials</div>
                            </div>
                          </label>
                        </RadioGroup>

                        {oauthMethod === 'custom' && (
                          <motion.div
                            initial={{ opacity: 0, height: 0 }}
                            animate={{ opacity: 1, height: 'auto' }}
                            className="space-y-1 sm:space-y-2 pt-0.5 sm:pt-1"
                          >
                            <div className="space-y-0.5">
                              <Label htmlFor="credential-client-id" className="text-xs">
                                Client ID
                                <span className="text-destructive" aria-hidden="true">*</span>
                              </Label>
                              <Input
                                id="credential-client-id"
                                value={clientId}
                                onChange={(e) => handleFieldChange('client_id', e.target.value, setClientId)}
                                onBlur={() => markTouched('client_id')}
                                required
                                autoComplete="off"
                                aria-invalid={isFieldInvalid('client_id') || undefined}
                                aria-describedby={isFieldInvalid('client_id') ? 'credential-client-id-error' : undefined}
                                placeholder="Client ID"
                                className={cn('h-5 sm:h-7 text-xs', isFieldInvalid('client_id') && 'border-destructive')}
                              />
                              {isFieldInvalid('client_id') && (
                                <p id="credential-client-id-error" className="text-xs text-destructive flex items-center gap-0.5">
                                  <XCircle size={14} strokeWidth={1.5} aria-hidden="true" />
                                  {validationStates.client_id?.message}
                                </p>
                              )}
                            </div>
                            <div className="space-y-0.5">
                              <Label htmlFor="credential-client-secret" className="text-xs">
                                Client secret
                                <span className="text-destructive" aria-hidden="true">*</span>
                              </Label>
                              <Input
                                id="credential-client-secret"
                                type="password"
                                value={clientSecret}
                                onChange={(e) => handleFieldChange('client_secret', e.target.value, setClientSecret)}
                                onBlur={() => markTouched('client_secret')}
                                required
                                autoComplete="new-password"
                                aria-invalid={isFieldInvalid('client_secret') || undefined}
                                aria-describedby={isFieldInvalid('client_secret') ? 'credential-client-secret-error' : undefined}
                                placeholder="Client secret"
                                className={cn('ph-no-capture h-5 sm:h-7 text-xs', isFieldInvalid('client_secret') && 'border-destructive')}
                              />
                              {isFieldInvalid('client_secret') && (
                                <p id="credential-client-secret-error" className="text-xs text-destructive flex items-center gap-0.5">
                                  <XCircle size={14} strokeWidth={1.5} aria-hidden="true" />
                                  {validationStates.client_secret?.message}
                                </p>
                              )}
                            </div>
                            <div className="space-y-0.5">
                              <Label htmlFor="credential-oauth-scope" className="text-xs">Scope <span className="text-muted-foreground">(optional)</span></Label>
                              <Input
                                id="credential-oauth-scope"
                                value={scope}
                                onChange={(e) => setScope(e.target.value)}
                                placeholder="Scope"
                                className="h-5 sm:h-7 text-xs"
                              />
                            </div>
                          </motion.div>
                        )}

                        {/* Per-user setup EnvVars (only_for_custom === false, e.g. merchant_id).
                            Rendered for both workspace and custom apps — needed regardless of OAuth app. */}
                        {(() => {
                          const currentSchema = getCurrentAuthSchema()
                          const fields = currentSchema ? getFieldsFromSchema(currentSchema) : []
                          const envFields = fields.filter(f => f.only_for_custom === false)
                          if (envFields.length === 0) return null

                          return (
                            <div className="space-y-1 sm:space-y-2">
                              {envFields.map((field) => {
                                const fieldLabel = field.display_name || field.label || field.name
                                const isRequired = field.required !== false

                                return (
                                  <div key={field.name} className="space-y-0.5">
                                    <Label htmlFor={`oauth-env-${field.name}`} className="text-xs">
                                      {fieldLabel}
                                      {isRequired ? (
                                        <span className="text-destructive" aria-hidden="true">*</span>
                                      ) : (
                                        <span className="text-muted-foreground ml-1">(optional)</span>
                                      )}
                                    </Label>
                                    <Input
                                      id={`oauth-env-${field.name}`}
                                      type={field.sensitive ? 'password' : 'text'}
                                      value={customFieldValues[field.name] || ''}
                                      onChange={(e) => setCustomFieldValues(prev => ({ ...prev, [field.name]: e.target.value }))}
                                      required={isRequired}
                                      autoComplete="off"
                                      placeholder={field.sample_format || field.placeholder || fieldLabel}
                                      className="h-5 sm:h-7 text-xs"
                                    />
                                    {field.description && (
                                      <p className="text-xs text-muted-foreground hidden sm:block">{field.description}</p>
                                    )}
                                  </div>
                                )
                              })}
                            </div>
                          )
                        })()}
                      </div>
                    )}

                    {/* API Key */}
                    {credentialType === 'api_key' && (
                      <div className="space-y-0.5 sm:space-y-1">
                        <div className="flex items-center justify-between">
                          <Label htmlFor="credential-api-key" className="text-xs">
                            API Key
                            <span className="text-destructive" aria-hidden="true">*</span>
                          </Label>
                          <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            onClick={() => handlePaste(setApiKey, 'api_key')}
                            className="h-3.5 sm:h-5 text-xs gap-0.5 px-0.5 sm:px-1.5"
                          >
                            <Clipboard size={14} strokeWidth={1.5} aria-hidden="true" />
                            Paste
                          </Button>
                        </div>
                        <div className="relative">
                          <Input
                            id="credential-api-key"
                            type={showPassword ? 'text' : 'password'}
                            value={apiKey}
                            onChange={(e) => handleFieldChange('api_key', e.target.value, setApiKey)}
                            onBlur={() => markTouched('api_key')}
                            required
                            autoComplete="new-password"
                            aria-invalid={isFieldInvalid('api_key') || undefined}
                            aria-describedby={isFieldInvalid('api_key') ? 'credential-api-key-error' : undefined}
                            placeholder="sk-…"
                            className={cn('ph-no-capture h-5 sm:h-7 pr-5 sm:pr-7 font-mono text-xs', isFieldInvalid('api_key') && 'border-destructive')}
                          />
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon"
                            aria-label={showPassword ? 'Hide API key' : 'Show API key'}
                            aria-pressed={showPassword}
                            onClick={() => setShowPassword(!showPassword)}
                            className="absolute right-0 top-1/2 -translate-y-1/2 h-4 w-4 sm:h-6 sm:w-6"
                          >
                            {showPassword ? <EyeOff size={14} strokeWidth={1.5} aria-hidden="true" /> : <Eye size={14} strokeWidth={1.5} aria-hidden="true" />}
                          </Button>
                        </div>
                        {validationStates.api_key?.status === 'valid' && (
                          <p className={cn('text-xs flex items-center gap-0.5', statusTextClass.success)}>
                            <CheckCircle2 size={14} strokeWidth={1.5} />
                            {validationStates.api_key.message}
                          </p>
                        )}
                        {isFieldInvalid('api_key') && (
                          <p id="credential-api-key-error" className="text-xs text-destructive flex items-center gap-0.5">
                            <XCircle size={14} strokeWidth={1.5} aria-hidden="true" />
                            {validationStates.api_key?.message}
                          </p>
                        )}
                      </div>
                    )}

                    {/* Extra fields for API Key auth (e.g. project_id, base_url) */}
                    {credentialType === 'api_key' && (() => {
                      const currentSchema = getCurrentAuthSchema()
                      const fields = currentSchema ? getFieldsFromSchema(currentSchema) : []
                      const extraFields = fields.filter(f => !isSecretField(f, 'api_key'))
                      if (extraFields.length === 0) return null

                      return (
                        <div className="space-y-1 sm:space-y-2">
                          {extraFields.map((field) => {
                            const fieldLabel = field.display_name || field.label || field.name
                            const isRequired = field.required !== false

                            return (
                              <div key={field.name} className="space-y-0.5">
                                <Label htmlFor={`credential-field-${field.name}`} className="text-xs">
                                  {fieldLabel}
                                  {isRequired ? (
                                    <span className="text-destructive" aria-hidden="true">*</span>
                                  ) : (
                                    <span className="text-muted-foreground ml-1">(optional)</span>
                                  )}
                                </Label>
                                <Input
                                  id={`credential-field-${field.name}`}
                                  type="text"
                                  value={customFieldValues[field.name] || ''}
                                  onChange={(e) => setCustomFieldValues(prev => ({ ...prev, [field.name]: e.target.value }))}
                                  required={isRequired}
                                  autoComplete="off"
                                  placeholder={field.sample_format || field.placeholder || fieldLabel}
                                  className="h-5 sm:h-7 text-xs"
                                />
                                {field.description && (
                                  <p className="text-xs text-muted-foreground hidden sm:block">{field.description}</p>
                                )}
                              </div>
                            )
                          })}
                        </div>
                      )
                    })()}

                    {/* Bearer Token */}
                    {credentialType === 'bearer_token' && (
                      <div className="space-y-0.5 sm:space-y-1">
                        <div className="flex items-center justify-between">
                          <Label htmlFor="credential-bearer-token" className="text-xs">
                            Bearer token
                            <span className="text-destructive" aria-hidden="true">*</span>
                          </Label>
                          <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            onClick={() => handlePaste(setBearerToken, 'bearer_token')}
                            className="h-3.5 sm:h-5 text-xs gap-0.5 px-0.5 sm:px-1.5"
                          >
                            <Clipboard size={14} strokeWidth={1.5} aria-hidden="true" />
                            Paste
                          </Button>
                        </div>
                        <div className="relative">
                          <Input
                            id="credential-bearer-token"
                            type={showPassword ? 'text' : 'password'}
                            value={bearerToken}
                            onChange={(e) => handleFieldChange('bearer_token', e.target.value, setBearerToken)}
                            onBlur={() => markTouched('bearer_token')}
                            required
                            autoComplete="new-password"
                            aria-invalid={isFieldInvalid('bearer_token') || undefined}
                            aria-describedby={isFieldInvalid('bearer_token') ? 'credential-bearer-token-error' : undefined}
                            placeholder="xoxb-…"
                            className={cn('ph-no-capture h-5 sm:h-7 pr-5 sm:pr-7 font-mono text-xs', isFieldInvalid('bearer_token') && 'border-destructive')}
                          />
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon"
                            aria-label={showPassword ? 'Hide bearer token' : 'Show bearer token'}
                            aria-pressed={showPassword}
                            onClick={() => setShowPassword(!showPassword)}
                            className="absolute right-0 top-1/2 -translate-y-1/2 h-5 w-5 sm:h-6 sm:w-6"
                          >
                            {showPassword ? <EyeOff size={14} strokeWidth={1.5} aria-hidden="true" /> : <Eye size={14} strokeWidth={1.5} aria-hidden="true" />}
                          </Button>
                        </div>
                        {validationStates.bearer_token?.status === 'valid' && (
                          <p className={cn('text-xs flex items-center gap-0.5', statusTextClass.success)}>
                            <CheckCircle2 size={14} strokeWidth={1.5} />
                            {validationStates.bearer_token.message}
                          </p>
                        )}
                        {isFieldInvalid('bearer_token') && (
                          <p id="credential-bearer-token-error" className="text-xs text-destructive flex items-center gap-0.5">
                            <XCircle size={14} strokeWidth={1.5} aria-hidden="true" />
                            {validationStates.bearer_token?.message}
                          </p>
                        )}
                      </div>
                    )}

                    {/* Extra fields for Bearer Token auth */}
                    {credentialType === 'bearer_token' && (() => {
                      const currentSchema = getCurrentAuthSchema()
                      const fields = currentSchema ? getFieldsFromSchema(currentSchema) : []
                      const extraFields = fields.filter(f => !isSecretField(f, 'bearer_token'))
                      if (extraFields.length === 0) return null

                      return (
                        <div className="space-y-1 sm:space-y-2">
                          {extraFields.map((field) => {
                            const fieldLabel = field.display_name || field.label || field.name
                            const isRequired = field.required !== false

                            return (
                              <div key={field.name} className="space-y-0.5">
                                <Label htmlFor={`credential-field-${field.name}`} className="text-xs">
                                  {fieldLabel}
                                  {isRequired ? (
                                    <span className="text-destructive" aria-hidden="true">*</span>
                                  ) : (
                                    <span className="text-muted-foreground ml-1">(optional)</span>
                                  )}
                                </Label>
                                <Input
                                  id={`credential-field-${field.name}`}
                                  type="text"
                                  value={customFieldValues[field.name] || ''}
                                  onChange={(e) => setCustomFieldValues(prev => ({ ...prev, [field.name]: e.target.value }))}
                                  required={isRequired}
                                  autoComplete="off"
                                  placeholder={field.sample_format || field.placeholder || fieldLabel}
                                  className="h-5 sm:h-7 text-xs"
                                />
                                {field.description && (
                                  <p className="text-xs text-muted-foreground hidden sm:block">{field.description}</p>
                                )}
                              </div>
                            )
                          })}
                        </div>
                      )
                    })()}

                    {/* Custom Fields */}
                    {!isStandardAuthType(credentialType) && credentialType && (() => {
                      const currentSchema = getCurrentAuthSchema()
                      const fields = currentSchema ? getFieldsFromSchema(currentSchema) : []
                      if (fields.length === 0) return null

                      return (
                        <div className="space-y-1 sm:space-y-2">
                          {fields.map((field) => {
                            const fieldLabel = field.display_name || field.label || field.name
                            const isRequired = field.required !== false
                            const isPassword = field.sensitive || field.type === 'password'

                            // Special handling for headers field - show key-value editor
                            if (field.name === 'headers') {
                              return (
                                <div key={field.name} className="space-y-1 sm:space-y-1.5">
                                  <div className="flex items-center justify-between">
                                    <Label className="text-xs">
                                      {fieldLabel}
                                      {isRequired ? (
                                        <span className="text-destructive" aria-hidden="true">*</span>
                                      ) : (
                                        <span className="text-muted-foreground ml-1">(optional)</span>
                                      )}
                                    </Label>
                                    <Button
                                      type="button"
                                      variant="ghost"
                                      size="sm"
                                      onClick={addHeaderEntry}
                                      className="h-4 sm:h-5 text-xs gap-0.5 px-1 sm:px-1.5"
                                    >
                                      <Plus size={14} strokeWidth={2} aria-hidden="true" />
                                      Add header
                                    </Button>
                                  </div>
                                  {field.description && (
                                    <p className="text-xs text-muted-foreground">{field.description}</p>
                                  )}
                                  <div className="space-y-1">
                                    {headersEntries.length === 0 ? (
                                      <div className="text-[11px] text-muted-foreground text-center py-2 sm:py-3 border border-dashed border-(--node-row-border) rounded-[8px]">
                                        No headers added yet
                                      </div>
                                    ) : (
                                      headersEntries.map((entry) => (
                                        <div key={entry.id} className="flex items-center gap-1 sm:gap-1.5">
                                          <Input
                                            value={entry.key}
                                            onChange={(e) => updateHeaderEntry(entry.id, 'key', e.target.value)}
                                            aria-label="Header name"
                                            placeholder="Header name"
                                            className="h-5 sm:h-7 text-xs flex-1"
                                          />
                                          <Input
                                            value={entry.value}
                                            onChange={(e) => updateHeaderEntry(entry.id, 'value', e.target.value)}
                                            aria-label="Header value"
                                            autoComplete="off"
                                            placeholder="Value"
                                            className="ph-no-capture h-5 sm:h-7 text-xs flex-1"
                                          />
                                          <Button
                                            type="button"
                                            variant="ghost"
                                            size="icon"
                                            aria-label="Remove header"
                                            onClick={() => removeHeaderEntry(entry.id)}
                                            className="h-5 w-5 sm:h-6 sm:w-6 shrink-0 text-muted-foreground hover:text-destructive"
                                          >
                                            <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                                          </Button>
                                        </div>
                                      ))
                                    )}
                                  </div>
                                </div>
                              )
                            }

                            return (
                              <div key={field.name} className="space-y-0.5">
                                <Label htmlFor={`credential-field-${field.name}`} className="text-xs">
                                  {fieldLabel}
                                  {isRequired ? (
                                    <span className="text-destructive" aria-hidden="true">*</span>
                                  ) : (
                                    <span className="text-muted-foreground ml-1">(optional)</span>
                                  )}
                                </Label>
                                <Input
                                  id={`credential-field-${field.name}`}
                                  type={isPassword && !showPassword ? 'password' : 'text'}
                                  value={customFieldValues[field.name] || ''}
                                  onChange={(e) => setCustomFieldValues(prev => ({ ...prev, [field.name]: e.target.value }))}
                                  required={isRequired}
                                  autoComplete={isPassword ? 'new-password' : 'off'}
                                  placeholder={field.sample_format || field.placeholder || fieldLabel}
                                  className={cn('h-5 sm:h-7 text-xs', isPassword && 'ph-no-capture')}
                                />
                                {field.description && (
                                  <p className="text-xs text-muted-foreground hidden sm:block">{field.description}</p>
                                )}
                              </div>
                            )
                          })}
                        </div>
                      )
                    })()}

                    {/* Display Name */}
                    <div className="space-y-0.5 pt-1.5 sm:pt-2.5 border-t border-(--panel-border)">
                      <Label htmlFor="credential-display-name" className="text-xs">Name <span className="text-muted-foreground">(optional)</span></Label>
                      <Input
                        id="credential-display-name"
                        value={displayName}
                        onChange={(e) => setDisplayName(e.target.value)}
                        placeholder={selectedToolData?.display_name || 'Credential'}
                        className="h-5 sm:h-7 text-xs"
                      />
                    </div>

                    {/* Make Default - hidden for MCP servers */}
                    {selectedTool !== 'mcp_server' && (
                      <label className="flex items-center gap-1 cursor-pointer">
                        <Checkbox
                          checked={makeDefault}
                          onCheckedChange={(checked) => setMakeDefault(checked as boolean)}
                          className="h-2.5 w-2.5 sm:h-3 sm:w-3"
                        />
                        <div>
                          <span className="text-xs font-medium">Default</span>
                          <span className="text-xs text-muted-foreground ml-0.5 sm:ml-1 hidden sm:inline">for {selectedToolData?.display_name}</span>
                        </div>
                      </label>
                    )}

                    {/* Test Result */}
                    {testResult && (
                      <motion.div
                        role="status"
                        aria-live="polite"
                        initial={{ opacity: 0, y: -4 }}
                        animate={{ opacity: 1, y: 0 }}
                        className={cn(
                          'p-1.5 sm:p-2 rounded-[10px] flex items-center gap-1 sm:gap-1.5',
                          testResult.is_valid ? statusBadgeClass.success : statusBadgeClass.error
                        )}
                      >
                        {testResult.is_valid ? <CheckCircle2 size={14} strokeWidth={1.5} className="shrink-0" aria-hidden="true" /> : <XCircle size={14} strokeWidth={1.5} className="shrink-0" aria-hidden="true" />}
                        <div className="flex-1 min-w-0">
                          <span className="text-xs font-medium">{testResult.is_valid ? 'OK' : 'Fail'}</span>
                          <span className="text-xs opacity-80 ml-0.5 sm:ml-1 hidden sm:inline">{testResult.message}</span>
                        </div>
                      </motion.div>
                    )}

                    {/* External Links */}
                    {(selectedToolData?.docs_url || selectedToolData?.app_url) && (
                      <div className="flex items-center gap-1.5 sm:gap-2 text-xs text-muted-foreground">
                        {selectedToolData.docs_url && (
                          <a href={selectedToolData.docs_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-0.5 hover:text-foreground focus-visible:text-foreground transition-colors">
                            <ExternalLink size={14} strokeWidth={1.5} aria-hidden="true" />
                            Docs
                          </a>
                        )}
                        {selectedToolData.app_url && (
                          <a href={selectedToolData.app_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-0.5 hover:text-foreground focus-visible:text-foreground transition-colors">
                            <ExternalLink size={14} strokeWidth={1.5} aria-hidden="true" />
                            Console
                          </a>
                        )}
                      </div>
                    )}
                  </div>

                  {/* Figma configure step: full-width Continue lives inside the
                      scroll column; disabled state is the standard primary
                      opacity treatment, not the mock's flat gray. */}
                  {usesInlineContinue && (
                    <Button
                      type="submit"
                      disabled={primaryActionDisabled}
                      className="mt-[18px] h-9 w-full rounded-[8px] text-xs font-medium"
                    >
                      {submitting ? (
                        <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" />
                      ) : (
                        'Continue'
                      )}
                    </Button>
                  )}
                  </div>
                </div>
              )}

              {/* Pinned footer — form/test steps only; the Figma configure step
                  (oauth2) uses the inline Continue and closes via Esc/X. */}
              {!usesInlineContinue && (
                <div className="flex shrink-0 items-center justify-end gap-1.5 border-t border-(--panel-border) bg-fill-3 px-[18px] py-2.5">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={handleClose}
                    className="h-7 rounded-[7px] text-xs px-2.5"
                  >
                    Cancel
                  </Button>
                  {testFailed && (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={handleSubmit}
                      disabled={submitting || testing}
                      className="h-7 rounded-[7px] text-xs px-2.5"
                    >
                      {submitting ? <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" /> : 'Save anyway'}
                    </Button>
                  )}
                  <Button
                    type="submit"
                    size="sm"
                    disabled={primaryActionDisabled}
                    className="h-7 rounded-[7px] text-xs px-2.5"
                  >
                    {testing || submitting ? (
                      <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" />
                    ) : testFailed ? (
                      'Try again'
                    ) : (
                      'Create'
                    )}
                  </Button>
                </div>
              )}
            </motion.form>
          )}
          </AnimatePresence>
        </div>
      </DialogContent>
    </Dialog>
  )
}
