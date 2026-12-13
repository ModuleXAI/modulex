// Modified for the self-hosted version of ModuleX.
'use client'

import { ExternalLinkItems } from '@/components/external-link-items'
import { HelpDialog } from '@/components/help/help-dialog'
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger
} from '@/components/ui/dropdown-menu'
import { resetAnalytics, track } from '@/lib/analytics'
import { useSettingsDialogStore, type SettingsTab } from '@/stores/settings-dialog-store'
import { useLocalSession, useUser } from '@/lib/auth/local-user'
import {
  ChevronsUpDown,
  CircleHelp,
  Link2,
  LogOut,
  Settings,
  UsersRound
} from 'lucide-react'
import React, { useMemo, useState } from 'react'

/** Rail-bottom avatar menu; the rail bell continues to own notifications. */
export function RailAvatarMenu() {
  const { user, isLoaded } = useUser()
  const { signOut } = useLocalSession()
  const openSettings = useSettingsDialogStore(state => state.openSettings)

  const profile = useMemo(() => {
    const name =
      user?.fullName ||
      `${user?.firstName || ''} ${user?.lastName || ''}`.trim() ||
      user?.username ||
      'User'
    const email = user?.primaryEmailAddress?.emailAddress || ''
    const avatarUrl = user?.imageUrl || null
    return { name, email, avatarUrl }
  }, [user])

  const getInitials = (name: string, email: string | undefined) => {
    if (name && name !== 'User') {
      const names = name.split(' ')
      if (names.length > 1) {
        return `${names[0][0]}${names[names.length - 1][0]}`.toUpperCase()
      }
      return name.substring(0, 2).toUpperCase()
    }
    if (email) {
      return email.split('@')[0].substring(0, 2).toUpperCase()
    }
    return 'U'
  }

  const handleLogout = async () => {
    track('user_signed_out')
    resetAnalytics()
    // Hard navigation after sign-out: clerk-js needs a fresh document to
    // reinitialize its prebuilt UI cleanly (see the Clerk v7 mount race).
    await signOut(() => {
      if (typeof window !== 'undefined') {
        localStorage.removeItem('modulex_selected_organization')
        localStorage.clear()
      }
      document.cookie = 'selected_organization_id=; expires=Thu, 01 Jan 1970 00:00:00 UTC; path=/;'
      window.location.href = '/'
    })
  }

  const [menuOpen, setMenuOpen] = useState(false)
  const [linksDialogOpen, setLinksDialogOpen] = useState(false)
  const [helpDialogOpen, setHelpDialogOpen] = useState(false)
  const linksTimeoutRef = React.useRef<NodeJS.Timeout | undefined>(undefined)

  const handleLinksEnter = () => {
    if (linksTimeoutRef.current) clearTimeout(linksTimeoutRef.current)
    setLinksDialogOpen(true)
  }
  const handleLinksLeave = () => {
    if (linksTimeoutRef.current) clearTimeout(linksTimeoutRef.current)
    linksTimeoutRef.current = setTimeout(() => setLinksDialogOpen(false), 300)
  }
  React.useEffect(() => {
    return () => {
      if (linksTimeoutRef.current) clearTimeout(linksTimeoutRef.current)
    }
  }, [])

  const openSettingsFromMenu = (tab: SettingsTab = 'general') => {
    setMenuOpen(false)
    requestAnimationFrame(() => openSettings(tab))
  }

  if (!isLoaded) return null

  return (
    <>
      <HelpDialog open={helpDialogOpen} onOpenChange={setHelpDialogOpen} />

      <DropdownMenu
        open={menuOpen}
        onOpenChange={open => {
          setMenuOpen(open)
          if (open) {
            track('profile_footer_opened')
          } else {
            setLinksDialogOpen(false)
          }
        }}
      >
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            aria-label="Open user menu"
            className="rounded-full focus:outline-none focus-visible:shadow-focus"
          >
            <Avatar size="lg" className="cursor-pointer rounded-full">
              {profile.avatarUrl ? (
                <AvatarImage src={profile.avatarUrl} alt={profile.name} />
              ) : null}
              <AvatarFallback className="rounded-full">
                {getInitials(profile.name, profile.email)}
              </AvatarFallback>
            </Avatar>
          </button>
        </DropdownMenuTrigger>
        {/* Reference Navigation avatar dropdown: opens ABOVE the trigger,
            left-aligned to it (side top / align start / 8px gap), so the
            menu extends up-and-right from the rail-bottom avatar.
            alignOffset 27 sets the left edge comfortably clear of the
            wrapper's boundary line (QA 2026-07-18, walked up 6 → 13 → 20 → 27). */}
        <DropdownMenuContent
          className="user-footer-popover"
          side="top"
          align="start"
          sideOffset={8}
          alignOffset={27}
        >
          {/* Reference user-menu header (Navigation.tsx): 32px round avatar +
              a two-line truncating identity block — name (sm, tier-1) over
              email (xs, tier-2) — at the reference's 16px effective inset
              (6px popover pad + 10px row pad). */}
          <DropdownMenuLabel className="flex items-center gap-x-2 px-2.5 py-2 font-normal">
            <Avatar size="lg" className="rounded-full">
              {profile.avatarUrl ? (
                <AvatarImage src={profile.avatarUrl} alt={profile.name} />
              ) : null}
              <AvatarFallback className="rounded-full">
                {getInitials(profile.name, profile.email)}
              </AvatarFallback>
            </Avatar>
            <div className="flex min-w-0 flex-col overflow-hidden">
              <span className="truncate text-sm text-(--text-primary)">{profile.name}</span>
              <span className="truncate text-xs text-(--text-secondary)">
                {profile.email || 'No email'}
              </span>
            </div>
          </DropdownMenuLabel>
          {/* Reference: 1px fill-secondary separator directly below the header */}
          <DropdownMenuSeparator className="user-footer-menu-divider" />
          <DropdownMenuGroup>
            <DropdownMenu open={linksDialogOpen} modal={false}>
              <DropdownMenuTrigger asChild>
                <DropdownMenuItem
                  onSelect={e => e.preventDefault()}
                  onMouseEnter={handleLinksEnter}
                  onMouseLeave={handleLinksLeave}
                  className="user-footer-menu-item"
                >
                  <Link2 size={14} strokeWidth={1.5} aria-hidden />
                  <span className="user-footer-menu-label">Links</span>
                  <ChevronsUpDown
                    size={12}
                    strokeWidth={1.5}
                    aria-hidden
                    className="ml-auto rotate-90 text-(--text-muted)"
                  />
                </DropdownMenuItem>
              </DropdownMenuTrigger>
              <DropdownMenuContent
                side="right"
                align="start"
                sideOffset={8}
                onMouseEnter={handleLinksEnter}
                onMouseLeave={handleLinksLeave}
                className="user-footer-popover"
              >
                <ExternalLinkItems />
              </DropdownMenuContent>
            </DropdownMenu>
            <DropdownMenuItem
              onSelect={e => {
                e.preventDefault()
                openSettingsFromMenu('team')
              }}
              className="user-footer-menu-item"
            >
              <UsersRound size={14} strokeWidth={1.5} aria-hidden />
              <span className="user-footer-menu-label">Team</span>
            </DropdownMenuItem>
            <DropdownMenuItem
              onSelect={e => {
                e.preventDefault()
                openSettingsFromMenu()
              }}
              className="user-footer-menu-item"
            >
              <Settings size={14} strokeWidth={1.5} aria-hidden />
              <span className="user-footer-menu-label">Settings</span>
            </DropdownMenuItem>
          </DropdownMenuGroup>
          <DropdownMenuSeparator className="user-footer-menu-divider" />
          <DropdownMenuGroup>
            <DropdownMenuItem
              onSelect={e => {
                e.preventDefault()
                setMenuOpen(false)
                track('help_support_opened')
                setHelpDialogOpen(true)
              }}
              className="user-footer-menu-item"
            >
              <CircleHelp size={14} strokeWidth={1.5} aria-hidden />
              <span className="user-footer-menu-label">Help &amp; Support</span>
            </DropdownMenuItem>
            <DropdownMenuItem onClick={handleLogout} className="user-footer-menu-item">
              <LogOut size={14} strokeWidth={1.5} aria-hidden />
              <span className="user-footer-menu-label">Sign out</span>
            </DropdownMenuItem>
          </DropdownMenuGroup>
        </DropdownMenuContent>
      </DropdownMenu>
    </>
  )
}
