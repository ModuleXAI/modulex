'use client'

import { DropdownMenuItem } from '@/components/ui/dropdown-menu'
import { Check, Laptop, Moon, MoonStar, Sun } from 'lucide-react'
import { useTheme } from 'next-themes'
import { track } from '@/lib/analytics'

export function ThemeMenuItems() {
  const { setTheme, theme } = useTheme()
  const isActive = (themeName: string) => theme === themeName

  return (
    <>
      <DropdownMenuItem
        onClick={() => { setTheme('system'); track('theme_changed', { theme: 'system' }) }}
        className="user-footer-menu-item"
      >
        <Laptop size={14} strokeWidth={1.5} aria-hidden />
        <span className="user-footer-menu-label">System</span>
        {isActive('system') && <Check size={14} strokeWidth={1.5} className="ml-auto" aria-hidden />}
      </DropdownMenuItem>
      <DropdownMenuItem
        onClick={() => { setTheme('light'); track('theme_changed', { theme: 'light' }) }}
        className="user-footer-menu-item"
      >
        <Sun size={14} strokeWidth={1.5} aria-hidden />
        <span className="user-footer-menu-label">Light</span>
        {isActive('light') && <Check size={14} strokeWidth={1.5} className="ml-auto" aria-hidden />}
      </DropdownMenuItem>
      <DropdownMenuItem
        onClick={() => { setTheme('dark'); track('theme_changed', { theme: 'dark' }) }}
        className="user-footer-menu-item"
      >
        <Moon size={14} strokeWidth={1.5} aria-hidden />
        <span className="user-footer-menu-label">Dark</span>
        {isActive('dark') && <Check size={14} strokeWidth={1.5} className="ml-auto" aria-hidden />}
      </DropdownMenuItem>
      <DropdownMenuItem
        onClick={() => { setTheme('midnight'); track('theme_changed', { theme: 'midnight' }) }}
        className="user-footer-menu-item"
      >
        <MoonStar size={14} strokeWidth={1.5} aria-hidden />
        <span className="user-footer-menu-label">Midnight</span>
        {isActive('midnight') && <Check size={14} strokeWidth={1.5} className="ml-auto" aria-hidden />}
      </DropdownMenuItem>
    </>
  )
}
