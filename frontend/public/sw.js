/* Extensyv service worker: shows a push notification and opens the item it is about.
   The payload is only ever a title and a path; the push service sees ciphertext. */
self.addEventListener('push', (event) => {
  let data = {}
  try { data = event.data ? event.data.json() : {} } catch { data = {} }
  const title = typeof data.title === 'string' && data.title ? data.title : 'Extensyv'
  event.waitUntil(self.registration.showNotification(title, {
    body: 'Open Extensyv to respond.',
    tag: data.ping_id || 'extensyv',
    data: { path: typeof data.path === 'string' ? data.path : '/' },
  }))
})
self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const target = event.notification.data && event.notification.data.path ? event.notification.data.path : '/'
  event.waitUntil((async () => {
    const all = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
    for (const c of all) {
      if ('focus' in c) { await c.focus(); if ('navigate' in c) await c.navigate(target); return }
    }
    await self.clients.openWindow(target)
  })())
})
