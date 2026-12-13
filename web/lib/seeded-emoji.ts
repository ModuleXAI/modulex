/**
 * Stable placeholder emoji per entity (QA ruling): seeded by id so it never
 * reshuffles between renders/sessions. A proper emoji-picking structure
 * replaces this later — keep the call sites on this single helper.
 */
const EMOJI_POOL = [
  '💬', '📝', '🧠', '⚡', '🔧', '📊', '🚀', '🗂️', '🧩', '🔍',
  '💡', '📚', '🎯', '🛠️', '🌐', '🗒️', '📁', '🤖', '✨', '🔗'
] as const

export function seededEmoji(seed: string): string {
  let hash = 0
  for (let i = 0; i < seed.length; i++) {
    hash = (hash * 31 + seed.charCodeAt(i)) >>> 0
  }
  return EMOJI_POOL[hash % EMOJI_POOL.length]
}
