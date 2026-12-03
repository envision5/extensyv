import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Dialog, Kbd } from '../ui'
import { MOD } from './TopBar'

/** Titles and labels are keys under shell.keys. */
const GROUPS: { title: string; rows: [ReactNode, string][] }[] = [
  {
    title: 'anywhere',
    rows: [
      [<><Kbd>{MOD}</Kbd><Kbd>K</Kbd></>, 'search'],
      [<Kbd>?</Kbd>, 'show'],
      [<><Kbd>G</Kbd><Kbd>H</Kbd></>, 'goHome'],
      [<><Kbd>G</Kbd><Kbd>I</Kbd></>, 'goInbox'],
      [<><Kbd>G</Kbd><Kbd>M</Kbd></>, 'goExtensyvs'],
      [<><Kbd>G</Kbd><Kbd>A</Kbd></>, 'goActions'],
      [<><Kbd>G</Kbd><Kbd>L</Kbd></>, 'goLedger'],
    ],
  },
  {
    title: 'inbox',
    rows: [
      [<><Kbd>J</Kbd><Kbd>K</Kbd></>, 'next'],
      [<Kbd>Enter</Kbd>, 'openItem'],
      [<Kbd>A</Kbd>, 'approve'],
      [<Kbd>O</Kbd>, 'object'],
      [<Kbd>T</Kbd>, 'takeover'],
    ],
  },
  {
    title: 'tables',
    rows: [
      [<><Kbd>↑</Kbd><Kbd>↓</Kbd></>, 'rows'],
      [<Kbd>Enter</Kbd>, 'openRow'],
      [<><Kbd>{MOD}</Kbd><Kbd>Enter</Kbd></>, 'guidance'],
    ],
  },
]

export default function ShortcutsDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { t } = useTranslation()
  const k = (key: string) => t(`shell.keys.${key}`)
  return (
    <Dialog open={open} onClose={onClose} title={t('shell.shortcuts')} size="lg">
      <div className="grid gap-x-8 gap-y-5 sm:grid-cols-2">
        {GROUPS.map((g) => (
          <section key={g.title}>
            <h3 className="mb-1.5 text-xs font-medium text-muted">{k(g.title)}</h3>
            <dl className="divide-y divide-border">
              {g.rows.map(([keys, label], i) => (
                <div key={i} className="flex h-8 items-center justify-between gap-4">
                  <dt className="text-sm text-fg">{k(label)}</dt>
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
