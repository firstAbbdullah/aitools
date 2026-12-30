// جدول حصصي: the bar on every page with the period now and the next one, a browser notice a few minutes before a period
// while the site is open, and (on «صفوفي») the editor. The week is kept a while in localStorage so pages open quickly.
(() => {
  if (!document.body.dataset.signedIn) return;
  const KEY = 'mj-timetable', AGE = 10 * 60 * 1000;
  const ORD = ['الأولى', 'الثانية', 'الثالثة', 'الرابعة', 'الخامسة', 'السادسة', 'السابعة', 'الثامنة', 'التاسعة', 'العاشرة'];
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const mins = t => +t.slice(0, 2) * 60 + +t.slice(3);
  const clock = t => { let h = +t.slice(0, 2); const m = t.slice(3); const pm = h >= 12; h = h % 12 || 12; return `${h}:${m} ${pm ? 'م' : 'ص'}`; };
  const inMins = n => n <= 1 ? 'دقيقة' : n === 2 ? 'دقيقتين' : n <= 10 ? `${n} دقائق` : n < 60 ? `${n} دقيقة` : `${Math.floor(n / 60)} س ${n % 60} د`;
  let state = null, bar = null, notifyTimer = null;

  const read = () => { try { return JSON.parse(localStorage.getItem(KEY)); } catch { return null; } };
  const keep = d => { try { localStorage.setItem(KEY, JSON.stringify({at: Date.now(), d})); } catch { /* private mode */ } };
  async function load(force) {
    const c = read();
    if (!force && c && Date.now() - c.at < AGE) return c.d;
    try {
      const r = await fetch('/profile/timetable');
      if (!r.ok) return c ? c.d : null;
      const d = await r.json(); keep(d); return d;
    } catch { return c ? c.d : null; }
  }

  // the period now and the next one today, from the device's clock
  function where(d) {
    const tt = d && d.timetable; if (!tt) return null;
    const now = new Date(), day = now.getDay();  // 0 Sunday … 4 Thursday
    if (day > 4) return null;
    const iso = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
    if ((d.holidays || []).some(([a, b]) => a <= iso && iso <= b)) return null;  // no periods on a holiday (التقويم الدراسي)
    const t = now.getHours() * 60 + now.getMinutes() + now.getSeconds() / 60;
    const name = id => (d.grades.find(g => g.id === id) || {}).name || '';
    const list = tt.periods.map((p, i) => ({i, ...p, cell: tt.cells[`${day}-${i}`]})).filter(p => p.cell);
    const cur = list.find(p => mins(p.start) <= t && t < mins(p.end));
    const next = list.find(p => mins(p.start) > t);
    const one = p => p && {i: p.i, start: p.start, end: p.end, grade: p.cell.grade, gname: name(p.cell.grade), subject: p.cell.subject, room: p.cell.room || '', at: mins(p.start) - t,
      label: ORD[p.i] || String(p.i + 1), clock: clock(p.start), inMins: inMins(Math.max(1, Math.round(mins(p.start) - t)))};
    return {cur: one(cur), next: one(next), day, date: now.toDateString()};
  }

  function render() {
    const w = state && state.timetable && state.timetable.bar ? where(state) : null;
    const show = w && (w.cur || (w.next && w.next.at <= 60));
    const badge = document.getElementById('qb-tab-tt');  // on «صفوفي»: the period now, beside its tab
    if (badge) { badge.hidden = !(w && w.cur); badge.textContent = w && w.cur ? `الحصة ${ORD[w.cur.i] || w.cur.i + 1} الآن` : ''; }
    const shut = sessionStorage.getItem('mj-tt-shut');
    const key = w ? `${w.date}|${w.cur ? 'c' + w.cur.i : ''}|${w.next ? 'n' + w.next.i : ''}` : '';
    if (!show || shut === key) { if (bar) { bar.remove(); bar = null; } return; }
    if (!bar) {
      bar = document.createElement('div');
      bar.className = 'tt-bar no-print'; bar.setAttribute('role', 'status');
      document.getElementById('main').before(bar);
    }
    const what = p => `<bdi>${esc(p.gname)}</bdi>${p.subject ? ` · <bdi>${esc(p.subject)}</bdi>` : ''}${p.room ? ` · <bdi>${esc(p.room)}</bdi>` : ''}`;
    const parts = [];
    if (w.cur) parts.push(`<span><b>الآن: الحصة ${ORD[w.cur.i] || w.cur.i + 1}</b> · ${what(w.cur)} <span class="muted">· تنتهي ${clock(w.cur.end)}</span></span>`);
    if (w.next && w.next.at <= 60) parts.push(`<span><b>الحصة الجاية بعد ${inMins(Math.ceil(w.next.at))}</b> · ${what(w.next)} <span class="muted">· ${clock(w.next.start)}</span></span>`);
    const go = w.cur || w.next;
    bar.innerHTML = `<div class="wrap tt-bar-in"><span class="tt-bar-ic" aria-hidden="true">⏰</span><div class="tt-bar-txt">${parts.join('')}</div>
      <a class="btn sm" href="/classes#g${go.grade}-attendance">الغياب والحضور</a>
      <button type="button" class="tt-bar-x" aria-label="إخفاء">✕</button></div>`;
    bar.querySelector('.tt-bar-x').onclick = () => { sessionStorage.setItem('mj-tt-shut', key); render(); };
  }

  // a notice a few minutes before the next period; one tab sends it (the others see it in localStorage)
  function plan() {
    clearTimeout(notifyTimer);
    const tt = state && state.timetable;
    if (!tt || !tt.notify || !('Notification' in window) || Notification.permission !== 'granted') return;
    const w = where(state); if (!w || !w.next) return;
    const wait = (w.next.at - tt.notify) * 60000;
    if (wait < -60000) return;
    notifyTimer = setTimeout(() => {
      const id = `mj-tt-sent-${w.date}-${w.next.i}`;
      if (localStorage.getItem(id)) return;
      try { localStorage.setItem(id, '1'); } catch { /* */ }
      try {
        const n = new Notification(`الحصة ${ORD[w.next.i] || ''} بعد ${inMins(tt.notify)}`, {body: `${w.next.gname}${w.next.subject ? ' — ' + w.next.subject : ''}${w.next.room ? ' · ' + w.next.room : ''} · ${clock(w.next.start)}`, tag: id, icon: '/static/img/icon-192.png'});
        n.onclick = () => { window.focus(); location.href = `/classes#g${w.next.grade}-attendance`; };
      } catch { /* */ }
      setTimeout(plan, 61000);
    }, Math.max(0, wait));
  }

  // the home page: today's periods, the one now marked (none set: the box stays hidden and «آخر ما استخدمت» shows alone)
  function today() {
    const box = document.getElementById('tt-today'), list = document.getElementById('tt-list');
    const tt = state && state.timetable;
    if (!box || !list) return;
    if (!tt || !Object.keys(tt.cells || {}).length) { box.classList.add('hidden'); return; }
    const now = new Date(), day = now.getDay(), t = now.getHours() * 60 + now.getMinutes();
    const iso = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
    const off = day > 4 || (state.holidays || []).some(([a, b]) => a <= iso && iso <= b);
    const name = id => (state.grades.find(g => g.id === id) || {}).name || '';
    const rows = off ? [] : tt.periods.map((p, i) => ({i, ...p, cell: tt.cells[`${day}-${i}`]})).filter(p => p.cell);
    list.innerHTML = rows.length ? rows.map(p => {
      const cls = mins(p.start) <= t && t < mins(p.end) ? 'tt-now' : mins(p.end) <= t ? 'tt-past' : '';
      const sub = [`الحصة ${ORD[p.i] || p.i + 1}`, p.cell.subject, p.cell.room].filter(Boolean).map(esc).join('، ');
      return `<li class="${cls}"><a href="/classes#g${+p.cell.grade}-attendance"><time>${clock(p.start)}</time><span><span class="tt-g">${esc(name(p.cell.grade))}</span><span class="tt-s">${sub}</span></span>${cls === 'tt-now' ? '<span class="tt-tag">الآن</span>' : ''}</a></li>`;
    }).join('') : `<li><p class="tt-none">${off ? 'لا حصص اليوم.' : 'ما عندك حصص في هذا اليوم.'}</p></li>`;
    box.classList.remove('hidden');
  }

  async function start(force) {
    state = await load(force);
    render(); plan(); today();
    window.dispatchEvent(new Event('mj-timetable'));
  }
  window.MjTimetable = {where: () => where(state)};
  start();
  setInterval(() => { render(); today(); }, 30000);
  setInterval(() => start(), AGE);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) { render(); plan(); } });

  // ---------------------------------------------------------------- the editor on «صفوفي»
  const box = document.getElementById('tt-box');
  if (!box) return;
  let d = null, day = Math.min(new Date().getDay(), 4), timer = null;
  const status = t => { const el = box.querySelector('#tt-saved'); if (el) el.textContent = t; };
  const save = () => {
    status('جارٍ الحفظ…'); clearTimeout(timer);
    timer = setTimeout(async () => {
      try {
        const r = await fetch('/profile/timetable', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({timetable: d.timetable})});
        const b = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(b.detail || 'تعذّر الحفظ.');
        keep(d); state = d; render(); plan(); status('حُفظ');  // the page keeps editing its own copy
      } catch (err) { status(err.message); }
    }, 600);
  };

  function draw() {
    const tt = d.timetable;
    const nGrades = d.grades.length;
    const cellsToday = tt.periods.filter((_, i) => tt.cells[`${day}-${i}`]).length;
    box.innerHTML = `<div class="row between"><h2 id="tt-h" style="margin:0">جدول حصصي</h2><span class="muted qb-saved" id="tt-saved" aria-live="polite"></span></div>
      <p class="muted">اختر لكل حصة الصف والمادة. يظهر لك شريط بالحصة الحالية والجاية في كل صفحات الموقع.</p>
      ${tt.sent ? `<p class="alert" role="status">هذا الجدول أرسله <bdi>${esc(tt.sent.by)}</bdi> ${esc(new Date(tt.sent.at).toLocaleDateString('ar-SA-u-ca-gregory', {day: 'numeric', month: 'long'}))}. تقدر تعدّل عليه، وإذا أرسل جدولًا جديدًا يحلّ محلّ هذا.</p>` : ''}
      ${nGrades ? '' : '<p class="alert">أضف صفوفك أولًا، ثم وزّعها على الحصص.</p>'}
      <div class="tt-days" role="tablist">${d.days.map((n, i) => `<button type="button" role="tab" class="tt-day${i === day ? ' on' : ''}" aria-selected="${i === day}" data-ttday="${i}">${n}<small>${tt.periods.filter((_, k) => tt.cells[`${i}-${k}`]).length || ''}</small></button>`).join('')}</div>
      <div class="tt-rows">${tt.periods.map((p, i) => { const c = tt.cells[`${day}-${i}`] || {};
        const subs = (d.grades.find(g => g.id === c.grade) || {}).subjects || [];
        return `<div class="tt-row${c.grade ? ' set' : ''}"><span class="tt-num">${ORD[i] || i + 1}<small>${clock(p.start)} – ${clock(p.end)}</small></span>
          <select data-ttg="${i}" aria-label="صف الحصة ${ORD[i] || i + 1}"><option value="">— فراغ —</option>${d.grades.map(g => `<option value="${g.id}" ${g.id === c.grade ? 'selected' : ''}>${esc(g.name)}</option>`).join('')}</select>
          <input type="text" maxlength="40" data-tts="${i}" value="${esc(c.subject || '')}" placeholder="المادة" list="tt-subs-${i}" aria-label="مادة الحصة ${ORD[i] || i + 1}" ${c.grade ? '' : 'disabled'}>
          <datalist id="tt-subs-${i}">${subs.map(s => `<option value="${esc(s)}">`).join('')}</datalist>
          <input type="text" maxlength="30" class="tt-room" data-ttr="${i}" value="${esc(c.room || '')}" placeholder="القاعة" aria-label="قاعة الحصة ${ORD[i] || i + 1}" ${c.grade ? '' : 'disabled'}></div>`; }).join('')}</div>
      ${cellsToday ? `<button type="button" class="btn ghost sm" id="tt-copy">نسخ حصص ${d.days[day]} إلى…</button><div id="tt-copy-to" class="row hidden"></div>` : ''}
      <details class="tt-more"><summary>أوقات الحصص والتنبيه</summary>
        <div class="tt-times">${tt.periods.map((p, i) => `<div class="row"><span class="tt-num">${ORD[i] || i + 1}</span>
          <label class="field">تبدأ<input type="time" data-ts="${i}" value="${p.start}"></label><label class="field">تنتهي<input type="time" data-te="${i}" value="${p.end}"></label>
          <button type="button" class="btn ghost sm" data-tdel="${i}" aria-label="حذف الحصة">✕</button></div>`).join('')}</div>
        <button type="button" class="btn ghost sm" id="tt-add" ${tt.periods.length >= d.max_periods ? 'disabled' : ''}>+ حصة</button>
        <label class="check-row"><input type="checkbox" id="tt-bar" ${tt.bar ? 'checked' : ''}> إظهار شريط الحصة الحالية والجاية</label>
        <label class="field">تنبيه المتصفح قبل الحصة<select id="tt-notify">${d.notify.map(n => `<option value="${n}" ${n === tt.notify ? 'selected' : ''}>${n ? `قبلها بـ ${inMins(n)}` : 'بدون تنبيه'}</option>`).join('')}</select></label>
        <p class="hint" id="tt-perm"></p>
      </details>`;
    const perm = box.querySelector('#tt-perm');
    if (tt.notify) perm.innerHTML = !('Notification' in window) ? 'هذا المتصفح لا يدعم التنبيهات.'
      : Notification.permission === 'granted' ? 'التنبيه يعمل ما دام الموقع مفتوحًا في المتصفح.'
      : Notification.permission === 'denied' ? 'التنبيهات ممنوعة لهذا الموقع؛ اسمح بها من إعدادات المتصفح.'
      : '<button type="button" class="btn sm" id="tt-allow">السماح بالتنبيهات</button>';
    const allow = box.querySelector('#tt-allow');
    if (allow) allow.onclick = async () => { await Notification.requestPermission(); draw(); plan(); };
    box.querySelectorAll('[data-ttday]').forEach(b => { b.onclick = () => { day = +b.dataset.ttday; draw(); }; });
    box.querySelectorAll('[data-ttg]').forEach(s => { s.onchange = () => {
      const k = `${day}-${s.dataset.ttg}`;
      if (s.value) {
        const g = d.grades.find(x => x.id === +s.value) || {subjects: []}, old = (tt.cells[k] || {}).subject || '';
        tt.cells[k] = {grade: +s.value, subject: old || (g.subjects.length === 1 ? g.subjects[0] : '')};
      }
      else delete tt.cells[k];
      draw(); save();
    }; });
    box.querySelectorAll('[data-tts]').forEach(i => { i.oninput = () => { const c = tt.cells[`${day}-${i.dataset.tts}`]; if (c) { c.subject = i.value; save(); } }; });
    box.querySelectorAll('[data-ttr]').forEach(i => { i.oninput = () => { const c = tt.cells[`${day}-${i.dataset.ttr}`]; if (c) { c.room = i.value; save(); } }; });
    const copy = box.querySelector('#tt-copy');
    if (copy) copy.onclick = () => {
      const to = box.querySelector('#tt-copy-to'); to.classList.remove('hidden');
      to.innerHTML = d.days.map((n, i) => i === day ? '' : `<button type="button" class="btn ghost sm" data-ttto="${i}">${n}</button>`).join('');
      to.querySelectorAll('[data-ttto]').forEach(b => { b.onclick = () => {
        const t = +b.dataset.ttto;
        tt.periods.forEach((_, i) => { const c = tt.cells[`${day}-${i}`]; if (c) tt.cells[`${t}-${i}`] = {...c}; else delete tt.cells[`${t}-${i}`]; });
        save(); if (window.platformToast) window.platformToast(`نُسخت حصص ${d.days[day]} إلى ${d.days[t]}.`); draw();
      }; });
    };
    box.querySelectorAll('[data-ts]').forEach(i => { i.onchange = () => { if (i.value) { tt.periods[+i.dataset.ts].start = i.value; save(); } }; });
    box.querySelectorAll('[data-te]').forEach(i => { i.onchange = () => { if (i.value) { tt.periods[+i.dataset.te].end = i.value; save(); } }; });
    box.querySelectorAll('[data-tdel]').forEach(b => { b.onclick = () => {
      const k = +b.dataset.tdel, cells = {};
      Object.entries(tt.cells).forEach(([key, c]) => { const [dd, pp] = key.split('-').map(Number); if (pp < k) cells[key] = c; else if (pp > k) cells[`${dd}-${pp - 1}`] = c; });
      tt.periods.splice(k, 1); tt.cells = cells; draw(); save();
    }; });
    box.querySelector('#tt-add').onclick = () => {
      const last = tt.periods[tt.periods.length - 1], m = last ? mins(last.end) : 405;
      const f = x => `${String(Math.floor(x / 60) % 24).padStart(2, '0')}:${String(x % 60).padStart(2, '0')}`;
      tt.periods.push({start: f(m), end: f(m + 45)}); draw(); save();
    };
    box.querySelector('#tt-bar').onchange = e => { tt.bar = e.target.checked; save(); };
    box.querySelector('#tt-notify').onchange = async e => {
      tt.notify = +e.target.value;
      if (tt.notify && 'Notification' in window && Notification.permission === 'default') await Notification.requestPermission();
      draw(); save();
    };
  }
  (async () => { d = await load(true); if (d && d.timetable) draw(); else box.remove(); })();
})();
