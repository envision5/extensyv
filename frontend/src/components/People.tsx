import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import { Avatar } from './ui'

/** The organization's directory: the active members you can invite. Admins manage it under Admin → Members. */
export default function People() {
  const users = useQuery({ queryKey: ['users'], queryFn: api.users })
  if (!users.data?.length) return null
  return (
    <ul className="mt-3 divide-y divide-slate-100 rounded-xl bg-white ring-1 ring-slate-200">
      {users.data.map((u) => (
        <li key={u.id} className="flex items-center gap-3 px-4 py-3">
          <Avatar name={u.name} />
          <div className="min-w-0 flex-1">
            <div className="truncate text-sm font-medium text-slate-900">{u.name}</div>
            <div className="truncate text-xs text-slate-500">{u.title || '—'}{u.roles.length > 0 && ` · ${u.roles.join(', ')}`}</div>
          </div>
        </li>
      ))}
    </ul>
  )
}
