// Modified for ModuleX Community.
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

/**
 * Switching provider re-seeds only the provider-derived defaults (aud policy,
 * algorithms) and never overwrites text the admin already typed — the issuer and
 * JWKS URI are theirs, not ours.
 */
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
        ? `${preset.label} tokens carry an audience — enter the value your tokens use`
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

/**
 * The verifier's coordinates. `jwks_uri` is never derived from the issuer — each
 * IdP publishes keys at a different shape, so the field shows a provider-specific
 * placeholder for the admin to confirm.
 */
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
        id={`${idPrefix}-issuer`}
        label="Issuer"
        required
        error={errors.issuer}
        hint="The `iss` claim on your end-users' tokens. Must be https."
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

      <Field
        id={`${idPrefix}-jwks`}
        label={state.provider === 'local' ? 'Public key URI' : 'JWKS URI'}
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

      <Field
        id={`${idPrefix}-audience`}
        label="Audience"
        required={preset.audienceRequired}
        optional={!preset.audienceRequired}
        error={errors.audience}
        hint={
          preset.audienceRequired
            ? 'The `aud` claim your tokens carry.'
            : 'Clerk omits `aud` on access tokens — leave empty unless you set one.'
        }
      >
        {field => (
          <Input
            {...field}
            value={state.audience}
            onChange={event => set('audience', event.target.value)}
            className="font-mono"
            autoComplete="off"
            spellCheck={false}
            disabled={disabled}
          />
        )}
      </Field>

      <Field
        id={`${idPrefix}-aud-policy`}
        label="Audience policy"
        hint={AUD_POLICY_HINTS[state.aud_policy]}
      >
        {field => (
          <Select
            value={state.aud_policy}
            onValueChange={value => set('aud_policy', value as AudPolicy)}
            disabled={disabled || state.provider === 'local'}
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

      <fieldset className="space-y-1.5" disabled={disabled || state.provider === 'local'}>
        <legend className="px-1 text-xs font-medium text-foreground">
          Algorithms
          <span className="text-destructive" aria-hidden="true">
            {' '}
            *
          </span>
        </legend>
        <div className="flex flex-col gap-2 pt-1">
          {(state.provider === 'local' ? preset.algorithms : VERIFIER_ALGORITHMS).map(algorithm => {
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
    </div>
  )
}
