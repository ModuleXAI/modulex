/**
 * Backend rejects '/', '\', '.' and '..' — catch them before the round trip.
 * Messages are terse because they render inline beside a 28px tree row, not in
 * a dialog with room for a sentence.
 */
export function fileNameError(name: string): string | null {
  const trimmed = name.trim()
  if (!trimmed) return 'Required'
  if (trimmed === '.' || trimmed === '..') return 'Not allowed'
  if (/[/\\]/.test(trimmed)) return 'No slashes'
  return null
}
