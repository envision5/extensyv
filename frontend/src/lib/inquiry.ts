import type { CardView } from '../types'

/** One block of a clerk's answer: a heading, a paragraph or a bullet, split into plain, bold and citation parts. */
export type Block =
  | { kind: 'h'; parts: Part[] }
  | { kind: 'p'; parts: Part[] }
  | { kind: 'li'; parts: Part[] }

export type Part = { text: string } | { text: string; bold: true } | { text: string; ref: true }

const BOLD = /\*\*([^*]+)\*\*/g
const REF = /\[((?:card|decision|mandate|ledger|discussion|doc:|related|constraints|costs|precedents)[^[\]\n]*)\]/g

/** Split one line into parts: `**bold**` and `[citation]`, everything else plain. Order is preserved. */
export function inline(line: string): Part[] {
  const marks: { at: number; end: number; part: Part }[] = []
  for (const m of line.matchAll(BOLD)) {
    marks.push({ at: m.index ?? 0, end: (m.index ?? 0) + m[0].length, part: { text: m[1], bold: true } })
  }
  for (const m of line.matchAll(REF)) {
    marks.push({ at: m.index ?? 0, end: (m.index ?? 0) + m[0].length, part: { text: m[1].trim(), ref: true } })
  }
  marks.sort((a, b) => a.at - b.at)
  const parts: Part[] = []
  let at = 0
  for (const mark of marks) {
    if (mark.at < at) continue // overlaps a mark already taken (bold inside a citation, say)
    if (mark.at > at) parts.push({ text: line.slice(at, mark.at) })
    parts.push(mark.part)
    at = mark.end
  }
  if (at < line.length) parts.push({ text: line.slice(at) })
  return parts.filter((p) => !('bold' in p) && !('ref' in p) ? p.text !== '' : true)
}

/** A clerk's answer as blocks: `## ` starts a heading, `- ` a bullet, everything else a paragraph. */
export function blocks(text: string): Block[] {
  const out: Block[] = []
  for (const raw of (text ?? '').split(/\r?\n/)) {
    const line = raw.trimEnd()
    if (!line.trim()) continue
    if (/^#{1,6}\s+/.test(line)) out.push({ kind: 'h', parts: inline(line.replace(/^#{1,6}\s+/, '')) })
    else if (/^[-*•]\s+/.test(line)) out.push({ kind: 'li', parts: inline(line.replace(/^[-*•]\s+/, '')) })
    else out.push({ kind: 'p', parts: inline(line) })
  }
  return out
}

/** The questions worth offering, in the order they help. The card decides which ones make sense. */
export function suggestions(card: CardView, t: (key: string) => string): string[] {
  const p = card.payload
  const keys: string[] = []
  if (p.card_type === 'disagreement') keys.push('inquiry.suggest.split')
  keys.push('inquiry.suggest.objection')
  if ((p.options_shown ?? []).some((o) => typeof o.amount === 'number')) keys.push('inquiry.suggest.cost')
  if (Object.values(card.blockers ?? {}).some((bs) => (bs ?? []).length > 0)) keys.push('inquiry.suggest.blockers')
  keys.push('inquiry.suggest.checked')
  keys.push('inquiry.suggest.documents')
  keys.push('inquiry.suggest.precedent')
  return [...new Set(keys)].slice(0, 4).map((k) => t(k))
}
