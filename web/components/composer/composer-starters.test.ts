import { expect, test } from 'bun:test'
import { existsSync, readFileSync } from 'node:fs'

interface ComposerStarter {
  slug: string
  integration: string
  logo: string
  label: string
  prompt: string
  usesFiles: boolean
}

interface ComposerStartersModule {
  COMPOSER_STARTERS: readonly ComposerStarter[]
  pickComposerStarters: (
    pool: readonly ComposerStarter[],
    count: number,
    random?: () => number
  ) => ComposerStarter[]
}

const moduleUrl = new URL('./composer-starters.ts', import.meta.url)
const readSource = (path: string) =>
  readFileSync(new URL(path, import.meta.url), 'utf8')

async function loadStarters(): Promise<ComposerStartersModule> {
  expect(existsSync(moduleUrl)).toBe(true)
  const modulePath = moduleUrl.pathname
  return (await import(modulePath)) as ComposerStartersModule
}

test('defines 15 concise integration starters with detailed prompts', async () => {
  const { COMPOSER_STARTERS } = await loadStarters()

  expect(COMPOSER_STARTERS).toHaveLength(15)
  expect(new Set(COMPOSER_STARTERS.map(starter => starter.slug)).size).toBe(15)
  expect(COMPOSER_STARTERS.filter(starter => starter.usesFiles).length).toBeGreaterThanOrEqual(7)

  for (const starter of COMPOSER_STARTERS) {
    expect(starter.integration.length).toBeGreaterThan(0)
    expect(starter.logo).toContain(':')
    expect(starter.label.length).toBeGreaterThan(0)
    expect(starter.label.length).toBeLessThanOrEqual(42)
    expect(starter.label.toLowerCase()).not.toContain('create a workflow')
    expect(starter.prompt.length).toBeGreaterThan(120)
  }
})

test('Files-aware starters use the supported Files workflow vocabulary', async () => {
  const { COMPOSER_STARTERS } = await loadStarters()
  const filesStarters = COMPOSER_STARTERS.filter(starter => starter.usesFiles)

  for (const starter of filesStarters) {
    expect(starter.prompt).toMatch(/ModuleX Files|Files/)
    expect(starter.prompt).toMatch(/read|create|write|append/i)
  }
})

test('picks three different integrations without a fixed trio', async () => {
  const { COMPOSER_STARTERS, pickComposerStarters } = await loadStarters()
  const first = pickComposerStarters(COMPOSER_STARTERS, 3, () => 0)
  const second = pickComposerStarters(COMPOSER_STARTERS, 3, () => 0.999)

  expect(first).toHaveLength(3)
  expect(new Set(first.map(starter => starter.slug)).size).toBe(3)
  expect(second).toHaveLength(3)
  expect(new Set(second.map(starter => starter.slug)).size).toBe(3)
  expect(second.map(starter => starter.slug)).not.toEqual(
    first.map(starter => starter.slug)
  )
})

test('renders compact integration starter rows and prefills the detailed prompt', () => {
  const emptyState = readSource('./ui/composer-empty-state.tsx')
  const composerChat = readSource('./composer-chat.tsx')

  expect(emptyState).toContain("title = 'What should we build?'")
  expect(emptyState).toContain('Choose a starting point or describe the workflow you have in mind.')
  expect(emptyState).toContain('<ToolLogo')
  expect(emptyState).toContain('{starter.label}')
  expect(emptyState).toContain('onSuggestion?.(starter.prompt)')
  expect(emptyState).toContain('pickComposerStarters(COMPOSER_STARTERS, STARTER_COUNT)')
  expect(emptyState).toContain('aria-label="Workflow starters"')
  expect(emptyState).toContain("const STARTER_ROW_PX = 36")
  expect(emptyState).toContain('h-9 w-full')
  expect(emptyState).not.toContain('<Sparkles')
  expect(emptyState).not.toContain('<CornerDownLeft')
  expect(emptyState).toContain(
    'aria-label={`${starter.integration}: ${starter.label}`}'
  )
  expect(emptyState).not.toContain('bg-(--logo-tile-bg)')
  expect(emptyState).not.toContain('border-(--tile-border)')
  expect(emptyState).not.toContain('shadow-(--tile-shadow)')
  expect(composerChat).not.toContain('const SUGGESTIONS = [')
  expect(composerChat).not.toContain('suggestions={SUGGESTIONS}')
})
