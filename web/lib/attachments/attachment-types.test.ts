import { expect, test } from 'bun:test'
import {
  type Attachment, estimateTokens, foldAttachmentsIntoMessage, getAttachmentPickerAccept,
  getAttachmentTypeByName,
} from './attachment-types'

const file: Attachment = {
  id: 'test', name: 'example.txt', mime: 'text/plain', category: 'text', type: 'file',
  size: 4, content: 'test', tokenEstimate: 1, createdAt: 0, preview: '', status: 'done',
}

test('picker and reader agree on all local file formats', () => {
  const accept = getAttachmentPickerAccept()
  for (const [mime, suffixes] of Object.entries(accept)) {
    for (const suffix of suffixes) {
      expect(getAttachmentTypeByName('local.file' + suffix.toUpperCase())?.mime).toBe(mime)
    }
  }
  expect(accept['text/plain']).toContain('.prisma')
  expect(getAttachmentTypeByName('notes.PDF')?.category).toBe('document')
  for (const name of ['pdf', 'file.constructor', 'logo.__proto__', 'archive.zip']) {
    expect(getAttachmentTypeByName(name)).toBeNull()
  }
})

test('messages omit all local image bytes and incomplete uploads', () => {
  const image = { ...file, category: 'image', type: 'image', preview: 'local-only' } as const
  const inputs: Attachment[] = [image, { ...file, status: 'error' }, { ...file, status: 'loading' }]
  expect(foldAttachmentsIntoMessage('question', inputs)).toBe('question')
  expect(foldAttachmentsIntoMessage('', [...inputs, file])).toBe('test')
  expect(estimateTokens('ABCDE')).toBe(2)
})

test('document order and nested Markdown are preserved', () => {
  const code = { ...file, content: '```js\nexample()\n```' }
  expect(foldAttachmentsIntoMessage('read', [file])).toBe('read \n\n```\ntest\n```')
  expect(foldAttachmentsIntoMessage('read', [file, code])).toBe(
    'read \n### Document 1:\n```\ntest\n``` \n### Document 2:\n````\n' + code.content + '\n````'
  )
})
