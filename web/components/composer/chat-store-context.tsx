'use client'

import { createContext, useContext, type ReactNode } from 'react'
import type { StoreApi, UseBoundStore } from 'zustand'
import { useComposerStore } from '@/stores/composer-store'
import type { ComposerLLMConfig, UserInputResponse } from '@/lib/types/composer'

/**
 * Chat-store dependency injection for the SHARED composer chat components.
 *
 * The HITL widgets, the credential popup, the model selector, and the input box
 * are reused by both the composer (workflow builder) and the agentic assistant
 * surface. Rather than fork ~3,400 lines, those components read their slice of
 * store state through this context, which hands them the *bound Zustand store
 * hook* — preserving atomic selector subscriptions. Each surface provides its
 * own store: composer-chat provides `useComposerStore`, assistant-chat provides
 * `useAssistantStore`. Both stores structurally satisfy `ChatStoreSlice`.
 */
export interface ChatStoreSlice {
  // HITL
  submittingUserInput: boolean
  userInputError: { status: number; message: string } | null
  pendingRequestId: string | null
  awaitingUserInput: boolean
  submitUserInputResponse: (response: UserInputResponse) => Promise<void>
  clearUserInputError: () => void
  // Credential-popup OAuth linkage
  currentChatId: string | null
  activeRunLLM: ComposerLLMConfig | null
  // Model selector
  selectedLLM: ComposerLLMConfig | null
  composerDefaultLLM: ComposerLLMConfig | null
  setSelectedLLM: (llm: ComposerLLMConfig | null) => void
  setComposerDefaultLLM: (llm: ComposerLLMConfig | null) => void
}

export type ChatStoreHook = UseBoundStore<StoreApi<ChatStoreSlice>>

const ChatStoreContext = createContext<ChatStoreHook | null>(null)

export function ChatStoreProvider({
  store,
  children,
}: {
  store: ChatStoreHook
  children: ReactNode
}) {
  return <ChatStoreContext.Provider value={store}>{children}</ChatStoreContext.Provider>
}

/**
 * The bound chat-store hook for the current surface. Defaults to the composer
 * store so any shared component rendered outside a provider (e.g. the model
 * selector inside a settings dialog) keeps working unchanged.
 *
 * Usage: `const useStore = useChatStore(); const x = useStore((s) => s.x)`.
 */
export function useChatStore(): ChatStoreHook {
  const ctx = useContext(ChatStoreContext)
  // The composer store has every ChatStoreSlice field plus its workflow extras;
  // the structural-superset cast is sound (composer store ⊇ ChatStoreSlice).
  return ctx ?? (useComposerStore as unknown as ChatStoreHook)
}
