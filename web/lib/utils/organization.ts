/**
 * Centralized organization selection.
 * Single source of truth for reading AND writing the selected organization on
 * the client. Storage shape: the 'modulex_selected_organization' localStorage
 * key holds a JSON object with { id, slug, name, role? } fields; the
 * 'current-organization-id' key mirrors the id, and the 'selected_organization_id'
 * cookie carries the id to the backend (X-Organization-ID).
 */
import { deleteCookie, setCookie } from '@/lib/utils/cookies'

const STORAGE_KEY = 'modulex_selected_organization'
const CURRENT_ORG_ID_KEY = 'current-organization-id'
const ORG_COOKIE = 'selected_organization_id'
const ORG_CHANGED_EVENT = 'organization-changed'

export interface SelectableOrganization {
  id: string
  slug: string
  name: string
  role?: string | null
  domain?: string | null
  joined_at?: string | null
  is_default?: boolean | null
}

/** Persist the selected org to localStorage (both keys). Does not set the cookie or broadcast. */
export function storeSelectedOrganization(org: SelectableOrganization): void {
  if (typeof window === 'undefined') return
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(org))
    window.localStorage.setItem(CURRENT_ORG_ID_KEY, org.id)
  } catch {}
}

/** Clear the selected org from localStorage (both keys) and drop the cookie. */
export function clearSelectedOrganization(): void {
  if (typeof window === 'undefined') return
  try {
    window.localStorage.removeItem(STORAGE_KEY)
    window.localStorage.removeItem(CURRENT_ORG_ID_KEY)
  } catch {}
  try {
    deleteCookie(ORG_COOKIE)
  } catch {}
}

/**
 * Switch the active organization: persist it (localStorage + cookie) and notify
 * org-scoped consumers via the `organization-changed` event. The caller
 * navigates afterwards. Mirrors what OrganizationSwitcher does on manual
 * selection, so a newly joined org appears in the switcher without a refresh.
 */
export function switchToOrganization(org: SelectableOrganization): void {
  if (typeof window === 'undefined') return
  storeSelectedOrganization(org)
  try {
    setCookie(ORG_COOKIE, org.id)
  } catch {}
  try {
    window.dispatchEvent(new CustomEvent(ORG_CHANGED_EVENT, { detail: org.id }))
  } catch {}
}

export function getSelectedOrganizationId(): string | null {
  if (typeof window === 'undefined') return null
  try {
    const raw = localStorage.getItem('modulex_selected_organization')
    if (!raw) return null
    const parsed = JSON.parse(raw) as { id?: string }
    return parsed.id ?? null
  } catch {
    return null
  }
}

export function getSelectedOrganizationSlug(): string | null {
  if (typeof window === 'undefined') return null
  try {
    const raw = localStorage.getItem('modulex_selected_organization')
    if (!raw) return null
    const parsed = JSON.parse(raw) as { slug?: string }
    return parsed.slug ?? null
  } catch {
    return null
  }
}

export type OrganizationRole = 'owner' | 'admin'

export function getSelectedOrganizationRole(): OrganizationRole | null {
  if (typeof window === 'undefined') return null
  try {
    const raw = localStorage.getItem('modulex_selected_organization')
    if (!raw) return null
    // role is a backend passthrough of unknown casing (stored via JSON.stringify(org)),
    // so normalize like every other role reader (use-organization-role, organization-switcher).
    const parsed = JSON.parse(raw) as { role?: string }
    const role = parsed.role?.toLowerCase()
    return role === 'owner' || role === 'admin' ? role : null
  } catch {
    return null
  }
}

/** Org-level writes (settings, visibility, composer default) require admin or owner. */
export function isOrgAdminOrOwner(role: OrganizationRole | null = getSelectedOrganizationRole()): boolean {
  return role === 'admin' || role === 'owner'
}
