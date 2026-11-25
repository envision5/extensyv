import fs from 'node:fs'
import path from 'node:path'

/** Flattened keys of one language: area (file name), every subtree and every leaf. Plural suffixes are folded
 * (a_one / a_other also count as a). Used by the locale tests. */
export function localeKeys(dir: string): Set<string> {
  const out = new Set<string>()
  const add = (obj: Record<string, unknown>, prefix: string) => {
    for (const [k, v] of Object.entries(obj)) {
      const key = `${prefix}.${k}`
      out.add(key)
      if (v && typeof v === 'object') add(v as Record<string, unknown>, key)
      else out.add(key.replace(/_(zero|one|two|few|many|other)$/, ''))
    }
  }
  for (const f of fs.readdirSync(dir)) {
    if (!f.endsWith('.json')) continue
    const area = f.replace(/\.json$/, '')
    out.add(area)
    add(JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8')), area)
  }
  return out
}
