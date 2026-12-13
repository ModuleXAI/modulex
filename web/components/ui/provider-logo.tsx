// Modified for the self-hosted version of ModuleX.
'use client'

import { memo } from 'react'

import { ToolLogo } from '@/components/ui/tool-logo'
import {
  defaultProviderIconName,
  hasLocalProviderIcon,
  providerIdFromIconifyLogo
} from '@/lib/icons'
import type { NormalizedModel } from '@/lib/hooks/use-model-picker'
import {
  resolveIntegrationIconId,
  resolveModelVendorId
} from '@/lib/models/model-vendor'
import { cn } from '@/lib/utils'

const badgeClass = 'tool-logo bg-(--logo-tile-bg) border'

type LogoSize = 'xs' | 'sm' | 'md' | 'lg' | 'xl' | '2xl' | '3xl'

/**
 * Renders the logo of the company that *built* a model, not the integration
 * that serves it: a Claude model bought through OpenRouter shows the Anthropic
 * mark. `resolveModelVendorId` explains why the catalog's `provider_id` can't
 * answer that question.
 *
 * Resolution order:
 *   1. The resolved vendor, when the icon set actually carries it — a vendor
 *      we can name but can't draw would render the placeholder, so it's
 *      skipped in favour of a real logo below.
 *   2. The backend logo string, when present (`modulex:openai-themed` → `openai`).
 *   3. The serving integration. Never `providerId`: that field is the backend's
 *      dispatch adapter, so an unrecognised OpenRouter slug would fall back to
 *      the OpenAI mark — the very bug this component exists to avoid.
 *
 * All picker dropdowns use `reverseTheme` so the icon contrasts against the
 * fixed white circular badge container.
 *
 * `React.memo` is intentional: ToolLogo internally loads the Iconify icon
 * asynchronously and re-renders are cheap, but stable references downstream
 * of the picker grouping useMemo matter for large lists.
 */
export const ProviderLogo = memo(function ProviderLogo({
  model,
  className,
  reverseTheme = true,
  size = 'sm'
}: {
  model: NormalizedModel
  className?: string
  reverseTheme?: boolean
  size?: LogoSize
}) {
  const vendorId = resolveModelVendorId(model)
  const isVendorDrawable = vendorId !== null && hasLocalProviderIcon(vendorId)
  const iconId = isVendorDrawable
    ? vendorId
    : providerIdFromIconifyLogo(model.logo) ??
      resolveIntegrationIconId(model.integrationName)
  return (
    <ToolLogo
      toolName={iconId}
      logo={defaultProviderIconName(iconId)}
      alt={isVendorDrawable ? iconId : model.providerName}
      size={size}
      rounded="full"
      reverseTheme={reverseTheme}
      className={cn(badgeClass, className)}
    />
  )
})

/**
 * Renders an *integration's* own logo — for rows and triggers whose label is
 * the integration name ("OpenRouter"), where the gateway is the
 * subject rather than any single model's vendor. Deriving this from a member
 * model instead is what put the OpenAI mark on the OpenRouter group.
 */
export const IntegrationLogo = memo(function IntegrationLogo({
  name,
  displayName,
  logo,
  className,
  reverseTheme = true,
  size = 'sm'
}: {
  name: string
  displayName?: string
  /** Backend-supplied Iconify name for the integration, when the surface has one. */
  logo?: string | null
  className?: string
  reverseTheme?: boolean
  size?: LogoSize
}) {
  const iconId = providerIdFromIconifyLogo(logo) ?? resolveIntegrationIconId(name)
  return (
    <ToolLogo
      toolName={name}
      logo={defaultProviderIconName(iconId)}
      alt={displayName ?? name}
      size={size}
      rounded="full"
      reverseTheme={reverseTheme}
      className={cn(badgeClass, className)}
    />
  )
})
