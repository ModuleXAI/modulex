'use client'

import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { ArrowLeft, ChevronRight, Copy, UserPlus } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { createClientHeaders } from '@/lib/auth/client-utils'

type Person = { id: string; email: string; workspaces: string[]; active: boolean; admin: boolean }
type Invite = Pick<Person, 'id' | 'email' | 'workspaces'> & { expires: string }
type Directory = {
  users: Person[]
  pending: Invite[]
  workspaces: { id: string; name: string }[]
}

async function request<T>(path: string, method = 'GET', body?: object): Promise<T> {
  const result = await fetch('/backend/local/' + path, {
    method, credentials: 'same-origin', cache: 'no-store',
    headers: await createClientHeaders({ includeOrganization: false }),
    body: body ? JSON.stringify(body) : undefined,
  })
  const data = await result.json()
  if (!result.ok) {
    throw new Error(typeof data.detail === 'string' ? data.detail : 'Check the email and workspace selection.')
  }
  return data as T
}

export function TeamSettingsContent() {
  const [data, setData] = useState<Directory>()
  const [filter, setFilter] = useState('')
  const [editor, setEditor] = useState<Person | null>(null)
  const [link, setLink] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const reload = useCallback((signal?: AbortSignal) =>
    request<Directory>('users').then(users => {
      if (signal?.aborted) return
      setData(users)
      setError('')
    }, () => {
      if (!signal?.aborted) setError('Unable to load users. Close Settings and try again.')
    }), [])

  useEffect(() => {
    const controller = new AbortController()
    void reload(controller.signal)
    return () => controller.abort()
  }, [reload])

  function back() {
    setEditor(null)
    setLink('')
    setError('')
    void reload()
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!editor || busy) return
    setBusy(true)
    setError('')
    try {
      const { id, workspaces, active, email } = editor
      if (id) {
        await request('users/' + id, 'PUT', { workspaces, active })
        toast.success('Access updated')
        setEditor(null)
      } else {
        const invitation = await request<{ token: string }>('invitations', 'POST', { email, workspaces })
        setLink(location.origin + '/auth/activate#invite=' + encodeURIComponent(invitation.token))
      }
      await reload()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save changes.')
    } finally {
      setBusy(false)
    }
  }

  async function cancel(id: string) {
    setBusy(true)
    try {
      await request('invitations/' + id, 'DELETE')
      await reload()
      toast.success('Invitation canceled')
    } catch {
      setError('Unable to cancel this invitation. Refresh the list.')
    } finally {
      setBusy(false)
    }
  }

  const notice = error && <p role="alert" className="text-sm text-red-500">{error}</p>
  if (!data) return notice || <p className="text-sm text-muted-foreground">Loading users…</p>

  if (editor && link) return (
    <div className="flex flex-col gap-4 overflow-auto">
      <h3 className="font-medium">Share the invitation</h3>
      <p className="break-words text-sm text-muted-foreground">
        Send this link privately to {editor.email}. It works once and expires in 24 hours.
        ModuleX does not send email. You can only copy this link now.
      </p>
      <Input aria-label="Invitation link" value={link} readOnly onFocus={e => e.currentTarget.select()} />
      <div className="flex justify-end gap-2">
        <Button variant="outline" onClick={back}>Done</Button>
        <Button onClick={async () => {
          try { await navigator.clipboard.writeText(link); toast.success('Invitation link copied') }
          catch { toast.error('Select and copy the link above.') }
        }}><Copy size={14} /> Copy link</Button>
      </div>
    </div>
  )

  if (editor) return (
    <form className="flex min-h-0 flex-1 flex-col gap-3" onSubmit={save}>
      <div className="flex items-center gap-2">
        <Button type="button" disabled={busy} size="icon" variant="ghost" aria-label="Back to users" onClick={back}>
          <ArrowLeft size={16} />
        </Button>
        <h3 className="text-sm font-medium">{editor.id ? 'Edit access' : 'Invite user'}</h3>
      </div>
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto pr-1">
        <div className="grid gap-2">
          <Label htmlFor="user-email">Email</Label>
          <Input id="user-email" type="email" required disabled={busy || !!editor.id}
            value={editor.email} onChange={e => setEditor({ ...editor, email: e.target.value })} />
        </div>
        <fieldset disabled={busy} className="grid gap-1">
          <legend className="mb-1 text-sm font-medium">Workspace access</legend>
          <p className="mb-2 text-xs text-muted-foreground">
            Users can edit workflows and use shared connections in selected workspaces.
          </p>
          {data.workspaces.map(space => (
            <label key={space.id} className="flex cursor-pointer items-center gap-2 rounded-md p-2 text-sm hover:bg-fill-2">
              <input type="checkbox" checked={editor.workspaces.includes(space.id)}
                onChange={e => setEditor({ ...editor, workspaces: e.target.checked
                  ? [...editor.workspaces, space.id] : editor.workspaces.filter(id => id !== space.id) })} />
              <span className="break-all">{space.name}</span>
            </label>
          ))}
        </fieldset>
        {editor.id && (
          <label className="flex cursor-pointer items-center gap-2 border-t border-fill-2 pt-3 text-sm">
            <input type="checkbox" disabled={busy} checked={editor.active}
              onChange={e => setEditor({ ...editor, active: e.target.checked })} />
            Account enabled
          </label>
        )}
        {editor.id && (!editor.active || !editor.workspaces.length) &&
          <p className="text-sm text-amber-600">Saving will sign this user out and revoke their personal API keys.</p>}
      </div>
      {notice}
      <div className="flex justify-end gap-2">
        <Button disabled={busy} variant="outline" type="button" onClick={back}>Cancel</Button>
        <Button disabled={busy || (!editor.id && !editor.workspaces.length)} type="submit">
          {busy ? 'Saving…' : editor.id ? 'Save changes' : 'Create invitation'}
        </Button>
      </div>
    </form>
  )

  const matches = (person: Person | Invite) => person.email.includes(filter.trim().toLowerCase())
  const users = data.users.filter(matches)
  const pending = data.pending.filter(matches)
  const names = (person: Person | Invite) => data.workspaces.filter(s => person.workspaces.includes(s.id))
    .map(s => s.name).join(', ') || 'No workspace access'
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <div className="flex items-center gap-2">
        <Input type="search" aria-label="Filter users" placeholder="Filter users…" value={filter}
          onChange={e => setFilter(e.target.value)} className="min-w-0 flex-1" />
        <Button size="sm" onClick={() => {
          setError('')
          setEditor({ id: '', email: '', workspaces: [], active: true, admin: false })
        }}><UserPlus size={15} /> Invite user</Button>
      </div>
      {notice}
      <div className="min-h-0 flex-1 overflow-auto">
        <div className="divide-y divide-fill-2 font-sans text-sm">
          {users.map(person => (
            <button key={person.id} type="button" disabled={person.admin}
              onClick={() => { setError(''); setEditor(person) }}
              className="flex w-full items-center gap-3 px-2 py-3 text-left enabled:hover:bg-fill-2">
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">{person.email}</span>
                <span className="block truncate text-xs text-muted-foreground">{names(person)}</span>
              </span>
              <span className="text-xs text-muted-foreground">
                {person.admin ? 'Admin' : !person.active ? 'Disabled' : person.workspaces.length ? 'User' : 'No access'}
              </span>
              {!person.admin && <ChevronRight size={14} />}
            </button>
          ))}
          {pending.map(inv => (
            <div key={inv.id} className="flex items-center gap-2 p-2">
              <div className="min-w-0 flex-1">
                <p className="truncate">{inv.email}</p>
                <p className="truncate text-xs text-muted-foreground">{names(inv)}</p>
                <p className="text-xs text-muted-foreground">Pending · Expires {new Date(inv.expires).toLocaleString()}</p>
              </div>
              <Button disabled={busy} size="sm" variant="outline" onClick={() => cancel(inv.id)}>Cancel invite</Button>
            </div>
          ))}
          {!users.length && !pending.length && <p className="py-5 text-center text-muted-foreground">No matching users</p>}
        </div>
      </div>
    </div>
  )
}
