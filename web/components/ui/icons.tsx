// Modified for the self-hosted version of ModuleX.
'use client'

import { cn } from '@/lib/utils'
import { useTheme } from 'next-themes'
import * as React from 'react'

type SupportedTheme = 'dark' | 'light'

function useResolvedTheme(): SupportedTheme {
  const { theme, resolvedTheme } = useTheme()
  const [mounted, setMounted] = React.useState(false)

  React.useEffect(() => {
    setMounted(true)
  }, [])

  if (!mounted) return 'dark'

  const effectiveTheme = theme === 'system' ? resolvedTheme : theme
  return effectiveTheme === 'light' ? 'light' : 'dark'
}

const LOGO_ASSETS: Record<SupportedTheme, { logo: string; textLogo: string }> = {
  dark: {
    logo: '/modulex-logo.svg',
    textLogo: '/modulex-text-logo.svg'
  },
  light: {
    logo: '/modulex-logo-light.svg',
    textLogo: '/modulex-text-logo-light.svg'
  }
}

function useModulexLogoSrc() {
  const theme = useResolvedTheme()
  return { src: LOGO_ASSETS[theme].logo }
}

function useModulexTextLogoSrc() {
  const theme = useResolvedTheme()
  return { src: LOGO_ASSETS[theme].textLogo }
}

function IconLogo({ className, ...props }: React.ComponentProps<'img'>) {
  const { src: logoSrc } = useModulexLogoSrc()

  return (
    <img
      src={logoSrc}
      alt="Modulex Logo"
      className={cn('h-64 w-64', className)}
      {...props}
    />
  )
}


function ModulexTextLogo({ className, ...props }: React.ComponentProps<'img'>) {
  const { src: logoSrc } = useModulexTextLogoSrc()

  return (
    <img
      src={logoSrc}
      alt="Modulex Logo"
      className={cn('h-36 w-72', className)}
      {...props}
    />
  )
}

function ModulexSidebarIcon({ className, ...props }: React.ComponentProps<'img'>) {
  const { src: logoSrc } = useModulexLogoSrc()

  return (
    <img
      src={logoSrc}
      alt="Modulex Logo"
      width={32}
      height={32}
      className={cn('h-32 w-32', className)}
      {...props}
    />
  )
}

export { IconLogo, ModulexSidebarIcon, ModulexTextLogo, useResolvedTheme }
