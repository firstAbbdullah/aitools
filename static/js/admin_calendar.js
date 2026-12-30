// The official school year (admin): terms, holidays and exams for every teacher.
(function () {
'use strict';
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const api = async (url, opts = {}) => {
  const res = await fetch(url, {headers: {'Content-Type': 'application/json'}, ...opts});
  if (res.status === 401) { location.href = '/admin'; throw new Error('انتهت الجلسة'); }
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail || 'فشل الطلب');
  return body;
};
const msg = (el, text, err) => $(el).innerHTML = `<div class="alert ${err ? 'error' : 'ok'}" role="status">${esc(text)}</div>`;
// ---------- التقويم الدراسي ----------
let CAL = null, CAL_KINDS = {};
function drawCal() {
  $('cal-year').value = CAL.year;
  drawBar();
  $('cal-terms').innerHTML = CAL.terms.map((t, i) => `<div class="row cal-row" data-k="term"><input type="text" maxlength="60" data-tn="${i}" value="${esc(t.name)}" aria-label="اسم الفصل">
    <label class="field">من<input type="date" data-ta="${i}" value="${t.start}"></label><label class="field">إلى<input type="date" data-tb="${i}" value="${t.end}"></label>
    <button type="button" class="btn ghost sm" data-tdel="${i}" aria-label="حذف">✕</button></div>`).join('');
  $('cal-events').innerHTML = CAL.events.map((e, i) => `<div class="row cal-row" data-k="${esc(e.kind)}"><input type="text" maxlength="80" data-en="${i}" value="${esc(e.title)}" aria-label="الاسم">
    <select data-ek="${i}" aria-label="النوع">${Object.entries(CAL_KINDS).map(([k, v]) => `<option value="${k}" ${k === e.kind ? 'selected' : ''}>${v}</option>`).join('')}</select>
    <label class="field">من<input type="date" data-ea="${i}" value="${e.start}"></label><label class="field">إلى<input type="date" data-eb="${i}" value="${e.end}"></label>
    <button type="button" class="btn ghost sm" data-edel="${i}" aria-label="حذف">✕</button></div>`).join('');
}
// the year on one bar: terms first, then holidays, exams and events over them, from the first day to the last
const MONTHS = ['يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر'];
function drawBar() {
  const day = v => { const t = Date.parse(v + 'T00:00:00Z'); return isNaN(t) ? null : t / 864e5; };
  const spans = [...CAL.terms.map(t => ({a: day(t.start), b: day(t.end), k: 'term', n: t.name})),
    ...CAL.events.map(e => ({a: day(e.start), b: day(e.end), k: e.kind, n: e.title}))].filter(x => x.a !== null && x.b !== null && x.b >= x.a);
  if (!spans.length) { $('cal-bar').innerHTML = ''; $('cal-months').innerHTML = ''; return; }
  const lo = Math.min(...spans.map(x => x.a)), hi = Math.max(...spans.map(x => x.b)) + 1, w = hi - lo;
  $('cal-bar').innerHTML = spans.map(x => `<i data-k="${esc(x.k)}" title="${esc(x.n)}" style="inset-inline-start:${(x.a - lo) / w * 100}%;width:${Math.max(.4, (x.b + 1 - x.a) / w * 100)}%"></i>`).join('');
  const ms = [], d = new Date(lo * 864e5); d.setUTCDate(1);
  while (d.getTime() / 864e5 < hi) { const at = (d.getTime() / 864e5 - lo) / w * 100; if (at >= 0) ms.push(`<span style="inset-inline-start:${at}%">${MONTHS[d.getUTCMonth()]}</span>`); d.setUTCMonth(d.getUTCMonth() + 1); }
  $('cal-months').innerHTML = ms.join('');
  $('cal-bar').setAttribute('aria-label', `العام الدراسي من ${new Date(lo * 864e5).toISOString().slice(0, 10)} إلى ${new Date((hi - 1) * 864e5).toISOString().slice(0, 10)}`);
}
async function loadCal() { const r = await api('/admin/api/school-calendar'); CAL = r.calendar; CAL_KINDS = r.kinds; drawCal(); }
$('sec-cal').addEventListener('input', e => {
  const t = e.target, ds = t.dataset;
  if (t.id === 'cal-year') CAL.year = t.value;
  else if ('tn' in ds) CAL.terms[+ds.tn].name = t.value; else if ('ta' in ds) CAL.terms[+ds.ta].start = t.value; else if ('tb' in ds) CAL.terms[+ds.tb].end = t.value;
  else if ('en' in ds) CAL.events[+ds.en].title = t.value; else if ('ek' in ds) CAL.events[+ds.ek].kind = t.value;
  else if ('ea' in ds) CAL.events[+ds.ea].start = t.value; else if ('eb' in ds) CAL.events[+ds.eb].end = t.value;
  drawBar();
});
$('sec-cal').addEventListener('change', e => { if ('ek' in e.target.dataset) { CAL.events[+e.target.dataset.ek].kind = e.target.value; e.target.closest('.cal-row').dataset.k = e.target.value; drawBar(); } });
$('sec-cal').addEventListener('click', async e => {
  const b = e.target.closest('button'); if (!b) return;
  if ('tdel' in b.dataset) { CAL.terms.splice(+b.dataset.tdel, 1); drawCal(); }
  else if ('edel' in b.dataset) { CAL.events.splice(+b.dataset.edel, 1); drawCal(); }
  else if (b.id === 'cal-term-add') { CAL.terms.push({name: '', start: '', end: ''}); drawCal(); }
  else if (b.id === 'cal-ev-add') { CAL.events.push({title: '', kind: 'holiday', start: '', end: ''}); drawCal(); }
  else if (b.id === 'cal-save') {
    try { CAL = (await api('/admin/api/school-calendar', {method: 'PUT', body: JSON.stringify({calendar: CAL})})).calendar; drawCal(); msg('cal-msg', 'حُفظ التقويم لكل المعلمين.'); }
    catch (err) { msg('cal-msg', err.message, true); }
  } else if (b.id === 'cal-reset') {
    if (!confirm('إرجاع التقويم الأصلي؟ تُحذف تعديلاتك عليه.')) return;
    CAL = (await api('/admin/api/school-calendar/reset', {method: 'POST'})).calendar; drawCal(); msg('cal-msg', 'رجع التقويم الأصلي.');
  }
});
loadCal().catch(err => msg('cal-msg', err.message, true));
})();
