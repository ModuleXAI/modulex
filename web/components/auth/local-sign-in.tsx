'use client'

import { useEffect, useState, useSyncExternalStore, type FormEvent } from 'react'
import { ArrowRight, LoaderCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

type Mode = 'setup' | 'login' | 'register'
const titles = { setup: 'Set up ModuleX', login: 'Welcome back', register: 'Join your workspace' }
const actions = { setup: 'Create owner account', login: 'Sign in', register: 'Accept invitation' }

// A slow first load can leave server HTML on screen before React attaches onSubmit.
// Keep all credential fields inactive until the client can handle a submission.
const subscribe = () => () => {}
const interactive = () => true
const serverSnapshot = () => false

export function LocalSignIn({ mode, returnTo }: { mode: Mode; returnTo: string }) {
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const login = mode === 'login'
  const setup = mode === 'setup'
  const ready = useSyncExternalStore(subscribe, interactive, serverSnapshot)
  const endpoint = `/backend/local/${login ? 'login' : 'register'}`

  useEffect(() => {
    if (mode !== 'register') return
    const invite = new URLSearchParams(window.location.hash.slice(1)).get('invite')
    if (invite) {
      setCode(invite)
      history.replaceState(null, '', window.location.pathname + window.location.search)
    }
  }, [mode])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!ready || busy) return
    const body = Object.fromEntries(new FormData(event.currentTarget))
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
          403: 'Check the code and email address. The code may have expired.',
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
          {setup ? 'Create the first account on this installation. Your setup code is stored on the host.'
            : login ? 'Sign in to your ModuleX workspace.' : 'Use the email address your workspace owner invited.'}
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
      {!login && <div className="grid gap-2">
        <Label htmlFor="code">{setup ? 'Setup code' : 'Invitation code'}</Label>
        <Input disabled={!ready} id="code" name="code" type="password" autoComplete="off" maxLength={256}
          value={code} onChange={event => setCode(event.target.value)} required />
      </div>}
      {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
      <Button type="submit" disabled={!ready || busy} className="h-10 w-full bg-neutral-50 text-neutral-950 hover:bg-neutral-200">
        {actions[mode]}{busy ? <LoaderCircle className="animate-spin" /> : <ArrowRight />}
      </Button>
      {!setup && <a className="text-center text-sm text-neutral-400 hover:text-white"
        href={`/auth/${login ? 'sign-up' : 'login'}?redirect_url=${encodeURIComponent(returnTo)}`}>
        {login ? 'Have an invitation? Join a workspace' : 'Already have an account? Sign in'}
      </a>}
    </form>
  )
}
