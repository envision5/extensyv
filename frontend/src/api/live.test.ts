import { keysFor } from './live'

describe('keysFor', () => {
  it('refreshes only the thread a message belongs to', () => {
    expect(keysFor({ type: 'message', decision_id: 'd1', extensyv_id: 'm1' })).toEqual([['messages', 'd1'], ['decision', 'd1']])
  })

  it('refreshes the inbox when a card is created', () => {
    expect(keysFor({ type: 'card_created', decision_id: 'd1' })).toContainEqual(['cards'])
  })

  it('refreshes the format view and the outcome when an outcome is ready', () => {
    const keys = keysFor({ type: 'outcome_ready', extensyv_id: 'm1' })
    expect(keys).toContainEqual(['outcome', 'm1'])
    expect(keys).toContainEqual(['format', 'm1'])
  })

  it('refreshes the ledger when a live conversation is recommended', () => {
    expect(keysFor({ type: 'live_conversation_recommended', extensyv_id: 'm1' })).toContainEqual(['ledger'])
  })

  it('ignores event types it does not know', () => {
    expect(keysFor({ type: 'something_else' })).toEqual([])
  })
})