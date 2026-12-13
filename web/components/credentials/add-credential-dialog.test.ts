import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'

test('uses the opaque semantic modal surface for Add credential', () => {
  const dialog = readFileSync(
    new URL('./add-credential-dialog.tsx', import.meta.url),
    'utf8'
  )

  const contentClass = dialog.match(
    /<DialogContent className="([^"]+)"/
  )?.[1]

  expect(contentClass).toContain('bg-(--dialog-surface)!')
  expect(contentClass).not.toContain('bg-(--panel-bg)!')
})
