import { useQueryClient } from '@tanstack/react-query'
/** What changes when a poll, a course or a signature request does: its own lists, the flows that wait on it, the ledger. */
export function useRefreshFollowups() {
  const qc = useQueryClient()
  return () => {
    for (const k of ['followups', 'my-followups', 'flows', 'outcome', 'format', 'ledger', 'extensyv', 'extensyvs']) qc.invalidateQueries({ queryKey: [k] })
  }
}
