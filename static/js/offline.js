// منجزي كتطبيق: the service worker, offline data, the outbox and the install button.
// Without internet: the classes, rosters, attendance, notes, timetable and calendar answer from the last copy kept on the
// device; attendance and behaviour notes taken meanwhile wait in an outbox (localStorage) and are sent when it is back.
(() => {
  const net = window.fetch.bind(window);  // already carries the CSRF token
  const DATA = 'mj-data', BOX = 'mj-outbox';
  const READS = /^\/(profile\/question-bank|profile\/timetable|api\/school-calendar|profile\/classes\/\d+\/(students|attendance|notes))$/;
  const ATT = /^\/profile\/classes\/(\d+)\/attendance\/(\d{4}-\d\d-\d\d)$/, NOTES = /^\/profile\/classes\/(\d+)\/notes$/;
  const toast = (t, k) => window.platformToast && window.platformToast(t, k);
  const json = (o, status = 200) => new Response(JSON.stringify(o), {status, headers: {'Content-Type': 'application/json'}});
  const outbox = () => { try { return JSON.parse(localStorage.getItem(BOX) || '[]'); } catch { return []; } };
  const store = list => { try { localStorage.setItem(BOX, JSON.stringify(list)); } catch { /* full */ } badge(); };
  const hasCache = 'caches' in window;
  let warned = 0;
  // what is kept on the device is one account's: another account signing in on it starts clean
  const me = (document.querySelector('meta[name="mj-user"]') || {}).content || '';
  let owner = '';
  try { owner = localStorage.getItem('mj-owner') || ''; } catch { /* */ }
  const ready = (async () => {
    if (owner === me) return;
    try { localStorage.removeItem(BOX); localStorage.removeItem('mj-timetable'); localStorage.setItem('mj-owner', me); } catch { /* */ }
    if (hasCache) { try { for (const k of await caches.keys()) if (k.startsWith('mj-')) await caches.delete(k); } catch { /* */ } }
  })();

  // ---------- the status chip: offline, and what waits to be sent ----------
  function badge() {
    let el = document.getElementById('mj-net');
    const n = outbox().length, off = !navigator.onLine;
    if (!n && !off) { if (el) el.remove(); return; }
    if (!el) { el = document.createElement('div'); el.id = 'mj-net'; el.className = 'mj-net'; el.setAttribute('role', 'status'); document.body.appendChild(el); }
    const wait = n ? (n === 1 ? 'تغيير واحد ينتظر الإرسال' : n === 2 ? 'تغييران ينتظران الإرسال' : `${n} تغييرات تنتظر الإرسال`) : '';
    el.classList.toggle('off', off);
    el.textContent = off ? `بدون إنترنت${wait ? ' · ' + wait : ': التحضير والملاحظات تُحفظ في جهازك'}` : `جارٍ الإرسال… ${wait}`;
  }

  async function keepData(key, res) {
    if (!hasCache) return;
    try { const c = await caches.open(DATA); await c.put(key, res); } catch { /* */ }
  }
  async function cached(key) {
    if (!hasCache) return null;
    try { const c = await caches.open(DATA); const r = await c.match(key); return r ? r.json() : null; } catch { return null; }
  }

  // what the outbox changes in a kept answer, so the page shows the teacher's own offline work
  function overlay(path, query, body) {
    const list = outbox();
    const m = path.match(/^\/profile\/classes\/(\d+)\/(attendance|notes)$/);
    if (!m) return body;
    if (m[2] === 'attendance') {
      body = body || {days: {}, holidays: []};
      body.days = {...(body.days || {})};
      const a = query.get('start') || '', b = query.get('end') || '9999';
      for (const it of list) {
        const x = it.url.match(ATT);
        if (x && x[1] === m[1] && x[2] >= a && x[2] <= b) {
          if (Object.keys(it.body.marks || {}).length) body.days[x[2]] = it.body.marks; else delete body.days[x[2]];
        }
      }
    } else {
      body = body || {notes: [], counts: {}, presets: null};
      const extra = [];
      for (const it of list) {
        const x = it.url.match(NOTES);
        if (!x || x[1] !== m[1]) continue;
        for (const sid of it.body.students || []) {
          if (query.get('student') && query.get('student') !== sid) continue;
          extra.push({id: `wait-${it.id}-${sid}`, student_id: sid, kind: it.body.kind, label: it.body.label || '', text: it.body.text || '',
                      day: it.body.day, created_at: it.at, waiting: true});
        }
      }
      body.notes = [...extra.reverse(), ...(body.notes || [])];
    }
    return body;
  }

  function queue(path, method, payload) {
    const list = outbox();
    const at = new Date().toISOString().slice(0, 19).replace('T', ' ');
    const item = {id: Math.random().toString(36).slice(2, 10), url: path, method, body: payload, at};
    const i = method === 'PUT' ? list.findIndex(x => x.url === path) : -1;  // the last marks of a day are the ones that count
    if (i >= 0) list[i] = item; else list.push(item);
    store(list);
    if (Date.now() - warned > 60000) { warned = Date.now(); toast('لا يوجد اتصال: حُفظ في جهازك، ويُرسل تلقائيًا عند عودة الإنترنت.'); }
    return item;
  }

  window.fetch = async function (input, init) {
    init = init || {};
    const req = input instanceof Request ? input : null;
    const url = new URL(req ? req.url : String(input), location.href);
    const method = String(init.method || (req && req.method) || 'GET').toUpperCase();
    if (url.origin !== location.origin) return net(input, init);
    const path = url.pathname;
    await ready;
    if (method === 'GET' && READS.test(path)) {
      try {
        const r = await net(input, init);
        if (r.ok) keepData(url.pathname + url.search, r.clone());
        return r;
      } catch (err) {
        let body = await cached(url.pathname + url.search);
        if (!body && path === '/profile/question-bank') throw err;
        if (!body && /\/students$/.test(path)) throw err;
        body = overlay(path, url.searchParams, body);
        if (!body) throw err;
        return json(body);
      }
    }
    const att = method === 'PUT' && ATT.test(path), note = method === 'POST' && NOTES.test(path);
    if (!att && !note) return net(input, init);
    let payload = {};
    try { payload = JSON.parse(init.body || '{}'); } catch { return net(input, init); }
    if (outbox().length && navigator.onLine) flush();
    try {
      if (!navigator.onLine) throw new TypeError('offline');
      return await net(input, init);
    } catch (err) {
      if (!(err instanceof TypeError)) throw err;
      queue(path, method, payload);
      return att ? json({ok: true, marks: payload.marks || {}, waiting: true})
                 : json({ok: true, added: (payload.students || []).length, waiting: true});
    }
  };

  // ---------- sending the outbox ----------
  let sending = false;
  async function flush() {
    await ready;
    if (sending || !navigator.onLine) return;
    sending = true;
    let sent = 0, refused = 0;
    try {
      for (;;) {
        const list = outbox();
        if (!list.length) break;
        const it = list[0];
        let r;
        try { r = await net(it.url, {method: it.method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(it.body)}); }
        catch { break; }  // still no internet
        if (r.status === 401 || r.status === 403) break;  // signed out: kept until the teacher signs in again
        if (r.ok) sent++; else refused++;
        store(outbox().filter(x => x.id !== it.id));
      }
    } finally { sending = false; badge(); }
    if (sent) toast(sent === 1 ? 'أُرسل ما حفظته بدون إنترنت.' : `أُرسلت ${sent} تغييرات حفظتها بدون إنترنت.`);
    if (refused) toast(`تعذّر حفظ ${refused === 1 ? 'تغيير واحد' : refused + ' تغييرات'} مما سُجّل بدون إنترنت (ربما حُذف الصف أو الطالب).`, 'error');
    if (sent) window.dispatchEvent(new CustomEvent('mj-synced'));
  }
  addEventListener('online', () => { badge(); flush(); });
  addEventListener('offline', badge);
  setInterval(() => { if (outbox().length) flush(); }, 30000);

  // ---------- the service worker ----------
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js', {scope: '/'}).then(() => navigator.serviceWorker.ready).then(reg => {
      const urls = [location.href, ...performance.getEntriesByType('resource').map(e => e.name)];
      if (reg.active) reg.active.postMessage({type: 'keep', urls});
    }).catch(() => { /* no offline pages, the rest works */ });
  }
  window.MjOffline = {
    async clear() {
      try { localStorage.removeItem(BOX); localStorage.removeItem('mj-timetable'); localStorage.removeItem('mj-owner'); } catch { /* */ }
      if (hasCache) for (const k of await caches.keys()) if (k.startsWith('mj-')) await caches.delete(k);
    },
    flush, pending: () => outbox().length,
  };

  // ---------- installing the app ----------
  const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
  const ios = /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  const phone = matchMedia('(max-width: 820px)').matches || matchMedia('(pointer: coarse)').matches;
  let prompt = null;
  const SEEN = 'mj-install-seen';
  function iosHelp() {
    const t = 'في سفاري: اضغط زر المشاركة (المربع والسهم) أسفل الشاشة، ثم «إضافة إلى الشاشة الرئيسية»، ثم «إضافة».';
    if (window.platformConfirm) window.platformConfirm(t, {title: 'تثبيت منجزي على الآيفون', ok: 'فهمت', cancel: 'إغلاق'});
    else alert(t);
  }
  async function install() {
    if (prompt) { prompt.prompt(); const c = await prompt.userChoice.catch(() => null); prompt = null; menuItem(); if (c && c.outcome === 'accepted') bar(false); return; }
    if (ios) iosHelp();
  }
  function menuItem() {
    const b = document.getElementById('account-install');
    if (b) { b.hidden = standalone || !(prompt || ios); b.onclick = install; }
  }
  // a slim strip under the top bar (it covers nothing), from the second visit on; closed, it waits 30 days
  const DAYS30 = 30 * 864e5, VISITS = 'mj-visits';
  try {
    if (!sessionStorage.getItem(VISITS)) { sessionStorage.setItem(VISITS, '1'); localStorage.setItem(VISITS, String((+localStorage.getItem(VISITS) || 0) + 1)); }
  } catch { /* */ }
  function quiet() {
    try {
      if ((+localStorage.getItem(VISITS) || 0) < 2) return true;
      const v = localStorage.getItem(SEEN);
      if (!v) return false;
      const at = +v;
      if (!at || at < 1e12) { localStorage.setItem(SEEN, String(Date.now())); return true; }  // an old «seen» mark: count from now
      return Date.now() - at < DAYS30;
    } catch { return true; }
  }
  function bar(show) {
    let el = document.getElementById('mj-install');
    if (!show) { if (el) el.remove(); try { localStorage.setItem(SEEN, String(Date.now())); } catch { /* */ } return; }
    if (el || standalone || !phone || quiet()) return;
    const main = document.getElementById('main'); if (!main) return;
    el = document.createElement('div');
    el.id = 'mj-install'; el.className = 'mj-install no-print'; el.setAttribute('role', 'region'); el.setAttribute('aria-label', 'تثبيت التطبيق');
    el.innerHTML = `<p>ثبّت منجزي على شاشتك</p><button type="button" class="mj-install-go" data-i="go">تثبيت</button><button type="button" class="mj-install-x" data-i="x" aria-label="إغلاق">✕</button>`;
    el.querySelector('[data-i=go]').onclick = () => { install(); if (ios) bar(false); };
    el.querySelector('[data-i=x]').onclick = () => bar(false);
    main.before(el);
  }
  addEventListener('beforeinstallprompt', e => { e.preventDefault(); prompt = e; menuItem(); bar(true); });
  addEventListener('appinstalled', () => { prompt = null; menuItem(); bar(false); });
  const start = () => { menuItem(); badge(); if (ios) bar(true); flush(); };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
