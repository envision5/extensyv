/** Pure helpers for the Models and voice screen and the agent model picker, so the screens and their tests agree with what the server
 * accepts (services/ai_catalog.py, services/ai_settings.py). */
import type { AiStation, CatalogModel, DiscoveredModel, ModelItemInput, ModelKind, StationGroup } from '../types'

export const MODEL_RE = /^[A-Za-z0-9][A-Za-z0-9_.:/@+-]{0,199}$/
export const LANG_RE = /^[a-z]{2,3}(-[A-Za-z]{2,4})?$/
export const VOICE_RE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$/

/** A model name the server will accept, or empty (use the default). */
export const modelOk = (v: string): boolean => v.trim() === '' || MODEL_RE.test(v.trim())

// ----------------------------------------------------------------------------------------------- catalog references
const PREFIX = 'catalog:'
/** How the server stores "this catalog model" in a station's setting. Anything else is an older plain model name. */
export const ref = (id: string): string => PREFIX + id
export const unref = (v: string): string | null => (v.startsWith(PREFIX) ? v.slice(PREFIX.length) : null)

/** The models of one kind that can be chosen for something now: switched on, in the order the administrator added them. */
export const choosable = (models: CatalogModel[], kind: ModelKind): CatalogModel[] => models.filter((m) => m.kind === kind && m.enabled)

/** What a station's select shows: its catalog model, or the older plain name (kept visible so nothing changes unseen), or the default. */
export function stationChoice(value: string, models: CatalogModel[]): { selected: string; legacy: string | null; gone: boolean } {
  if (!value) return { selected: '', legacy: null, gone: false }
  const id = unref(value)
  if (id === null) return { selected: value, legacy: value, gone: false }
  const m = models.find((x) => x.id === id)
  return { selected: value, legacy: null, gone: !m || !m.enabled }
}

// ----------------------------------------------------------------------------------------------- stations
/** The stations that have a model of their own, trimmed. This is the whole map the server stores. */
export function stationModels(inputs: Record<string, string>): Record<string, string> {
  return Object.fromEntries(Object.entries(inputs).map(([k, v]) => [k, v.trim()] as const).filter(([, v]) => v !== ''))
}

export function stationInputs(stations: AiStation[]): Record<string, string> {
  return Object.fromEntries(stations.map((s) => [s.name, s.model]))
}

export function groupStations(stations: AiStation[], order: StationGroup[]): { group: StationGroup; stations: AiStation[] }[] {
  return order.map((group) => ({ group, stations: stations.filter((s) => s.group === group) })).filter((g) => g.stations.length > 0)
}

/** "" is "not set" (null, the platform's value); a number in range is a value; anything else is undefined (not valid yet). */
export function numberOrNull(s: string, low: number, high: number): number | null | undefined {
  if (!s.trim()) return null
  const n = Number(s)
  return Number.isFinite(n) && n >= low && n <= high ? n : undefined
}

// ----------------------------------------------------------------------------------------------- picking from what a provider has
export interface PickRow {
  id: string
  /** what it will be added as; the provider's guess to start with */
  kind: ModelKind
  picked: boolean
  offer: boolean
  /** the kinds it is already in the catalog as */
  added: ModelKind[]
  guess: DiscoveredModel['kind']
}

/** One row per model the provider reported. Nothing is picked to start with: the administrator chooses. */
export function pickRows(found: DiscoveredModel[]): PickRow[] {
  return found.map((m) => ({ id: m.id, kind: m.kind === 'other' ? 'text' : m.kind, picked: false, offer: false, added: m.added, guess: m.kind }))
}

/** The request to add what was picked. A model already in the catalog as that kind is left out. */
export function toAdd(rows: PickRow[]): ModelItemInput[] {
  return rows.filter((r) => r.picked && !r.added.includes(r.kind))
    .map((r) => ({ model_id: r.id, kind: r.kind, ...(r.kind === 'text' && r.offer ? { user_selectable: true } : {}) }))
}

export const KIND_ORDER: ModelKind[] = ['text', 'stt', 'tts']
export function byKind(models: CatalogModel[]): { kind: ModelKind; models: CatalogModel[] }[] {
  return KIND_ORDER.map((kind) => ({ kind, models: models.filter((m) => m.kind === kind) })).filter((g) => g.models.length > 0)
}

/** A short line for a provider's address: the host, never a path or a key. */
export function hostOf(url: string): string {
  try { return new URL(url).host } catch { return url }
}
