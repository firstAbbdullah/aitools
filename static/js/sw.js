// منجزي بدون إنترنت: the pages the teacher opened and their files stay on the device. Pages come from the network
// first (the cached copy only when there is none); /static files carry ?v= and never change, so they come from the cache.
// Data requests are left to offline.js in the page, which keeps them and queues attendance and notes.
const PAGES = 'mj-pages-v2', FILES = 'mj-files-v2';

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (k.startsWith('mj-') && ![PAGES, FILES, 'mj-data'].includes(k)) await caches.delete(k);
  await self.clients.claim();
})()));

const OFFLINE = `<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>بدون إنترنت · منجزي</title><body style="font-family:system-ui,sans-serif;background:#F7F5F0;color:#1d2b24;display:grid;place-items:center;min-height:90vh;margin:0;padding:20px;text-align:center">
<div><h1 style="font-size:22px">لا يوجد اتصال بالإنترنت</h1><p>هذه الصفحة لم تُفتح من قبل على هذا الجهاز. تقدر تحضّر الغياب وتسجّل الملاحظات من «صفوفي».</p>
<p><a href="/classes" style="color:#164E3B;font-weight:700">افتح صفوفي</a></p></div></body></html>`;

self.addEventListener('message', e => {
  if (e.data && e.data.type === 'keep') e.waitUntil(keep(e.data.urls || []));
  if (e.data && e.data.type === 'clear') e.waitUntil(Promise.all([PAGES, FILES, 'mj-data'].map(k => caches.delete(k))));
});

async function keep(urls) {  // the files of a page that loaded before this worker was in charge
  const c = await caches.open(FILES);
  await Promise.all(urls.filter(u => new URL(u).pathname.startsWith('/static/')).map(async u => {
    if (await c.match(u)) return;
    try { const r = await fetch(u); if (r.ok) await c.put(u, r); } catch { /* next time */ }
  }));
}

self.addEventListener('fetch', e => {
  const req = e.request, url = new URL(req.url);
  if (req.method !== 'GET' || url.origin !== location.origin) return;
  if (req.mode === 'navigate') {
    if (/^\/(auth|admin|login|logout|q\/)/.test(url.pathname)) return;
    e.respondWith((async () => {
      try {
        const r = await fetch(req);
        if (r.ok && !r.redirected && (r.headers.get('content-type') || '').includes('text/html')) {
          const c = await caches.open(PAGES); await c.put(url.pathname, r.clone());
        }
        return r;
      } catch {
        const c = await caches.open(PAGES);
        return (await c.match(url.pathname)) || new Response(OFFLINE, {headers: {'Content-Type': 'text/html; charset=utf-8'}});
      }
    })());
    return;
  }
  if (url.pathname.startsWith('/static/')) {
    e.respondWith((async () => {
      const c = await caches.open(FILES), hit = await c.match(req);
      const versioned = url.search.includes('v=');
      if (hit && versioned) return hit;  // a ?v= link never changes
      const fresh = fetch(req).then(r => { if (r.ok) c.put(req, r.clone()); return r; });
      if (hit) { e.waitUntil(fresh.catch(() => {})); return hit; }  // unversioned (pictures, fonts): kept, then refreshed
      return fresh;
    })());
  }
});
