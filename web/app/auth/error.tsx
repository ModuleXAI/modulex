// Modified for the self-hosted version of ModuleX.
'use client'

import { AlertCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'

export default function AuthError() {
  return (
    <div className="flex h-full min-h-svh w-full flex-col items-center justify-center gap-4 bg-background p-8 text-center text-foreground">
      <AlertCircle size={16} strokeWidth={1.5} aria-hidden="true" className="text-muted-foreground" />
      <h1 className="text-lg font-semibold">Couldn’t load sign-in</h1>
      <p className="max-w-md text-sm text-muted-foreground">
        Something interrupted loading the authentication form. This is usually temporary.
      </p>
      <div className="flex items-center gap-2">
        <Button onClick={() => window.location.reload()}>Try again</Button>
        <Button variant="outline" onClick={() => window.location.assign('/auth/login')}>
          Reload sign-in
        </Button>
      </div>
    </div>
  )
}
