/* InterviewAI service worker: makes the app installable and lets the shell open offline.
 * API responses are never cached: they hold personal data (CVs, answers, reports) and must always be current. */
const VERSION = 'interviewai-v2'  // bump when a file under /icons/ changes: those are cached by name
const SHELL = ['/', '/offline.html', '/manifest.webmanifest', '/favicon.svg', '/icons/icon-192.png', '/icons/icon-512.png']

self.addEventListener('install', event => {
  event.waitUntil(caches.open(VERSION).then(cache => cache.addAll(SHELL)).then(() => self.skipWaiting()))
})

self.addEventListener('activate', event => {
  event.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(key => key !== VERSION).map(key => caches.delete(key))))
    .then(() => self.clients.claim()))
})

self.addEventListener('fetch', event => {
  const request = event.request
  const url = new URL(request.url)
  if (request.method !== 'GET' || url.origin !== self.location.origin || url.pathname.startsWith('/api/')) return

  if (request.mode === 'navigate') {
    // Network first so a deploy is picked up at once; offline, open the cached app or the offline page.
    event.respondWith(fetch(request)
      .then(response => {
        const copy = response.clone()
        caches.open(VERSION).then(cache => cache.put('/', copy))
        return response
      })
      .catch(() => caches.match('/').then(cached => cached || caches.match('/offline.html'))))
    return
  }

  if (url.pathname.startsWith('/assets/') || url.pathname.startsWith('/icons/')) {
    // Build assets have content hashes in their names, so a cached copy never goes stale; icons keep their
    // names, so a new icon needs a new VERSION above.
    event.respondWith(caches.match(request).then(cached => cached || fetch(request).then(response => {
      if (response.ok) {
        const copy = response.clone()
        caches.open(VERSION).then(cache => cache.put(request, copy))
      }
      return response
    })))
  }
})
