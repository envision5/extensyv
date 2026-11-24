import { keysFor } from './live'

describe('keysFor', () => {
  it('refreshes only the thread a message belongs to', () => {
    expect(keysFor({ type: 'message', decision_id: 'd1', meenoe_id: 'm1' })).toEqual([['messages', 'd1'], ['decision', 'd1']])
  })

  it('refreshes the inbox when a card is created', () => {
    expect(keysFor({ type: 'card_created', decision_id: 'd1' })).toContainEqual(['cards'])
  })

  it('ignores event types it does not know', () => {
    expect(keysFor({ type: 'something_else' })).toEqual([])
  })
})