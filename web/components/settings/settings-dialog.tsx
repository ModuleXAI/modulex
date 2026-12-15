// Modified for the self-hosted version of ModuleX.
'use client'

import { GeneralSettings } from '@/components/settings/general-settings'
import {
  SETTINGS_DIALOG_LAYOUT,
  SETTINGS_TAB_ITEMS,
  visibleSettingsTabs,
} from '@/components/settings/settings-config'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { cn } from '@/lib/utils'
import { track } from '@/lib/analytics'
import { useUser } from '@/lib/auth/local-user'
import { usePrefetchApiKeys } from '@/hooks/use-api-keys-query'
import { prefetchMcpServers } from '@/hooks/use-mcp-publishing-query'
import {
  type SettingsTab,
  useSettingsDialogStore,
} from '@/stores/settings-dialog-store'
import {
  ChevronRight,
  KeyRound,
  Loader2,
  ServerCog,
  Settings,
  Settings2,
  UsersRound,
  type LucideIcon,
} from 'lucide-react'
import dynamic from 'next/dynamic'
import { type CSSProperties, useEffect } from 'react'

function SettingsTabLoading() {
  return (
    <div
      role="status"
      className="flex min-h-40 flex-1 items-center justify-center text-(--text-secondary)"
    >
      <Loader2 size={16} strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden />
      <span className="sr-only">Loading settings…</span>
    </div>
  )
}

// Import thunks hoisted so the open-wave can warm the CHUNKS the same way the
// prefetches warm the data: webpack memoizes each module promise, so by the
// time a tab is first activated its dynamic() resolves instantly instead of
// flashing the SettingsTabLoading fallback for the download+parse.
const loadTeamSettings = () => import('@/components/settings/team-settings-content')
const loadApiKeys = () => import('@/components/api-keys/api-keys-dialog')
const loadMcpSettings = () => import('@/components/mcp/mcp-settings-content')

const TeamSettingsContent = dynamic(
  () => loadTeamSettings().then(module => module.TeamSettingsContent),
  { loading: SettingsTabLoading }
)

const ApiKeysContent = dynamic(
  () => loadApiKeys().then(module => module.ApiKeysContent),
  { loading: SettingsTabLoading }
)

const McpSettingsContent = dynamic(
  () => loadMcpSettings().then(module => module.McpSettingsContent),
  { loading: SettingsTabLoading }
)

const TAB_ICONS: Record<SettingsTab, LucideIcon> = {
  general: Settings2,
  team: UsersRound,
  'api-keys': KeyRound,
  'modulex-mcp': ServerCog,
}

export function SettingsDialog() {
  const isOpen = useSettingsDialogStore(state => state.isOpen)
  const { user } = useUser()
  const isAdmin = user?.role === 'INSTANCE_ADMIN'
  const tabs = visibleSettingsTabs(user?.role)
  const requestedTab = useSettingsDialogStore(state => state.activeTab)
  const activeTab = !isAdmin && requestedTab === 'team' ? 'general' : requestedTab
  const closeSettings = useSettingsDialogStore(state => state.closeSettings)
  const setActiveTab = useSettingsDialogStore(state => state.setActiveTab)
  const setControllerMounted = useSettingsDialogStore(state => state.setControllerMounted)

  useEffect(() => {
    setControllerMounted(true)
    return () => setControllerMounted(false)
  }, [setControllerMounted])

  useEffect(() => {
    if (isOpen && activeTab === 'api-keys') track('api_keys_opened')
  }, [activeTab, isOpen])

  // Open-wave: warm every data tab AND its lazy chunk the moment the dialog
  // opens, so switching tabs renders from cache with background revalidation
  // instead of a spinner. Chunks first — parse overlaps the data fetches.
  // Each prefetch respects its staleTime (no duplicate fetches when already
  // warm) and is best-effort; the MCP warm self-gates on admin/owner.
  const prefetchApiKeys = usePrefetchApiKeys()
  useEffect(() => {
    if (!isOpen) return
    if (isAdmin) void loadTeamSettings()
    void loadApiKeys()
    void loadMcpSettings()
    prefetchApiKeys()
    prefetchMcpServers()
  }, [isOpen, isAdmin, prefetchApiKeys])

  const activeItem =
    SETTINGS_TAB_ITEMS.find(item => item.value === activeTab) ?? SETTINGS_TAB_ITEMS[0]

  const selectTab = (tab: SettingsTab) => {
    setActiveTab(tab)
  }

  const layoutStyle = {
    flexDirection: 'row',
    '--settings-dialog-width': `${SETTINGS_DIALOG_LAYOUT.width}px`,
    '--settings-dialog-height': `${SETTINGS_DIALOG_LAYOUT.height}px`,
    '--settings-navigation-width': `${SETTINGS_DIALOG_LAYOUT.navigationWidth}px`,
  } as CSSProperties

  return (
    <Dialog open={isOpen} onOpenChange={open => (open ? undefined : closeSettings())}>
      <DialogContent
        style={layoutStyle}
        className="flex h-[min(var(--settings-dialog-height),calc(100dvh-1.5rem))] max-w-[var(--settings-dialog-width)] gap-0 overflow-hidden overscroll-contain p-0"
      >
        <DialogTitle className="sr-only">Settings</DialogTitle>
        <DialogDescription className="sr-only">
          Manage your profile, theme, privacy, organization members, API keys, and MCP publishing.
        </DialogDescription>
        <aside className="hidden w-[var(--settings-navigation-width)] shrink-0 flex-col border-r border-fill-2 bg-(--bg-surface) md:flex">
          <div className="flex h-16 shrink-0 items-center gap-2 px-4">
            <Settings size={16} strokeWidth={1.5} aria-hidden />
            <h2 className="text-sm font-medium text-(--text-primary)">Settings</h2>
          </div>
          <nav aria-label="Settings" className="flex flex-col gap-1 p-2">
            {tabs.map(item => {
              const Icon = TAB_ICONS[item.value]
              const active = activeTab === item.value
              return (
                <button
                  key={item.value}
                  type="button"
                  onClick={() => selectTab(item.value)}
                  aria-current={active ? 'page' : undefined}
                  className={cn(
                    'flex h-8 w-full items-center gap-2.5 rounded-md px-2.5 text-left text-sm text-(--text-secondary) transition-colors hover:bg-fill-2 hover:text-(--text-primary) focus:outline-none focus-visible:shadow-focus',
                    active && 'bg-fill-1 font-medium text-(--text-primary)'
                  )}
                >
                  <Icon size={16} strokeWidth={1.5} aria-hidden />
                  <span>{item.label}</span>
                </button>
              )
            })}
          </nav>
        </aside>

        <main className="flex min-w-0 flex-1 flex-col">
          <header className="flex h-16 shrink-0 items-center px-4 pr-12">
            <div className="w-full md:hidden">
              <Select
                value={activeTab}
                onValueChange={value => selectTab(value as SettingsTab)}
              >
                <SelectTrigger aria-label="Settings section" className="h-8 w-full max-w-56">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    {tabs.map(item => (
                      <SelectItem key={item.value} value={item.value}>
                        {item.label}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            </div>
            <nav
              aria-label="Settings breadcrumb"
              className="hidden min-w-0 items-center gap-2 text-sm md:flex"
            >
              <span className="shrink-0 text-(--text-secondary)">Settings</span>
              <ChevronRight size={12} strokeWidth={1.5} className="shrink-0 text-(--text-secondary)" aria-hidden />
              <h2 className="truncate font-medium text-(--text-primary)">
                {activeItem.label}
              </h2>
            </nav>
          </header>

          <div className="flex min-h-0 flex-1 flex-col overflow-hidden p-4 pt-0">
            {activeTab === 'general' ? (
              <div className="flex min-h-0 flex-1 overflow-y-auto overscroll-contain">
                <GeneralSettings />
              </div>
            ) : null}
            {activeTab === 'team' ? <TeamSettingsContent /> : null}
            {activeTab === 'api-keys' ? (
              <div className="flex min-h-0 flex-1">
                <ApiKeysContent active={isOpen} />
              </div>
            ) : null}
            {activeTab === 'modulex-mcp' ? (
              <div className="flex min-h-0 flex-1">
                <McpSettingsContent active={isOpen && activeTab === 'modulex-mcp'} />
              </div>
            ) : null}
          </div>
        </main>
      </DialogContent>
    </Dialog>
  )
}
