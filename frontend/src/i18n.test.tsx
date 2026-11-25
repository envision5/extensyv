import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterEach, describe, expect, it } from 'vitest'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import i18n, { LANG_KEY, setLanguage } from './i18n'
import { localeKeys } from './i18n.keys'
import { UserMenu } from './components/shell/Sidebar'
import { money, relTime } from './lib/format'
import type { Me } from './types'

const here = path.dirname(fileURLToPath(import.meta.url))
const AREAS = fs.readdirSync(path.join(here, 'locales/en')).map((f) => f.replace(/\.json$/, ''))

/** Every string literal that names a key ('area.path'), and every template key's static prefix (`area.path.${x}`). */
function scan() {
  const keys = new Set<string>()
  const prefixes = new Set<string>()
  const lit = new RegExp(`['\`]((?:${AREAS.join('|')})\\.[\\w.-]+)['\`]`, 'g')
  const tpl = new RegExp(`\`((?:${AREAS.join('|')})\\.[\\w.-]*?)\\.?\\$\\{`, 'g')
  const walk = (dir: string) => {
    for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
      const p = path.join(dir, e.name)
      if (e.isDirectory()) { if (e.name !== 'locales') walk(p); continue }
      if (!/\.tsx?$/.test(e.name) || /\.test\.tsx?$/.test(e.name) || e.name === 'i18n.keys.ts') continue
      const src = fs.readFileSync(p, 'utf8')
      for (const m of src.matchAll(lit)) if (!/\.(ts|tsx|json|css)$/.test(m[1])) keys.add(m[1])
      for (const m of src.matchAll(tpl)) prefixes.add(m[1].replace(/\.$/, ''))
    }
  }
  walk(here)
  return { keys, prefixes }
}

describe('locale files', () => {
  const en = localeKeys(path.join(here, 'locales/en'))
  const es = localeKeys(path.join(here, 'locales/es'))
  const { keys, prefixes } = scan()

  it('define every key the code uses, in English and Spanish', () => {
    const missingEn = [...keys].filter((k) => !en.has(k))
    const missingEs = [...keys].filter((k) => !es.has(k))
    expect(missingEn).toEqual([])
    expect(missingEs).toEqual([])
  })

  it('define the subtree behind every computed key', () => {
    expect([...prefixes].filter((p) => !en.has(p))).toEqual([])
    expect([...prefixes].filter((p) => !es.has(p))).toEqual([])
  })

  it('have the same keys in both languages', () => {
    expect([...en].filter((k) => !es.has(k))).toEqual([])
    expect([...es].filter((k) => !en.has(k))).toEqual([])
  })
})

const ME: Me = {
  user: { id: 'alice', name: 'Alice Chen', title: 'VP Operations', email: 'alice@acme.example', status: 'active' },
  org: { id: 'acme', name: 'Acme Corp', slug: 'acme' },
  membership: { role: 'owner', functional_roles: [] },
  orgs: [], csrf_token: 'x', session: { method: 'dev', expires_at: '2030-01-01T00:00:00Z', idle_minutes: 60 },
}

function NavLabel() {
  const { t } = useTranslation()
  return <span data-testid="label">{t('nav.actionItems')}</span>
}

describe('language switch', () => {
  afterEach(() => { act(() => setLanguage('en')); localStorage.removeItem(LANG_KEY) })

  it('switches to Spanish from the user menu, persists it, and relabels the UI', async () => {
    const qc = new QueryClient()
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter><NavLabel /><UserMenu me={ME} rail={false} onShortcuts={() => {}} /></MemoryRouter>
      </QueryClientProvider>,
    )
    expect(screen.getByTestId('label')).toHaveTextContent('Action items')
    await userEvent.click(screen.getByTestId('user-menu'))
    await userEvent.click(await screen.findByTestId('lang-es'))
    expect(i18n.resolvedLanguage).toBe('es')
    expect(localStorage.getItem(LANG_KEY)).toBe('es')
    expect(document.documentElement.lang).toBe('es')
    expect(screen.getByTestId('label')).toHaveTextContent('Tareas')
  })

  it('formats numbers, money and relative time in the active locale', () => {
    act(() => setLanguage('es'))
    expect(money(240000)).toMatch(/240\s?mil/)
    expect(relTime(new Date(Date.now() + 3 * 86_400_000).toISOString())).toMatch(/dentro de 3 d/)
    act(() => setLanguage('en'))
    expect(money(240000)).toBe('$240k')
  })
})
