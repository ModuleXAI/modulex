import {
  BarChart3,
  Boxes,
  Database,
  Folder,
  LayoutGrid,
  MessageSquare,
  Workflow,
  type LucideIcon
} from 'lucide-react'
import { ROUTES } from '@/lib/routes'

export type RailVisibility = 'all' | 'adminOrOwner' | 'ownerOnly'

export interface RailItem {
  key: string
  label: string
  icon: LucideIcon
  route: string
  visibility: RailVisibility
}

/* The 68px nav rail's items (approved mapping): Workflows→Canvas,
   Assistant→Chat, Integrations→Tools, Knowledge→KB
   (rail keeps the short form; panel/page headers say "Knowledge" — owner
   request 2026-07-18, supersedes the Memory label), Analytics→Stats.
   Projects returned 2026-07-31 with the admin console (it was removed while the
   surface was unbuilt). Credentials/Billing/Logs have no rail item: credentials
   live inside the Tools surface (?view=credentials); Logs lives in the Stats
   panel; Billing is reached via the credit ring and the avatar menu. */
/**
 * Three groups separated by divider pills — build surfaces · resources ·
 * platform (owner ruling 2026-08-03, supersedes the earlier
 * workspaces · toolkit · admin split). Routes and gates unchanged.
 */
export const RAIL_GROUPS: RailItem[][] = [
  [
    { key: 'canvas', label: 'Canvas', icon: Workflow, route: ROUTES.CANVAS, visibility: 'all' },
    { key: 'chat', label: 'Chat', icon: MessageSquare, route: '/', visibility: 'all' }
  ],
  [
    { key: 'memory', label: 'KB', icon: Database, route: ROUTES.KNOWLEDGE, visibility: 'adminOrOwner' },
    { key: 'files', label: 'Files', icon: Folder, route: ROUTES.FILES, visibility: 'adminOrOwner' },
    { key: 'projects', label: 'Projects', icon: Boxes, route: ROUTES.PROJECTS, visibility: 'adminOrOwner' }
  ],
  [
    { key: 'tools', label: 'Tools', icon: LayoutGrid, route: ROUTES.INTEGRATIONS, visibility: 'adminOrOwner' },
    { key: 'stats', label: 'Stats', icon: BarChart3, route: ROUTES.ANALYTICS, visibility: 'adminOrOwner' }
  ]
]

type StoredOrganization = {
  id: string
  slug: string
  name: string
  role?: string | null
}

const STORAGE_KEY = 'modulex_selected_organization'

export function loadStoredOrganization(): StoredOrganization | null {
  if (typeof window === 'undefined') return null
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY)
    if (!raw) return null
    return JSON.parse(raw) as StoredOrganization
  } catch {
    return null
  }
}

function isAdminOrOwner(role?: string | null) {
  const r = (role || '').toLowerCase()
  return r === 'admin' || r === 'owner'
}

export function canSee(
  visibility: RailVisibility,
  role: string | null | undefined,
  hasSlug: boolean
) {
  if (visibility === 'all') return true
  if (!hasSlug) return false
  if (visibility === 'ownerOnly') return (role || '').toLowerCase() === 'owner'
  return isAdminOrOwner(role)
}

/** Active matching. Stats also owns /logs (Logs row lives in its panel). */
export function isRailItemActive(item: RailItem, pathname: string): boolean {
  if (item.key === 'canvas') return pathname.startsWith(ROUTES.CANVAS)
  if (item.key === 'chat') return pathname === '/' || pathname.startsWith('/chat')
  const section = pathname.split('/')[1] || ''
  switch (item.key) {
    case 'tools':
      return section === 'integrations'
    case 'memory':
      return section === 'knowledge'
    case 'files':
      return section === 'files'
    case 'projects':
      return section === 'projects'
    case 'stats':
      return section === 'analytics' || section === 'logs'
    default:
      return false
  }
}
