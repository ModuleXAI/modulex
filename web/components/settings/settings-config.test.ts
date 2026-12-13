// Modified for the self-hosted version of ModuleX.
import { describe, expect, test } from 'bun:test'
import { readFileSync, statSync } from 'node:fs'

import * as settingsConfig from './settings-config'

const { APPEARANCE_THEMES, SETTINGS_TAB_ITEMS } = settingsConfig

describe('settings configuration', () => {
  test('exposes the four settings tabs in product order', () => {
    expect(SETTINGS_TAB_ITEMS.map(item => item.value)).toEqual([
      'general',
      'team',
      'api-keys',
      'modulex-mcp',
    ])
    expect(SETTINGS_TAB_ITEMS.map(item => item.label)).toEqual([
      'General',
      'Team',
      'API keys',
      'ModuleX MCP',
    ])
  })

  test('registers the organization-scoped MCP management surface', () => {
    const mcp = SETTINGS_TAB_ITEMS.find(item => item.value === 'modulex-mcp')
    const settingsDialog = readFileSync(
      new URL('./settings-dialog.tsx', import.meta.url),
      'utf8'
    )

    expect(mcp).toEqual({
      value: 'modulex-mcp',
      label: 'ModuleX MCP',
      description:
        'Publish live workflows, Files, and Knowledge tools to external AI clients.',
    })
    expect(settingsDialog).toContain("activeTab === 'modulex-mcp'")
    expect(settingsDialog).toContain('<McpSettingsContent')
    expect(settingsDialog).toContain("'modulex-mcp': ServerCog")
  })

  test('exposes every supported next-themes choice', () => {
    expect(APPEARANCE_THEMES.map(item => item.value)).toEqual([
      'system',
      'light',
      'dark',
      'midnight',
    ])
  })

  test('keeps the Settings dialog close to the sidebar-13 footprint', () => {
    expect(settingsConfig).toHaveProperty('SETTINGS_DIALOG_LAYOUT', {
      width: 820,
      height: 540,
      navigationWidth: 180,
    })
  })

  test('lays out the Settings navigation beside the content panel', () => {
    const settingsDialog = readFileSync(
      new URL('./settings-dialog.tsx', import.meta.url),
      'utf8'
    )

    expect(settingsDialog).toContain("flexDirection: 'row'")
    expect(settingsDialog).toContain('aria-label="Settings breadcrumb"')
    expect(settingsDialog).toContain('p-4 pt-0')
  })

  test('renders General instead of the retired Appearance panel', () => {
    const general = readFileSync(
      new URL('./general-settings.tsx', import.meta.url),
      'utf8'
    )

    expect(general).toContain('data-settings-panel="general"')
    expect(general).not.toContain('data-settings-panel="appearance"')
  })

  test('composes General from profile, visual theme choices, and privacy controls', () => {
    const general = readFileSync(
      new URL('./general-settings.tsx', import.meta.url),
      'utf8'
    )

    expect(general).toContain("import { useUser } from '@/lib/auth/local-user'")
    expect(general).toContain('<Avatar')
    expect(general).toContain("preview: '/light.svg'")
    expect(general).toContain("preview: '/dark.svg'")
    expect(general).toContain("preview: '/midnight.svg'")
    expect(general).toContain('data-theme-option="system"')
    expect(general).toContain('min-h-11 md:h-8')
    expect(general).not.toContain('sm:col-span-3')
    expect(general).toContain('<RadioGroupItem')
    expect(general).toContain('sends no telemetry to ModuleX')
    expect(general).not.toContain('useOrganizationTelemetryPreference')
    expect(general).not.toContain('https://')
    expect(general).toContain('h-8')
    expect(general).toContain('relative overflow-hidden rounded-md')
    expect(general).toContain('width={460}')
    expect(general).toContain('height={254}')
    expect(general).not.toContain('object-cover')
    expect(general).toContain('before:border-fill-3')
    // Selection rides the fill ladder + a neutral check — no border-strong
    // hairline shift (read too heavy), no accent-filled radio dot, and the
    // focus ring fires only for keyboard focus (focus-within doubled the
    // border on mouse click).
    expect(general).not.toContain('before:border-(--border-strong)')
    expect(general).not.toContain('focus-within:shadow-focus')
    expect(general).toContain('has-[:focus-visible]:shadow-focus')
    expect(general).not.toContain('Your personal details for this account.')
    expect(general).not.toContain('Choose how ModuleX looks on this device.')
    expect(general).not.toContain('Control optional data sharing for this organization.')
  })

  test('keeps dialog theme previews high resolution', () => {
    for (const preview of ['light.svg', 'dark.svg', 'midnight.svg']) {
      const asset = new URL(`../../public/${preview}`, import.meta.url)
      const source = readFileSync(asset, 'utf8')
      const encodedPng = source.match(/data:image\/png;base64,([^\"]+)/)?.[1]

      expect(statSync(asset).size).toBeLessThan(1_500_000)
      expect(encodedPng).toBeDefined()

      const png = Buffer.from(encodedPng ?? '', 'base64')
      expect(png.readUInt32BE(16)).toBeGreaterThanOrEqual(3000)
      expect(png.readUInt32BE(20)).toBeGreaterThanOrEqual(2000)
    }
  })

  test('has no plan or payment entry point', () => {
    expect(JSON.stringify(SETTINGS_TAB_ITEMS)).not.toMatch(/billing|payment|subscription/i)
  })

  test('reduces embedded Team columns to the dialog essentials', () => {
    type VisibilityResolver = (options: {
      embedded: boolean
      isMobile: boolean
    }) => Record<string, boolean>
    const resolveVisibility = (
      settingsConfig as unknown as {
        getTeamColumnVisibility?: VisibilityResolver
      }
    ).getTeamColumnVisibility

    expect(typeof resolveVisibility).toBe('function')
    expect(resolveVisibility?.({ embedded: true, isMobile: false })).toEqual({
      select: false,
    })
    expect(resolveVisibility?.({ embedded: true, isMobile: true })).toEqual({
      select: false,
      last_active_at: false,
    })
    expect(resolveVisibility?.({ embedded: false, isMobile: false })).toEqual({})
  })

  test('uses Inter throughout the Team table', () => {
    const team = readFileSync(
      new URL('./team-settings-content.tsx', import.meta.url),
      'utf8'
    )

    expect(team).toContain("'min-w-[320px] font-sans text-sm'")
    expect(team).not.toContain('lowercase font-mono truncate')
    expect(team).not.toContain('font-mono truncate tabular-nums')
  })

  test('uses consistent regions and EmptyState in API keys', () => {
    const content = readFileSync(
      new URL('../api-keys/api-keys-dialog.tsx', import.meta.url),
      'utf8'
    )
    const list = readFileSync(
      new URL('../api-keys/api-keys-list.tsx', import.meta.url),
      'utf8'
    )
    const detail = readFileSync(
      new URL('../api-keys/api-key-detail.tsx', import.meta.url),
      'utf8'
    )
    const form = readFileSync(
      new URL('../api-keys/create-api-key-form.tsx', import.meta.url),
      'utf8'
    )

    expect(content).toContain(
      "import { EmptyState } from '@/components/ui/empty-state'"
    )
    expect(content).toContain('data-api-keys-region="toolbar"')
    expect(content).toContain('data-api-keys-region="body"')
    expect(content).toContain('<EmptyState')
    expect(content).toContain('useReducedMotion')
    expect(content).toContain('Loading API keys…')
    expect(content).toContain('role="status"')
    expect(list).toContain('className="flex flex-col gap-2"')
    expect(list).toContain('border border-fill-2 bg-card')
    expect(list).toContain('Status: {status.label}')
    expect(list).toContain('useReducedMotion')
    expect(list).not.toContain(
      'TooltipContent side="right" className="text-xs font-mono"'
    )
    expect(detail).toContain('data-api-keys-region="footer"')
    expect(detail).toContain('technical: true')
    expect(form).toContain('data-api-keys-region="body"')
    expect(form).toContain('data-api-keys-region="footer"')
    expect(detail).not.toContain('overflow-y-auto px-5 py-4')
    expect(form).not.toContain('overflow-y-auto px-5 py-4')
  })

  test('uses an opaque, blur-free global dialog surface', () => {
    const css = readFileSync(
      new URL('../../app/globals.css', import.meta.url),
      'utf8'
    )
    const overlayBlock = css.match(/\.uf-dialog-overlay \{([\s\S]*?)\n\}/)?.[1]
    const surfaceBlock = css.match(/\.uf-dialog-surface \{([\s\S]*?)\n\}/)?.[1]

    expect(css).toContain('--dialog-surface: #1D1D1D;')
    expect(css).toContain('--dialog-scrim: oklch(100% 0 0 / 0.01);')
    expect(css).toContain('--dialog-border: oklch(100% 0 0 / 0.015);')
    expect(overlayBlock).toContain('background: var(--dialog-scrim);')
    expect(surfaceBlock).toContain('background: var(--dialog-surface);')
    expect(surfaceBlock).toContain('border: 1px solid var(--dialog-border);')
    expect(surfaceBlock).not.toContain('backdrop-filter')
  })

  test('blurs only the page behind dialogs', () => {
    const css = readFileSync(
      new URL('../../app/globals.css', import.meta.url),
      'utf8'
    )
    const overlayBlock = css.match(/\.uf-dialog-overlay \{([\s\S]*?)\n\}/)?.[1]
    const surfaceBlock = css.match(/\.uf-dialog-surface \{([\s\S]*?)\n\}/)?.[1]

    expect(overlayBlock).toContain('-webkit-backdrop-filter: blur(2px);')
    expect(overlayBlock).toContain('backdrop-filter: blur(2px);')
    expect(surfaceBlock).not.toContain('backdrop-filter')
  })

  test('uses the same opaque surface for alert dialogs', () => {
    const alertDialog = readFileSync(
      new URL('../ui/alert-dialog.tsx', import.meta.url),
      'utf8'
    )

    expect(alertDialog).toContain('bg-(--dialog-surface)')
    expect(alertDialog).toContain('border-(--dialog-border)')
    expect(alertDialog).not.toContain('backdrop-blur-2xl')
  })
})
