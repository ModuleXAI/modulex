// Modified for the self-hosted version of ModuleX.
'use client'

import * as React from 'react'

import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Field } from '@/components/projects/field'
import { CopyButton } from '@/components/projects/copy-button'
import {
  AUD_POLICY_HINTS,
  AUD_POLICY_LABELS,
  LEEWAY_DEFAULT_SECONDS,
  LEEWAY_MAX_SECONDS,
  LEEWAY_MIN_SECONDS,
  VERIFIER_ALGORITHMS,
  VERIFIER_PRESETS,
  VERIFIER_PROVIDERS,
  validateHttpsUrl,
} from '@/lib/projects/verifier-presets'
import type {
  AudPolicy,
  ProjectVerifier,
  VerifierAlgorithm,
  VerifierProvider,
} from '@/types/projects'

export interface VerifierFormState {
  provider: VerifierProvider
  issuer: string
  jwks_uri: string
  audience: string
  aud_policy: AudPolicy
  algorithms: VerifierAlgorithm[]
  leeway_seconds: string
}

export interface VerifierFieldErrors {
  issuer?: string | null
  jwks_uri?: string | null
  audience?: string | null
  algorithms?: string | null
  leeway_seconds?: string | null
}

export function initialVerifierState(provider: VerifierProvider = 'local'): VerifierFormState {
  const preset = VERIFIER_PRESETS[provider]
  return {
    provider,
    issuer: provider === 'local' ? 'https://localhost' : '',
    jwks_uri: '',
    audience: '',
    aud_policy: preset.audPolicy,
    algorithms: preset.algorithms,
    leeway_seconds: String(LEEWAY_DEFAULT_SECONDS),
  }
}

export function verifierStateFromRecord(verifier: ProjectVerifier): VerifierFormState {
  return {
    provider: verifier.provider,
    issuer: verifier.issuer,
    jwks_uri: verifier.jwks_uri,
    audience: verifier.audience ?? '',
    aud_policy: verifier.aud_policy,
    algorithms: verifier.algorithms?.length ? verifier.algorithms : ['RS256'],
    leeway_seconds: String(verifier.leeway_seconds ?? LEEWAY_DEFAULT_SECONDS),
  }
}

// Public key URIs must stay separate from remote key locations.
export function applyProviderPreset(
  state: VerifierFormState,
  provider: VerifierProvider
): VerifierFormState {
  const preset = VERIFIER_PRESETS[provider]
  if (state.provider !== provider && (state.provider === 'local' || provider === 'local')) {
    return { ...initialVerifierState(provider), audience: state.audience }
  }
  return { ...state, provider, aud_policy: preset.audPolicy, algorithms: preset.algorithms }
}

export function validateVerifier(state: VerifierFormState): VerifierFieldErrors {
  const preset = VERIFIER_PRESETS[state.provider]
  const leeway = Number(state.leeway_seconds)

  return {
    issuer: validateHttpsUrl(state.issuer, 'Issuer'),
    jwks_uri: state.provider === 'local'
      ? (/^data:application\/jwk\+json;base64,[A-Za-z0-9+/]+=*$/.test(state.jwks_uri.trim())
        ? null : 'Enter a public key URI generated for this project')
      : validateHttpsUrl(state.jwks_uri, 'JWKS URI'),
    audience:
      preset.audienceRequired && !state.audience.trim()
        ? 'Enter the audience your app uses for this project'
        : null,
    algorithms: state.algorithms.length === 0 ? 'Select at least one algorithm' : null,
    leeway_seconds:
      state.leeway_seconds.trim() === '' ||
      Number.isNaN(leeway) ||
      leeway < LEEWAY_MIN_SECONDS ||
      leeway > LEEWAY_MAX_SECONDS
        ? `Enter a value between ${LEEWAY_MIN_SECONDS} and ${LEEWAY_MAX_SECONDS}`
        : null,
  }
}

export function hasVerifierErrors(errors: VerifierFieldErrors): boolean {
  return Object.values(errors).some(Boolean)
}

// A fresh private directory per project. No form values are included in a shell command.
const createKeyCommand = [
  'signer="$(mktemp -d "$HOME/modulex-signer.XXXXXXXX")" &&',
  'py/.venv/bin/python deploy/project_key.py init "$signer/issuer.pem" &&',
  'echo "Signing key saved in $signer"',
].join('\n')

function LocalKeyHelp() {
  return (
    <details className="space-y-2 px-1 text-xs text-(--text-secondary)">
      <summary className="cursor-pointer font-medium text-foreground">
        How to create a local public key
      </summary>
      <p>For a native installation, run this in a private terminal from the repository root.</p>
      <div className="flex items-start gap-1 rounded-lg bg-fill-3 p-2">
        <pre className="min-w-0 flex-1 overflow-x-auto py-1 text-xs">{createKeyCommand}</pre>
        <CopyButton value={createKeyCommand} label="key creation command" />
      </div>
      <p>
        Copy the line starting with <code>data:</code> into Public key URI. Keep the signing key
        in your app’s backend. See <code>docs/projects.md</code> for Docker and token examples.
      </p>
    </details>
  )
}

export function VerifierFields({
  state,
  onChange,
  errors,
  disabled,
  /** The provider is chosen once, at creation, and is fixed afterwards. */
  providerLocked = false,
  idPrefix = 'verifier',
}: {
  state: VerifierFormState
  onChange: (next: VerifierFormState) => void
  errors: VerifierFieldErrors
  disabled?: boolean
  providerLocked?: boolean
  idPrefix?: string
}) {
  const preset = VERIFIER_PRESETS[state.provider]
  const set = <K extends keyof VerifierFormState>(key: K, value: VerifierFormState[K]) =>
    onChange({ ...state, [key]: value })

  const local = state.provider === 'local'
  const advanced = React.useRef<HTMLDetailsElement>(null)
  React.useEffect(() => {
    if (advanced.current && (errors.issuer || errors.leeway_seconds || errors.algorithms)) {
      advanced.current.open = true
    }
  }, [errors])
  const toggleAlgorithm = (algorithm: VerifierAlgorithm, checked: boolean) => {
    const next = checked
      ? [...state.algorithms, algorithm]
      : state.algorithms.filter(item => item !== algorithm)
    set('algorithms', next)
  }

  return (
    <div className="space-y-4">
      <Field id={`${idPrefix}-provider`} label="Provider" required>
        {field => (
          <Select
            value={state.provider}
            onValueChange={value =>
              onChange(applyProviderPreset(state, value as VerifierProvider))
            }
            disabled={disabled || providerLocked}
          >
            <SelectTrigger id={field.id} aria-describedby={field['aria-describedby']}>
              <SelectValue placeholder="Select provider" />
            </SelectTrigger>
            <SelectContent>
              {VERIFIER_PROVIDERS.map(provider => (
                <SelectItem key={provider} value={provider}>
                  {VERIFIER_PRESETS[provider].label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
      </Field>

      <Field
        id={`${idPrefix}-jwks`}
        label={local ? 'Public key URI' : 'JWKS URI'}
        required
        error={errors.jwks_uri}
        hint={preset.jwksHint}
      >
        {field => (
          <Input
            {...field}
            value={state.jwks_uri}
            onChange={event => set('jwks_uri', event.target.value)}
            placeholder={preset.jwksPlaceholder}
            className="font-mono"
            autoComplete="off"
            spellCheck={false}
            disabled={disabled}
          />
        )}
      </Field>

      {local && <LocalKeyHelp />}

      <Field
        id={`${idPrefix}-audience`}
        label="Audience"
        required={preset.audienceRequired}
        optional={!preset.audienceRequired}
        error={errors.audience}
        hint={
          local
            ? 'Choose a unique name for this project, such as support-api. Use the same value when issuing tokens.'
            : preset.audienceRequired
              ? 'Enter the audience from the token’s aud claim.'
              : 'Leave empty unless your Clerk tokens include an audience.'
        }
      >
        {field => (
          <Input
            {...field}
            value={state.audience}
            placeholder={local ? 'support-api' : undefined}
            onChange={event => set('audience', event.target.value)}
            className="font-mono"
            autoComplete="off"
            spellCheck={false}
            disabled={disabled}
          />
        )}
      </Field>

      {local && (
        <p className="px-1 text-xs text-(--text-secondary)">
          This installation verifies ES256 signatures locally and requires a matching audience.
        </p>
      )}

      <details
        className="space-y-4"
        key={state.provider}
        ref={advanced}
        open={!local}
      >
        <summary className="cursor-pointer text-xs font-medium text-foreground">
          {local ? 'Issuer and clock settings' : 'Token validation settings'}
        </summary>
        <Field
          id={`${idPrefix}-issuer`}
          label="Issuer"
          required
          error={errors.issuer}
          hint={local
            ? 'Match the issuer in the signed token. The default is a local identifier and requires no network request.'
            : 'The HTTPS issuer from the token’s iss claim.'}
        >
          {field => (
            <Input
              {...field}
              value={state.issuer}
              onChange={event => set('issuer', event.target.value)}
              placeholder={preset.issuerPlaceholder}
              className="font-mono"
              autoComplete="off"
              spellCheck={false}
              disabled={disabled}
            />
          )}
        </Field>

        {!local && (
          <>
            <Field
              id={`${idPrefix}-aud-policy`}
              label="Audience policy"
              hint={AUD_POLICY_HINTS[state.aud_policy]}
            >
              {field => (
                <Select
                  value={state.aud_policy}
                  onValueChange={value => set('aud_policy', value as AudPolicy)}
                  disabled={disabled}
                >
                  <SelectTrigger id={field.id} aria-describedby={field['aria-describedby']}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {(Object.keys(AUD_POLICY_LABELS) as AudPolicy[]).map(policy => (
                      <SelectItem key={policy} value={policy}>
                        {AUD_POLICY_LABELS[policy]}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </Field>

            <fieldset className="space-y-1.5" disabled={disabled}>
              <legend className="px-1 text-xs font-medium text-foreground">
                Algorithms
                <span className="text-destructive" aria-hidden="true">
                  {' '}
                  *
                </span>
              </legend>
              <div className="flex flex-col gap-2 pt-1">
                {VERIFIER_ALGORITHMS.map(algorithm => {
                  const checkboxId = `${idPrefix}-alg-${algorithm}`
                  return (
                    <div key={algorithm} className="flex items-center gap-2 px-1">
                      <Checkbox
                        id={checkboxId}
                        checked={state.algorithms.includes(algorithm)}
                        onCheckedChange={checked => toggleAlgorithm(algorithm, checked === true)}
                      />
                      <Label htmlFor={checkboxId} className="px-0 font-mono">
                        {algorithm}
                      </Label>
                    </div>
                  )
                })}
              </div>
              {errors.algorithms && (
                <p className="px-1 text-xs text-destructive">{errors.algorithms}</p>
              )}
            </fieldset>
          </>
        )}

        <Field
          id={`${idPrefix}-leeway`}
          label="Clock leeway"
          error={errors.leeway_seconds}
          hint={`Seconds of clock skew tolerated on expiry checks (${LEEWAY_MIN_SECONDS}–${LEEWAY_MAX_SECONDS}).`}
        >
          {field => (
            <Input
              {...field}
              type="number"
              inputMode="numeric"
              min={LEEWAY_MIN_SECONDS}
              max={LEEWAY_MAX_SECONDS}
              value={state.leeway_seconds}
              onChange={event => set('leeway_seconds', event.target.value)}
              className="w-32 font-mono"
              disabled={disabled}
            />
          )}
        </Field>
      </details>
    </div>
  )
}
