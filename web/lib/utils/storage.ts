// Modified for the self-hosted version of ModuleX.
/** Remember only the current chat ID and focus preference for each workspace member. */
function getOrganizationId(): string | null {
  if (typeof window === 'undefined') return null

  try {
    const raw = localStorage.getItem('modulex_selected_organization')
    if (!raw) return null
    const parsed = JSON.parse(raw) as { id?: string }
    return parsed.id ?? null
  } catch {
    return null
  }
}

export type ComposerPendingFocus = 'unfocused' | 'default'

export interface ComposerActiveChatStorage {
  chatId: string | null
  pendingFocus?: ComposerPendingFocus
}

export function setComposerActiveChat(
  state: ComposerActiveChatStorage | null,
  userId: string
): void {
  if (typeof window === 'undefined') return

  const orgId = getOrganizationId()
  if (!orgId) return

  const key = `modulex_composer_active_chat_${orgId}_${userId}`

  try {
    if (state) {
      localStorage.setItem(key, JSON.stringify(state))
    } else {
      localStorage.removeItem(key)
    }
  } catch (error) {
    console.error('[Storage] Failed to save composer active chat:', error)
  }
}

export function getComposerActiveChat(userId: string): ComposerActiveChatStorage | null {
  if (typeof window === 'undefined') return null

  const orgId = getOrganizationId()
  if (!orgId) return null

  const key = `modulex_composer_active_chat_${orgId}_${userId}`

  try {
    const item = localStorage.getItem(key)
    if (!item) return null
    // Read against a wider shape than the public type so we can coerce the
    // legacy 'workflow' variant (dropped after the picker was removed) into
    // 'default' without losing the rest of the record.
    const parsed = JSON.parse(item) as {
      chatId?: string | null
      pendingFocus?: 'unfocused' | 'default' | 'workflow'
      pendingFocusWorkflowId?: string
    }
    const rawFocus = parsed.pendingFocus
    const pendingFocus: ComposerPendingFocus | undefined =
      rawFocus === 'workflow' ? 'default' : rawFocus
    return {
      chatId: parsed.chatId ?? null,
      ...(pendingFocus ? { pendingFocus } : {}),
    }
  } catch (error) {
    console.error('[Storage] Failed to parse composer active chat:', error)
    localStorage.removeItem(key)
    return null
  }
}

export function clearComposerActiveChat(userId: string): void {
  if (typeof window === 'undefined') return

  const orgId = getOrganizationId()
  if (!orgId) return

  const key = `modulex_composer_active_chat_${orgId}_${userId}`

  try {
    localStorage.removeItem(key)
  } catch (error) {
    console.error('[Storage] Failed to clear composer active chat:', error)
  }
}
