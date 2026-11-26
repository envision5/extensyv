/** What kind of failure an error is, so every screen explains it the same way. Pure: it only reads `status`,
 *  which `ApiError` carries (0 means the request never reached the server). */
export type ErrorKind = 'network' | 'forbidden' | 'missing' | 'server' | 'other'

export function errorKind(error: unknown): ErrorKind {
  const status = (error as { status?: unknown } | null | undefined)?.status
  if (typeof status !== 'number') return error instanceof TypeError ? 'network' : 'other'
  if (status === 0) return 'network'
  if (status === 403) return 'forbidden'
  if (status === 404 || status === 410) return 'missing'
  if (status >= 500) return 'server'
  return 'other'
}
