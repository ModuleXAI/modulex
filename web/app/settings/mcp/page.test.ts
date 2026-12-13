import { describe, expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'

describe('/settings/mcp compatibility route', () => {
  test('opens the single Settings implementation on ModuleX MCP', () => {
    const source = readFileSync(new URL('./page.tsx', import.meta.url), 'utf8')

    expect(source).toContain('SettingsRouteBridge')
    expect(source).toContain('tab="modulex-mcp"')
  })
})
