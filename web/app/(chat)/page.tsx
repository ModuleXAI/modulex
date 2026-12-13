import { AssistantChat } from '@/components/assistant/assistant-chat'
import { cookies } from 'next/headers'

export default async function Page() {
  // Ensure the selected-org cookie is read early so downstream proxies receive
  // organization_id on the edge runtime.
  const cookieStore = await cookies()
  cookieStore.get('selected_organization_id')?.value

  return <AssistantChat id="new" />
}
