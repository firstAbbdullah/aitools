// تجهيز الصفوف: the manager or the vice (مشرف التدريب) prepares each section — name, diploma and level, students,
// and who teaches each subject — and sends it into each member's «صفوفي».
(() => {
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const CFG = JSON.parse($('oc-data').textContent), INST = CFG.institute, L = CFG.limits;
  const api = async (url, opts = {}) => {
    const res = await fetch(url, {headers: {'Content-Type': 'application/json'}, ...opts});
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail || 'تعذّر الطلب');
    return body;
  };
  const say = (text, err) => { $('oc-msg').innerHTML = text ? `<div class="alert ${err ? 'error' : 'ok'}" role="status">${esc(text)}</div>` : ''; };
  const stamp = v => v ? new Date(v).toLocaleString('ar-SA-u-ca-gregory', {day: 'numeric', month: 'long', hour: 'numeric', minute: '2-digit'}) : '';
  const nStudents = n => !n ? 'بلا طلاب' : n === 1 ? 'طالب واحد' : n === 2 ? 'طالبان' : n <= 10 ? `${n} طلاب` : `${n} طالبًا`;
  let S = {sections: [], people: []}, cur = null;
  const form = $('oc-form');

  function drawList() {
    const list = S.sections;
    $('oc-count').textContent = String(list.length);
    const who = id => (S.people.find(p => p.id === id) || {}).name || '';
    const kids = n => n ? '<i></i>'.repeat(Math.min(3, n)) : '';
    $('oc-list').innerHTML = `${list.length ? '' : '<p class="muted">لا صفوف مجهّزة بعد. أضف أول صف بطلابه ومواده، ثم أرسله للمعلمين.</p>'}<div class="oc-doors">${list.map(s => `<button type="button" class="oc-door" data-id="${esc(s.id)}" aria-label="تعديل ${esc(s.name)}">
        <span class="oc-plate">${s.diploma ? `<small data-noterms><bdi>${esc(s.diploma)}</bdi>${s.level ? ` · <bdi>${esc(s.level)}</bdi>` : ''}</small>` : ''}<b><bdi>${esc(s.name)}</bdi></b></span>
        <span class="oc-subs">${s.subjects.map(x => `<span><bdi>${esc(x.name)}</bdi>${x.member ? `<b><bdi>${esc(who(x.member))}</bdi></b>` : '<b class="oc-nobody">بدون معلم</b>'}</span>`).join('') || '<span class="muted">بلا مواد بعد</span>'}</span>
        <span class="oc-kids">${kids(s.students.length)}${esc(nStudents(s.students.length))}</span>
        <span class="oc-sent ${s.sent_at ? 'ok' : 'no'}">${s.sent_at ? `✓ أُرسل ${esc(stamp(s.sent_at))}` : 'لم يُرسل بعد'}</span><span class="oc-knob" aria-hidden="true"></span></button>`).join('')}</div>`;
    $('oc-list').querySelector('.oc-doors').appendChild($('oc-new'));
    $('oc-list').querySelectorAll('[data-id]').forEach(b => { b.onclick = () => edit(S.sections.find(s => s.id === b.dataset.id)); });
    if (INST) {
      const uniq = xs => [...new Set(xs.filter(Boolean))].map(x => `<option value="${esc(x)}">`).join('');
      $('oc-diplomas').innerHTML = uniq(list.map(s => s.diploma));
      $('oc-levels').innerHTML = uniq(list.map(s => s.level));
    }
  }

  const people = sel => `<option value="0">— من يدرّسها؟ —</option>${S.people.map(p => `<option value="${p.id}"${p.id === sel ? ' selected' : ''}>${esc(p.name)}</option>`).join('')}`;
  function subRow(x = {name: '', member: 0}) {
    const row = document.createElement('div');
    row.className = 'row oc-sub';
    row.innerHTML = `<input type="text" maxlength="40" data-sub value="${esc(x.name)}" placeholder="اسم المادة" aria-label="اسم المادة">
      <select data-who aria-label="من يدرّسها">${people(x.member)}</select>
      <button type="button" class="btn ghost sm" data-x aria-label="حذف المادة">✕</button>`;
    row.querySelector('[data-x]').onclick = () => row.remove();
    $('oc-subjects').appendChild(row);
  }
  const countNames = () => {
    const n = form.students.value.split('\n').map(x => x.trim()).filter(Boolean).length;
    $('oc-n').textContent = n ? `${nStudents(n)}${n > L.students ? ` — الحد ${L.students}` : ''}` : '';
  };
  form.students.oninput = countNames;

  function edit(s) {
    cur = s || null; say('');
    $('oc-edit-h').textContent = s ? 'تعديل الصف' : 'صف جديد';
    form.reset();
    if (INST) { form.diploma.value = s?.diploma || ''; form.level.value = s?.level || ''; }
    form.name.value = s?.name || '';
    form.students.value = (s?.students || []).join('\n');
    $('oc-subjects').innerHTML = '';
    (s?.subjects?.length ? s.subjects : [{name: '', member: 0}]).forEach(subRow);
    $('oc-delete').classList.toggle('hidden', !s);
    countNames();
    $('oc-edit').classList.remove('hidden');
    $('oc-edit').scrollIntoView({behavior: 'smooth', block: 'start'});
    form.name.focus({preventScroll: true});
  }
  const gather = () => ({
    diploma: INST ? form.diploma.value : '', level: INST ? form.level.value : '', name: form.name.value,
    students: form.students.value.split('\n').map(x => x.trim()).filter(Boolean),
    subjects: [...$('oc-subjects').querySelectorAll('.oc-sub')].map(r => ({name: r.querySelector('[data-sub]').value.trim(), member: +r.querySelector('[data-who]').value}))
      .filter(x => x.name),
  });
  async function save() {
    const body = {method: cur ? 'PUT' : 'POST', body: JSON.stringify({section: gather()})};
    const r = await api(cur ? `/school/api/sections/${cur.id}` : '/school/api/sections', body);
    S = await api('/school/api/sections');
    cur = S.sections.find(s => s.id === r.section.id);
    drawList();
    return cur;
  }
  form.onsubmit = async e => {
    e.preventDefault();
    try { await save(); say('حُفظ. أرسله متى ما جهزت.'); } catch (err) { say(err.message, true); }
  };
  $('oc-save-send').onclick = async () => {
    if (!form.reportValidity()) return;
    const btn = $('oc-save-send'); btn.disabled = true;
    try {
      const s = await save();
      const r = await api(`/school/api/sections/${s.id}/send`, {method: 'POST', body: '{}'});
      S = await api('/school/api/sections'); cur = S.sections.find(x => x.id === s.id); drawList();
      say('أُرسل: ' + r.report.map(m => m.error ? `${m.name}: لم يصل (${m.error})`
        : `${m.name}${m.made ? ' (صف جديد عنده)' : ''}${m.students ? `، ${nStudents(m.students)} أُضيفوا` : ''}${m.subjects.length ? `، ومادة ${m.subjects.join('، ')}` : ''}`).join(' · '));
    } catch (err) { say(err.message, true); }
    btn.disabled = false;
  };
  $('oc-cancel').onclick = () => { $('oc-edit').classList.add('hidden'); cur = null; };
  $('oc-delete').onclick = async () => {
    if (!cur || !confirm(`حذف «${cur.name}» من قائمة التجهيز؟ ما وصل للمعلمين يبقى عندهم.`)) return;
    try { await api(`/school/api/sections/${cur.id}`, {method: 'DELETE'}); S = await api('/school/api/sections'); drawList(); $('oc-cancel').click(); }
    catch (err) { say(err.message, true); }
  };
  $('oc-sub-add').onclick = () => { if ($('oc-subjects').children.length < L.subjects) subRow(); };
  $('oc-new').onclick = () => edit(null);
  $('oc-file').onchange = async e => {
    const f = e.target.files[0]; if (!f) return;
    const fd = new FormData(); fd.append('file', f);
    try {
      const res = await fetch('/school/api/sections/import', {method: 'POST', body: fd});
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || 'تعذّرت قراءة الملف');
      const have = form.students.value.split('\n').map(x => x.trim()).filter(Boolean);
      form.students.value = [...new Set([...have, ...body.names])].join('\n'); countNames();
    } catch (err) { say(err.message, true); }
    e.target.value = '';
  };

  api('/school/api/sections').then(r => { S = r; drawList(); }).catch(err => { $('oc-list').innerHTML = `<p class="muted">${esc(err.message)}</p>`; });
})();
