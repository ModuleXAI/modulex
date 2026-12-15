'use client'

import { useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from 'react'
import Link from 'next/link'
import { ArrowRight, LoaderCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

type Mode = 'login' | 'register'
const titles = { login: 'Welcome back', register: 'Join your workspace' }
const actions = { login: 'Sign in', register: 'Accept invitation' }

// A slow first load can leave server HTML on screen before React attaches onSubmit.
// Keep all credential fields inactive until the client can handle a submission.
const subscribe = () => () => {}
const interactive = () => true
const serverSnapshot = () => false

export function LocalSignIn({ mode, returnTo }: { mode: Mode; returnTo: string }) {
  const code = useRef('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const login = mode === 'login'
  const ready = useSyncExternalStore(subscribe, interactive, serverSnapshot)
  const endpoint = `/backend/local/${login ? 'login' : 'register'}`

  useEffect(() => {
    if (mode !== 'register' || code.current) return
    const invite = new URLSearchParams(window.location.hash.slice(1)).get('invite')
    if (invite) {
      code.current = invite
      history.replaceState(null, '', window.location.pathname)
    } else window.location.replace('/auth/login')
  }, [mode])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!ready || busy || (!login && !code.current)) return
    const body = Object.fromEntries(new FormData(event.currentTarget))
    if (!login) body.code = code.current
    setBusy(true)
    setError('')
    try {
      const result = await fetch(endpoint, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body), credentials: 'same-origin',
      })
      if (!result.ok) {
        const messages: Record<number, string> = {
          401: 'Check your email and password.',
          403: 'Check the invited email address or ask your administrator for a new link.',
          422: 'Enter a valid email and password.',
          429: 'Too many attempts. Try again in a minute.',
        }
        setError(messages[result.status] || 'Unable to sign in. Try again.')
        return
      }
      window.location.replace(returnTo)
    } catch {
      setError('Cannot reach this ModuleX installation.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <form method="post" action={endpoint} onSubmit={submit} className="flex flex-col gap-5 text-white">
      <noscript>Enable JavaScript to sign in to this installation.</noscript>
      <header className="space-y-2">
        <h1 className="text-[26px] font-semibold tracking-tight">{titles[mode]}</h1>
        <p className="text-sm leading-5 text-neutral-400">
          {login ? 'Sign in to your ModuleX workspace.' : 'Enter the invited email address and choose your password.'}
        </p>
      </header>
      <div className="grid gap-2">
        <Label htmlFor="email">Email</Label>
        <Input disabled={!ready} id="email" name="email" type="email" autoComplete="username" required />
      </div>
      <div className="grid gap-2">
        <Label htmlFor="password">Password</Label>
        <Input disabled={!ready} id="password" name="password" type="password" autoComplete={login ? 'current-password' : 'new-password'}
          minLength={login ? 1 : 12} maxLength={512} placeholder={login ? undefined : 'At least 12 characters'} required />
      </div>
      {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
      <Button type="submit" disabled={!ready || busy} className="h-10 w-full bg-neutral-50 text-neutral-950 hover:bg-neutral-200">
        {actions[mode]}{busy ? <LoaderCircle className="animate-spin" /> : <ArrowRight />}
      </Button>
      {!login && <Link className="text-center text-sm text-neutral-400 hover:text-white" href="/auth/login">
        Back to sign in
      </Link>}
    </form>
  )
}
