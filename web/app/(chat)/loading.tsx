import { Loader2 } from 'lucide-react'

export default function ChatLoading() {
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex h-full w-full items-center justify-center"
    >
      <Loader2
        size={16}
        strokeWidth={1.5}
        aria-hidden="true"
        className="text-muted-foreground motion-safe:animate-spin"
      />
      <span className="sr-only">Loading chat…</span>
    </div>
  )
}
