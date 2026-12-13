export function formatFileSize(bytes: number | null): string {
  if (!bytes) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`
}

const RELATIVE_STEPS: Array<[number, Intl.RelativeTimeFormatUnit]> = [
  [60, 'second'],
  [60, 'minute'],
  [24, 'hour'],
  [7, 'day'],
  [4.345, 'week'],
  [12, 'month'],
]

export function formatRelativeTime(iso: string): string {
  const deltaSeconds = (new Date(iso).getTime() - Date.now()) / 1000
  if (Math.abs(deltaSeconds) < 45) return 'just now'

  const rtf = new Intl.RelativeTimeFormat(undefined, { numeric: 'always', style: 'narrow' })
  let value = deltaSeconds
  for (const [divisor, unit] of RELATIVE_STEPS) {
    if (Math.abs(value) < divisor) return rtf.format(Math.round(value), unit)
    value /= divisor
  }
  return rtf.format(Math.round(value), 'year')
}
