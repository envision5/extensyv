import { describe, expect, it } from 'vitest'
import { byKind, choosable, groupStations, hostOf, modelOk, numberOrNull, pickRows, ref, stationChoice, stationModels, toAdd, unref } from './ai'
import type { AiStation, CatalogModel, DiscoveredModel } from '../types'

const model = (over: Partial<CatalogModel> = {}): CatalogModel => ({
  id: 'm1', provider_id: 'p1', provider_name: 'Alpha', model_id: 'gpt-4o', kind: 'text', label: 'gpt-4o', enabled: true, user_selectable: false, options: {}, in_use: 0, ...over,
})

describe('model names', () => {
  it('accepts what the server accepts and nothing else', () => {
    for (const ok of ['', 'gpt-4o', 'llama3.1:8b', 'org/model@2024-01', 'claude-3.5-sonnet']) expect(modelOk(ok)).toBe(true)
    for (const bad of ['gpt 4o', 'x;drop', '-start', 'a'.repeat(201)]) expect(modelOk(bad)).toBe(false)
  })
})

describe('catalog references', () => {
  it('turns a catalog id into the setting the server stores and back, and leaves a plain name alone', () => {
    expect(ref('abc')).toBe('catalog:abc')
    expect(unref('catalog:abc')).toBe('abc')
    expect(unref('gpt-4o')).toBeNull()
  })
  it('offers only the models of one kind that are switched on', () => {
    const all = [model(), model({ id: 'm2', enabled: false }), model({ id: 'm3', kind: 'stt' }), model({ id: 'm4', kind: 'tts' })]
    expect(choosable(all, 'text').map((m) => m.id)).toEqual(['m1'])
    expect(choosable(all, 'stt').map((m) => m.id)).toEqual(['m3'])
  })
  it('keeps an older plain model name visible and says when a chosen model is gone', () => {
    const all = [model(), model({ id: 'off', enabled: false })]
    expect(stationChoice('', all)).toEqual({ selected: '', legacy: null, gone: false })
    expect(stationChoice('catalog:m1', all)).toEqual({ selected: 'catalog:m1', legacy: null, gone: false })
    expect(stationChoice('gpt-3.5', all)).toEqual({ selected: 'gpt-3.5', legacy: 'gpt-3.5', gone: false })
    expect(stationChoice('catalog:off', all).gone).toBe(true)
    expect(stationChoice('catalog:missing', all).gone).toBe(true)
  })
  it('groups the catalog by what each model is for, text first', () => {
    const g = byKind([model({ id: 'a', kind: 'tts' }), model({ id: 'b' }), model({ id: 'c', kind: 'stt' })])
    expect(g.map((x) => x.kind)).toEqual(['text', 'stt', 'tts'])
  })
})

describe('stations', () => {
  it('stores only the stations that have a model of their own, trimmed', () => {
    expect(stationModels({ card: ' catalog:m1 ', proposal: '', judge: '   ' })).toEqual({ card: 'catalog:m1' })
  })
  it('follows the order the server gives and skips empty groups', () => {
    const s = (name: string, group: AiStation['group']): AiStation => ({ name, group, model: '', default: 'm' })
    const g = groupStations([s('a', 'judges'), s('b', 'agents'), s('c', 'agents')], ['agents', 'formats', 'judges'])
    expect(g.map((x) => [x.group, x.stations.length])).toEqual([['agents', 2], ['judges', 1]])
  })
})

describe('numbers', () => {
  it('reads empty as the platform value and refuses what is out of range', () => {
    expect(numberOrNull('', 0, 2)).toBeNull()
    expect(numberOrNull('0.7', 0, 2)).toBe(0.7)
    expect(numberOrNull('3', 0, 2)).toBeUndefined()
    expect(numberOrNull('abc', 0, 2)).toBeUndefined()
  })
})

describe('choosing from what a provider has', () => {
  const found: DiscoveredModel[] = [
    { id: 'gpt-4o', kind: 'text', added: [] }, { id: 'whisper-1', kind: 'stt', added: [] }, { id: 'tts-1', kind: 'tts', added: ['tts'] },
    { id: 'text-embedding-3-small', kind: 'other', added: [] },
  ]
  it('starts with nothing picked and gives an unknown kind a sensible default to change', () => {
    const rows = pickRows(found)
    expect(rows.every((r) => !r.picked)).toBe(true)
    expect(rows.map((r) => r.kind)).toEqual(['text', 'stt', 'tts', 'text'])
    expect(toAdd(rows)).toEqual([])
  })
  it('adds only what was picked, with the kind chosen and the offer to members only for text', () => {
    const rows = pickRows(found).map((r) => (r.id === 'gpt-4o' ? { ...r, picked: true, offer: true } : r.id === 'whisper-1' ? { ...r, picked: true, offer: true } : r))
    expect(toAdd(rows)).toEqual([{ model_id: 'gpt-4o', kind: 'text', user_selectable: true }, { model_id: 'whisper-1', kind: 'stt' }])
  })
  it('leaves out a model that is already in the catalog as that kind, and lets the same one be added as another kind', () => {
    const rows = pickRows(found).map((r) => (r.id === 'tts-1' ? { ...r, picked: true } : r))
    expect(toAdd(rows)).toEqual([])
    expect(toAdd(rows.map((r) => (r.id === 'tts-1' ? { ...r, kind: 'text' as const } : r)))).toEqual([{ model_id: 'tts-1', kind: 'text' }])
  })
})

describe('addresses', () => {
  it('shows the host and never a path', () => {
    expect(hostOf('https://api.openai.com/v1')).toBe('api.openai.com')
    expect(hostOf('not a url')).toBe('not a url')
  })
})
