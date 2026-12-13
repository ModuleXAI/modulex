// Modified for ModuleX Community.
import type {
  AudPolicy,
  VerifierAlgorithm,
  VerifierProvider,
} from '@/types/projects'

/**
 * Per-provider defaults for the auth verifier the project validates its external
 * users' JWTs against.
 *
 * The `jwks_uri` is a PLACEHOLDER, never a derivation: each IdP publishes keys
 * at a different shape (Firebase serves x509 certs from a Google URL, Supabase
 * uses /auth/v1/...), and guessing it wrong produces a project that rejects
 * every token. The admin confirms the real value.
 */
export interface VerifierPreset {
  label: string
  issuerPlaceholder: string
  jwksPlaceholder: string
  audPolicy: AudPolicy
  algorithms: VerifierAlgorithm[]
  /** Clerk omits `aud` on access tokens, so audience is genuinely optional there. */
  audienceRequired: boolean
  /** Shown under the JWKS field — what to look for in that provider's console. */
  jwksHint: string
}

export const VERIFIER_PRESETS: Record<VerifierProvider, VerifierPreset> = {
  local: {
    label: 'Local public key',
    issuerPlaceholder: 'https://localhost',
    jwksPlaceholder: 'data:application/jwk+json;base64,…',
    audPolicy: 'required',
    algorithms: ['ES256'],
    audienceRequired: true,
    jwksHint: 'Paste the public URI from deploy/project_key.py. Keep the private key with the app that issues tokens.',
  },
  clerk: {
    label: 'Clerk',
    issuerPlaceholder: 'https://your-app.clerk.accounts.dev',
    jwksPlaceholder: 'https://your-app.clerk.accounts.dev/.well-known/jwks.json',
    // Clerk omits `aud` on access tokens — `required` would reject every token.
    audPolicy: 'enforce_if_present',
    algorithms: ['RS256'],
    audienceRequired: false,
    jwksHint: 'Clerk publishes JWKS under your Frontend API domain.',
  },
  firebase: {
    label: 'Firebase',
    issuerPlaceholder: 'https://securetoken.google.com/your-firebase-project',
    jwksPlaceholder:
      'https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com',
    audPolicy: 'required',
    algorithms: ['RS256'],
    audienceRequired: true,
    jwksHint: 'Firebase serves x509 certs from a Google-hosted URL, not from your project domain.',
  },
  auth0: {
    label: 'Auth0',
    issuerPlaceholder: 'https://your-tenant.us.auth0.com/',
    jwksPlaceholder: 'https://your-tenant.us.auth0.com/.well-known/jwks.json',
    audPolicy: 'required',
    algorithms: ['RS256'],
    audienceRequired: true,
    jwksHint: 'Auth0 publishes JWKS at your tenant domain.',
  },
  supabase: {
    label: 'Supabase',
    issuerPlaceholder: 'https://your-project.supabase.co/auth/v1',
    jwksPlaceholder: 'https://your-project.supabase.co/auth/v1/.well-known/jwks.json',
    audPolicy: 'required',
    // Supabase projects are usually ES256.
    algorithms: ['ES256'],
    audienceRequired: true,
    jwksHint: 'Supabase serves JWKS under /auth/v1, not at the domain root.',
  },
}

export const VERIFIER_PROVIDERS = Object.keys(VERIFIER_PRESETS) as VerifierProvider[]

export const VERIFIER_ALGORITHMS: VerifierAlgorithm[] = ['RS256', 'ES256']

export const AUD_POLICY_LABELS: Record<AudPolicy, string> = {
  required: 'Required',
  enforce_if_present: 'Enforce if present',
}

export const AUD_POLICY_HINTS: Record<AudPolicy, string> = {
  required: 'Tokens without an `aud` claim are rejected.',
  enforce_if_present: 'Tokens without an `aud` claim are accepted; a present `aud` must match.',
}

export const LEEWAY_MIN_SECONDS = 0
export const LEEWAY_MAX_SECONDS = 300
export const LEEWAY_DEFAULT_SECONDS = 60

/** Both issuer and jwks_uri must be https — the API rejects anything else. */
export function validateHttpsUrl(value: string, label: string): string | null {
  const trimmed = value.trim()
  if (!trimmed) return `${label} is required`
  let url: URL
  try {
    url = new URL(trimmed)
  } catch {
    return `${label} must be a valid URL`
  }
  if (url.protocol !== 'https:') return `${label} must start with https://`
  return null
}
