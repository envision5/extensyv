import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import { Avatar, Button, ErrorNote, Field, Input } from './ui'

/** The people in this prototype (a simple session, no passwords). Pick one, or add someone. */
export default function People({ onPick }: { onPick?: (id: string) => void }) {
  const qc = useQueryClient()
  const users = useQuery({ queryKey: ['users'], queryFn: api.users })
  const [name, setName] = useState('')
  const [title, setTitle] = useState('')
  const [legal, setLegal] = useState(false)
  const add = useMutation({
    mutationFn: () => {
      const id = name.trim().toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 40)
      return api.createUser({ id, name: name.trim(), title: title.trim(), roles: legal ? ['legal'] : [] })
    },
    onSuccess: (u) => {
      qc.invalidateQueries({ queryKey: ['users'] })
      setName(''); setTitle(''); setLegal(false)
      onPick?.(u.id)
    },
  })

  return (
    <div className="mt-6 space-y-6">
      {users.data && users.data.length > 0 && (
        <ul className="divide-y divide-slate-100 rounded-xl bg-white ring-1 ring-slate-200">
          {users.data.map((u) => (
            <li key={u.id} className="flex items-center gap-3 px-4 py-3">
              <Avatar name={u.name} />
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium text-slate-900">{u.name}</div>
                <div className="truncate text-xs text-slate-500">{u.title || '—'}{u.roles.length > 0 && ` · ${u.roles.join(', ')}`}</div>
              </div>
              {onPick && <Button size="sm" data-testid={`pick-${u.id}`} onClick={() => onPick(u.id)}>Act as {u.name.split(' ')[0]}</Button>}
            </li>
          ))}
        </ul>
      )}
      <form
        className="space-y-3 rounded-xl bg-white p-4 ring-1 ring-slate-200"
        onSubmit={(e) => { e.preventDefault(); if (name.trim()) add.mutate() }}
      >
        <h3 className="text-sm font-semibold text-slate-800">Add a person</h3>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Name"><Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Dana Whitfield" /></Field>
          <Field label="Title"><Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Head of Finance" /></Field>
        </div>
        <label className="flex items-center gap-2 text-sm text-slate-600">
          <input type="checkbox" checked={legal} onChange={(e) => setLegal(e.target.checked)} />
          Can give legal sign-off
        </label>
        <ErrorNote error={add.error} />
        <Button type="submit" variant="primary" disabled={!name.trim() || add.isPending}>Add person</Button>
      </form>
    </div>
  )
}
