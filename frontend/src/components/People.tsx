import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import { Avatar } from './ui'

/** The organization's directory: the active members you can invite. Admins manage it under Admin, Members. */
export default function People() {
  const users = useQuery({ queryKey: ['users'], queryFn: api.users })
  if (!users.data?.length) return null
  return (
    <ul className="grid gap-x-8 sm:grid-cols-2">
      {users.data.map((u) => (
        <li key={u.id} className="flex items-center gap-4 border-b border-rule py-2">
          <Avatar name={u.name} />
          <div className="min-w-0 flex-1">
            <div className="truncate text-body font-medium text-ink">{u.name}</div>
            <div className="truncate text-caption text-muted">{u.title || '—'}{u.roles.length > 0 && ` · ${u.roles.join(', ')}`}</div>
          </div>
        </li>
      ))}
    </ul>
  )
}