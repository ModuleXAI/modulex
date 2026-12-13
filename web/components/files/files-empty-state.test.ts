import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'

const readSource = (path: string) =>
  readFileSync(new URL(path, import.meta.url), 'utf8')

test('matches the Knowledge panel empty-state typography and position', () => {
  const knowledgePanel = readSource('../shell/panels/memory-panel.tsx')
  const fileTree = readSource('./file-tree.tsx')
  const referenceClasses = [
    'flex h-full items-center p-2',
    'flex w-full flex-col items-center gap-y-3 p-3 text-center',
    'text-base font-semibold text-(--text-tier-3)',
    'text-sm text-(--text-tier-3)',
  ]

  for (const className of referenceClasses) {
    expect(knowledgePanel).toContain(className)
    expect(fileTree).toContain(className)
  }
})

test('uses only the Knowledge panel empty state padding when no files exist', () => {
  const fileTree = readSource('./file-tree.tsx')

  expect(fileTree).toContain("isEmpty ? 'p-0' : 'p-2'")
  expect(fileTree).toContain('flex h-full items-center p-2')
  expect(fileTree).not.toContain(
    "'min-h-0 grow overflow-y-auto p-2 no-scrollbar'"
  )
})

test('uses the exact Knowledge content empty-state position', () => {
  const knowledgePage = readSource('../../app/knowledge/page.tsx')
  const filesPage = readSource('../../app/files/page.tsx')

  expect(knowledgePage).toContain(
    'flex min-h-[50vh] items-center justify-center'
  )
  const emptyStateClass = filesPage.match(
    /<div className="([^"]+)">\s*<EmptyState\s+icon=\{FileText\}/
  )?.[1]

  expect(emptyStateClass).toBe(
    'flex min-h-[50vh] items-center justify-center'
  )
  expect(filesPage).toContain('className="border-none"')
})

test('uses the exact Knowledge CTA button and Plus icon styling', () => {
  const filesPage = readSource('../../app/files/page.tsx')

  expect(filesPage).toContain('variant="secondary"')
  expect(filesPage).toContain('size="sm"')
  expect(filesPage).toContain('className="mt-1 gap-1.5"')
  expect(filesPage).toContain(
    '<Plus size={14} strokeWidth={2} aria-hidden="true" />'
  )
  expect(filesPage).not.toContain('<FilePlus')
})
