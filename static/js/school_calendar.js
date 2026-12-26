// التقويم الدراسي on «صفوفي»: where today falls (term, week, next holiday), the year's terms and events in Hijri and
// Gregorian, and the teacher's own days (a holiday for rain, a test) that count like the official ones.
(() => {
  const box = document.getElementById('sc-box');
  if (!box) return;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const at = s => new Date(`${s}T12:00:00`);
  const hij = s => at(s).toLocaleDateString('ar-SA-u-ca-islamic-umalqura-nu-latn', {day: 'numeric', month: 'long', year: 'numeric'});
  const gre = s => at(s).toLocaleDateString('ar-SA-u-ca-gregory-nu-latn', {day: 'numeric', month: 'long', year: 'numeric'});
  const wd = s => at(s).toLocaleDateString('ar-SA', {weekday: 'long'});
  const span = (a, b) => a === b ? `${wd(a)} ${hij(a)}<small>${gre(a)}</small>` : `من ${wd(a)} ${hij(a)} إلى ${wd(b)} ${hij(b)}<small>${gre(a)} — ${gre(b)}</small>`;
  const days = n => n === 1 ? 'يوم واحد' : n === 2 ? 'يومان' : n <= 10 ? `${n} أيام` : `${n} يومًا`;
  const len = (a, b) => Math.round((at(b) - at(a)) / 864e5) + 1;
  const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
  let d = null;

  async function load() {
    try { d = await (await fetch('/api/school-calendar')).json(); } catch { box.remove(); return; }
    draw();
  }
  function draw() {
    const n = d.now, t = today();
    const badge = document.getElementById('qb-tab-cal');  // beside its tab: a holiday today, or the week
    if (badge) { const b = n.off ? 'إجازة اليوم' : n.week ? `الأسبوع ${n.week}` : ''; badge.hidden = !b; badge.textContent = b; }
    const state = [];
    if (n.off) state.push(`<b class="sc-off">اليوم إجازة: ${esc(n.off)}</b>`);
    if (n.term) state.push(`<b>${esc(n.term)}</b>${n.week ? ` · الأسبوع ${n.week} من ${n.weeks}` : ''}`);
    if (n.next_holiday) state.push(`الإجازة الجاية: <b>${esc(n.next_holiday.title)}</b> بعد ${days(n.next_holiday.in_days)}`);
    const all = [...d.terms.map(x => ({...x, kind: 'term', title: x.name})), ...d.events, ...d.own.map(x => ({...x, own: true}))]
      .sort((a, b) => a.start.localeCompare(b.start) || (a.kind === 'term' ? -1 : 1));
    const empty = d.institute && !d.terms.length;
    box.innerHTML = `<div class="row between"><h2 style="margin:0">التقويم الدراسي <small class="muted">${esc(d.year)}${d.system ? ` · ${esc(d.system)}` : ''}</small></h2></div>
      ${d.institute ? `<p class="muted">${empty ? 'لم يضع مدير المعهد تقويم المعهد بعد؛ يضعه من صفحة «إدارة المعهد»، ويظهر هنا لكل المدربين.' : 'تقويم المعهد كما وضعه مدير المعهد.'}</p>` : ''}
      <p class="sc-now">${state.join(' <span class="muted">·</span> ') || 'لا يوجد فصل دراسي الآن.'}</p>
      <p class="muted">الإجازات لا تُحسب في تقرير الغياب، ولا يظهر فيها شريط الحصة، وتتخطاها «توزيع المنهج». أضف أيامك الخاصة (إجازة طارئة أو اختبار) وتُحسب مثلها.</p>
      <ol class="sc-list">${all.map(e => `<li class="sc-${e.kind}${e.end < t ? ' past' : ''}${e.start <= t && t <= e.end ? ' now' : ''}">
          <span class="sc-kind">${e.kind === 'term' ? 'فصل دراسي' : esc(d.kinds[e.kind])}${e.own ? ' · خاص بك' : ''}</span>
          <div><b><bdi>${esc(e.title)}</bdi></b>${e.kind === 'term' ? ` <span class="muted">· ${e.weeks.length} أسبوعًا دراسيًا</span>` : e.start !== e.end ? ` <span class="muted">· ${days(len(e.start, e.end))}</span>` : ''}
            <div class="sc-when">${span(e.start, e.end)}</div></div>
          ${e.own ? `<button type="button" class="btn ghost sm" data-del="${esc(e.id)}">حذف</button>` : ''}</li>`).join('')}</ol>
      <form class="sc-add" id="sc-add"><h3 style="margin:0 0 6px">إضافة يوم خاص</h3>
        <div class="ct-range"><label class="field">الاسم<input type="text" id="sc-title" maxlength="80" placeholder="مثال: تعليق الدراسة للأمطار" required></label>
        <label class="field">النوع<select id="sc-kind">${Object.entries(d.kinds).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></label>
        <label class="field">من<input type="date" id="sc-start" value="${t}" required></label><label class="field">إلى<input type="date" id="sc-end" value="${t}"></label></div>
        <button class="btn sm" type="submit">إضافة</button></form>`;
    box.querySelector('#sc-start').onchange = e => { const end = box.querySelector('#sc-end'); if (!end.value || end.value < e.target.value) end.value = e.target.value; };
    box.querySelector('#sc-add').onsubmit = async e => {
      e.preventDefault();
      const btn = e.submitter || box.querySelector('#sc-add button'); btn.disabled = true;
      try {
        const r = await fetch('/profile/school-calendar/own', {method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({title: box.querySelector('#sc-title').value, kind: box.querySelector('#sc-kind').value, start: box.querySelector('#sc-start').value, end: box.querySelector('#sc-end').value})});
        const b = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(b.detail || 'تعذّرت الإضافة.');
        changed(); await load(); if (window.platformToast) window.platformToast('أُضيف اليوم إلى تقويمك.');
      } catch (err) { if (window.platformToast) window.platformToast(err.message, 'error'); else alert(err.message); }
      finally { btn.disabled = false; }
    };
    box.querySelectorAll('[data-del]').forEach(b => { b.onclick = async () => {
      if (!confirm('حذف هذا اليوم من تقويمك؟')) return;
      await fetch('/profile/school-calendar/own/' + b.dataset.del, {method: 'DELETE'}); changed(); load();
    }; });
  }
  // the timetable bar keeps the holidays in its saved copy: start it afresh
  const changed = () => { try { localStorage.removeItem('mj-timetable'); } catch { /* */ } };
  load();
})();
