import { AssistantChat } from '@/components/assistant/assistant-chat'
import type { Metadata } from 'next'

export const metadata: Metadata = { title: 'Chat' }

export default async function ChatPage(props: {
  params: Promise<{ id: string }>
}) {
  const { id } = await props.params
  return <AssistantChat id={id} />
}
