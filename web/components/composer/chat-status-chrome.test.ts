import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'

const readSource = (path: string) =>
  readFileSync(new URL(path, import.meta.url), 'utf8')

test('keeps active-run feedback in the transcript without duplicate chrome badges', () => {
  const composerChat = readSource('./composer-chat.tsx')
  const assistantChat = readSource('../assistant/assistant-chat.tsx')
  const composerMessage = readSource('./composer-message.tsx')

  expect(composerChat).not.toMatch(
    /!awaitingUserInput && isRunning && \(\s*<Badge/
  )
  expect(assistantChat).not.toMatch(
    /!awaitingUserInput && isRunning && \(\s*<Badge/
  )

  expect(composerMessage).toContain("'Dreaming'")
  expect(composerMessage).toContain("'Rendering'")
  expect(composerMessage).toContain('<StreamingPip word={streamingWord} />')
})

test('does not render a second running label beside the model selector', () => {
  const composerInput = readSource('./composer-input.tsx')
  const assistantChat = readSource('../assistant/assistant-chat.tsx')

  expect(composerInput).not.toContain('busyLabel')
  expect(composerInput).not.toContain('runningHint')
  expect(composerInput).not.toContain('<Loader2')
  expect(assistantChat).not.toContain('busyLabel=')
  expect(assistantChat).not.toContain('runningHint=')
})

test('sizes the attachment control to the model-selector toolbar', () => {
  const attachButton = readSource('./attachments/attach-button.tsx')
  const composerInput = readSource('./composer-input.tsx')

  expect(attachButton).toContain('size="icon"')
  expect(attachButton).not.toContain('compact')
  expect(composerInput).not.toContain('compact={variant === \'floating\'}')
})
