import { describe, expect, it } from 'vitest'
import { blocks, inline, suggestions } from './inquiry'
import type { CardView } from '../types'

const card = (over: Partial<CardView> = {}, payload: Record<string, unknown> = {}): CardView => ({
  id: 'c1', decision_id: 'd1', extensyv_id: 'm1', extensyv_title: 'Q4', decision_title: 'Acme renewal', user_id: 'alice',
  card_type: 'recommendation', status: 'pending', iteration: 1, shown_at: '2026-01-01T10:00:00Z', viewed_at: null,
  response: null, response_option_id: null, response_at: null, user_note: null, decision_status: 'converging',
  blockers: {}, ...over,
  payload: {
    decision_id: 'd1', title: 'Acme renewal', card_type: 'recommendation', summary: 's', recommendation: 'Approve',
    recommended_option_id: 'a', confidence: 0.8, strongest_objection: 'o', stakes: 'medium', reversible: false,
    deadline: '2026-01-02T10:00:00Z', options: [], options_shown: [], factions: [], escalations: [],
    convergence: { score: 0.9, reason: 'ok', converged: true }, iteration: 1, ...payload,
  } as CardView['payload'],
})

describe('inline', () => {
  it('marks bold and citations and leaves the rest alone', () => {
    expect(inline('The card says **no** [card].')).toEqual([
      { text: 'The card says ' }, { text: 'no', bold: true }, { text: ' ' }, { text: 'card', ref: true },
      { text: '.' },
    ])
  })
  it('keeps a citation that carries a document name and chunk', () => {
    expect(inline('see [doc: acme-msa.pdf, chunk 3]')).toEqual([
      { text: 'see ' }, { text: 'doc: acme-msa.pdf, chunk 3', ref: true },
    ])
  })
  it('does not treat an ordinary bracket as a citation', () => {
    expect(inline('[see note]')).toEqual([{ text: '[see note]' }])
  })
  it('leaves an unmatched marker as text', () => {
    expect(inline('**unclosed')).toEqual([{ text: '**unclosed' }])
  })
})

describe('blocks', () => {
  it('separates paragraphs and bullets, dropping blank lines', () => {
    const b = blocks('One.\n\n- two\n- three\n\nFour.')
    expect(b.map((x) => x.kind)).toEqual(['p', 'li', 'li', 'p'])
    expect(b[2].parts).toEqual([{ text: 'three' }])
  })
  it('reads a markdown heading as a heading, not as hashes in the text', () => {
    const b = blocks('## Her reason\nDana argues the floor is needed.\n### What it costs')
    expect(b.map((x) => x.kind)).toEqual(['h', 'p', 'h'])
    expect(b[0].parts).toEqual([{ text: 'Her reason' }])
    expect(b[2].parts).toEqual([{ text: 'What it costs' }])
  })
})

describe('suggestions', () => {
  const t = (k: string) => k
  it('leads with the split when the agents disagreed, and offers the cost only when there is a price', () => {
    const split = suggestions(card({}, { card_type: 'disagreement' }), t)
    expect(split[0]).toBe('inquiry.suggest.split')
    expect(split).not.toContain('inquiry.suggest.cost')
    expect(split).toHaveLength(4)
    expect(new Set(split).size).toBe(split.length)
  })
  it('offers the cost question and the missing-approval question when they apply', () => {
    const s = suggestions(card({ blockers: { a: ['Waiting for legal sign-off'] } },
      { options_shown: [{ id: 'a', label: 'Acme', amount: 240000 }] }), t)
    expect(s).toContain('inquiry.suggest.cost')
    expect(s).toContain('inquiry.suggest.blockers')
    expect(s).not.toContain('inquiry.suggest.split')
    expect(s.length).toBeLessThanOrEqual(4)
  })
})
