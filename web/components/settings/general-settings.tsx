// Modified for the self-hosted version of ModuleX.
'use client'

import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar'
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group'
import { Separator } from '@/components/ui/separator'
import { Skeleton } from '@/components/ui/skeleton'
import { track } from '@/lib/analytics'
import { cn } from '@/lib/utils'
import { APPEARANCE_THEMES, type AppearanceTheme } from '@/components/settings/settings-config'
import { useUser } from '@/lib/auth/local-user'
import { Check, Laptop } from 'lucide-react'
import Image from 'next/image'
import { useTheme } from 'next-themes'

const THEME_PREVIEW_OPTIONS = [
  { value: 'light', preview: '/light.svg' },
  { value: 'dark', preview: '/dark.svg' },
  { value: 'midnight', preview: '/midnight.svg' },
] as const satisfies readonly { value: AppearanceTheme; preview: string }[]

function getInitials(name: string, email: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean)
  if (words.length > 1) return `${words[0][0]}${words.at(-1)?.[0] ?? ''}`.toUpperCase()
  if (words.length === 1 && name !== 'User') return words[0].slice(0, 2).toUpperCase()
  return email.slice(0, 2).toUpperCase() || 'U'
}

export function GeneralSettings() {
  const { user, isLoaded: isUserLoaded } = useUser()
  const { theme, setTheme } = useTheme()
  const profileName =
    user?.fullName ||
    [user?.firstName, user?.lastName].filter(Boolean).join(' ') ||
    user?.username ||
    'User'
  const profileEmail = user?.primaryEmailAddress?.emailAddress || 'No email address'
  const systemTheme = APPEARANCE_THEMES.find(option => option.value === 'system')

  const selectTheme = (value: string) => {
    const nextTheme = value as AppearanceTheme
    setTheme(nextTheme)
    track('theme_changed', { theme: nextTheme })
  }

  return (
    <section
      data-settings-panel="general"
      className="flex min-h-0 flex-1 flex-col gap-3 pb-1"
    >
      <section aria-labelledby="general-profile-heading" className="flex flex-col gap-2">
        <h3
          id="general-profile-heading"
          className="text-sm font-medium text-(--text-primary)"
        >
          Profile
        </h3>

        {isUserLoaded ? (
          <div className="relative flex min-h-14 items-center gap-3 rounded-lg bg-card px-3 py-2 before:inside-border before:border-fill-3">
            <Avatar size="lg">
              {user?.imageUrl ? (
                <AvatarImage src={user.imageUrl} alt={profileName} />
              ) : null}
              <AvatarFallback>{getInitials(profileName, profileEmail)}</AvatarFallback>
            </Avatar>
            <div className="flex min-w-0 flex-col gap-0.5">
              <span className="truncate text-sm font-medium text-(--text-primary)">
                {profileName}
              </span>
              <span className="truncate text-xs text-(--text-secondary)">
                {profileEmail}
              </span>
            </div>
          </div>
        ) : (
          <div
            className="relative flex min-h-14 items-center gap-3 rounded-lg bg-card px-3 py-2 before:inside-border before:border-fill-3"
            aria-hidden
          >
            <Skeleton className="size-8 rounded-lg" />
            <div className="flex flex-1 flex-col gap-2">
              <Skeleton className="h-3 w-32" />
              <Skeleton className="h-3 w-48 max-w-full" />
            </div>
          </div>
        )}
      </section>

      <Separator className="bg-fill-2" />

      <section aria-labelledby="general-theme-heading">
        <RadioGroup
          value={theme}
          onValueChange={selectTheme}
          aria-labelledby="general-theme-heading"
          className="flex flex-col gap-2"
        >
          <div className="flex min-h-8 items-center justify-between gap-3">
            <h3
              id="general-theme-heading"
              className="text-sm font-medium text-(--text-primary)"
            >
              Theme
            </h3>

            {systemTheme ? (
              <label
                htmlFor="settings-theme-system"
                data-theme-option="system"
                className={cn(
                  // has-[:focus-visible] (not focus-within): a mouse click also
                  // focuses the radio, and the ring next to the hairline read
                  // as a second border line.
                  'relative flex min-h-11 md:h-8 md:min-h-8 cursor-pointer touch-manipulation items-center gap-2 rounded-md bg-fill-3 px-2.5 text-xs text-(--text-secondary) before:inside-border before:border-fill-3 transition-colors hover:bg-fill-2 hover:text-(--text-primary) has-[:focus-visible]:shadow-focus',
                  theme === 'system' && 'bg-fill-1 font-medium text-(--text-primary)'
                )}
              >
                <Laptop size={14} strokeWidth={1.5} aria-hidden />
                <span>{systemTheme.label}</span>
                <RadioGroupItem
                  id="settings-theme-system"
                  value="system"
                  aria-label={systemTheme.label}
                  className="sr-only"
                />
                <Check
                  size={14}
                  strokeWidth={2}
                  aria-hidden
                  className={cn(
                    'shrink-0 text-(--text-primary) transition-opacity',
                    theme === 'system' ? 'opacity-100' : 'opacity-0'
                  )}
                />
              </label>
            ) : null}
          </div>

          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
            {THEME_PREVIEW_OPTIONS.map(({ value, preview }) => {
              const option = APPEARANCE_THEMES.find(themeOption => themeOption.value === value)
              if (!option) return null

              return (
                <label
                  key={option.value}
                  htmlFor={`settings-theme-${option.value}`}
                  data-theme-option={option.value}
                  className={cn(
                    // Selection rides the fill ladder (bg-fill-1) + the neutral
                    // check — the border-strong hairline shift read too heavy,
                    // and focus-within's ring doubled the border on click.
                    'relative flex cursor-pointer flex-col gap-1.5 rounded-lg bg-card p-1.5 before:inside-border before:border-fill-3 transition-colors hover:bg-fill-2 hover:before:border-fill-2 has-[:focus-visible]:shadow-focus',
                    theme === option.value &&
                      'bg-fill-1 before:border-fill-1 hover:bg-fill-1 hover:before:border-fill-1'
                  )}
                >
                  <span className="relative overflow-hidden rounded-md bg-fill-3 before:inside-border before:border-fill-2">
                    <Image
                      src={preview}
                      alt=""
                      width={460}
                      height={254}
                      className="block aspect-[230/127] h-auto w-full"
                    />
                  </span>
                  <span className="flex min-w-0 items-center gap-2 px-1 pb-0.5">
                    <span className="min-w-0 flex-1 truncate text-sm font-medium text-(--text-primary)">
                      {option.label}
                    </span>
                    <RadioGroupItem
                      id={`settings-theme-${option.value}`}
                      value={option.value}
                      aria-label={option.label}
                      className="sr-only"
                    />
                    <Check
                      size={14}
                      strokeWidth={2}
                      aria-hidden
                      className={cn(
                        'shrink-0 text-(--text-primary) transition-opacity',
                        theme === option.value ? 'opacity-100' : 'opacity-0'
                      )}
                    />
                  </span>
                </label>
              )
            })}
          </div>
        </RadioGroup>
      </section>

      <Separator className="bg-fill-2" />

      <section aria-labelledby="general-privacy-heading" className="flex flex-col gap-2">
        <h3
          id="general-privacy-heading"
          className="text-sm font-medium text-(--text-primary)"
        >
          Privacy
        </h3>

        <div className="relative flex min-h-14 items-center gap-3 rounded-lg bg-card px-3 py-2 before:inside-border before:border-fill-3">
          <div className="flex min-w-0 flex-1 flex-col gap-0.5">
            <p className="text-sm font-medium text-(--text-primary)">Self-hosted workspace</p>
            <p className="text-xs text-(--text-secondary)">
              This installation sends no telemetry to ModuleX. Connected providers receive
              data when you use their models or tools.
            </p>
          </div>
        </div>
      </section>
    </section>
  )
}
