import type { ReactNode } from 'react'
import { Dialog, Kbd } from '../ui'
import { MOD } from './TopBar'

const GROUPS: { title: string; rows: [ReactNode, string][] }[] = [
  {
    title: 'Anywhere',
    rows: [
      [<><Kbd>{MOD}</Kbd><Kbd>K</Kbd></>, 'Search or jump to…'],
      [<Kbd>?</Kbd>, 'Show these shortcuts'],
      [<><Kbd>G</Kbd><Kbd>H</Kbd></>, 'Go to Home'],
      [<><Kbd>G</Kbd><Kbd>I</Kbd></>, 'Go to Inbox'],
      [<><Kbd>G</Kbd><Kbd>M</Kbd></>, 'Go to Meenoes'],
      [<><Kbd>G</Kbd><Kbd>A</Kbd></>, 'Go to Action items'],
      [<><Kbd>G</Kbd><Kbd>L</Kbd></>, 'Go to Ledger'],
    ],
  },
  {
    title: 'Inbox',
    rows: [
      [<><Kbd>J</Kbd><Kbd>K</Kbd></>, 'Next / previous item'],
      [<Kbd>Enter</Kbd>, 'Open the item'],
      [<Kbd>A</Kbd>, 'Approve the recommendation'],
      [<Kbd>O</Kbd>, 'Object (writes a note)'],
      [<Kbd>T</Kbd>, 'Take over'],
    ],
  },
  {
    title: 'Tables and the Room',
    rows: [
      [<><Kbd>↑</Kbd><Kbd>↓</Kbd></>, 'Move between rows'],
      [<Kbd>Enter</Kbd>, 'Open the row'],
      [<><Kbd>{MOD}</Kbd><Kbd>Enter</Kbd></>, 'Send guidance in the Room'],
    ],
  },
]

export default function ShortcutsDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Dialog open={open} onClose={onClose} title="Keyboard shortcuts" size="lg">
      <div className="grid gap-x-8 gap-y-5 sm:grid-cols-2">
        {GROUPS.map((g) => (
          <section key={g.title}>
            <h3 className="mb-1.5 text-xs font-medium text-muted">{g.title}</h3>
            <dl className="divide-y divide-border">
              {g.rows.map(([keys, label], i) => (
                <div key={i} className="flex h-8 items-center justify-between gap-4">
                  <dt className="text-sm text-fg">{label}</dt>
                  <dd className="flex gap-0.5">{keys}</dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
      </div>
    </Dialog>
  )
}
