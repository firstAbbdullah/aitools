(() => {
  const TOOL = 'trainer_schedule';
  const $ = id => document.getElementById(id);
  const FIELDS = {subject: 'المادة', level: 'المستوى/الشعبة', room: 'القاعة', specialty: 'التخصص', trainer: 'المدرب', day: 'اليوم', time_slot: 'الفترة'};
  const state = {files: [], logo: null, data: null, cell: null};
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

  const drop = $('ts-drop'), input = $('ts-files');
  drop.addEventListener('click', () => input.click());
  ['dragenter', 'dragover'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', ev => addFiles(ev.dataTransfer.files));
  input.addEventListener('change', () => { addFiles(input.files); input.value = ''; });

  function addFiles(list) {
    for (const f of list) {
      if (!/\.(xlsx|xls|pdf|png|jpe?g|webp)$/i.test(f.name)) { showError(`صيغة الملف «${f.name}» غير مدعومة`); continue; }
      const limit = /\.(png|jpe?g|webp)$/i.test(f.name) ? MAX_IMAGE_MB : MAX_MB;
      if (f.size > limit * 1048576) { showError(`حجم الملف «${f.name}» يتجاوز ${limit} ميجابايت`); continue; }
      if (!state.files.some(x => x.name === f.name && x.size === f.size)) state.files.push(f);
    }
    renderFiles();
  }
  function renderFiles() {
    $('ts-file-list').innerHTML = state.files.map((f, i) => `<li>${/\.(png|jpe?g|webp)$/i.test(f.name) ? '' : ''} ${esc(f.name)} <button data-i="${i}" title="إزالة">✕</button></li>`).join('');
    $('ts-file-list').querySelectorAll('button').forEach(b => b.onclick = () => { state.files.splice(+b.dataset.i, 1); renderFiles(); });
    $('ts-run').disabled = !state.files.length;
  }

  $('ts-logo-btn').onclick = () => $('ts-logo').click();
  $('ts-logo').onchange = () => {
    const f = $('ts-logo').files[0];
    if (!f) return;
    if (f.size > 5 * 1048576) { showError('حجم الشعار يجب ألا يتجاوز 5 ميجابايت'); return; }
    const r = new FileReader();
    r.onload = () => { state.logo = r.result; $('ts-logo-preview').src = r.result; toggleLogo(true); if (state.data) render(); };
    r.readAsDataURL(f);
  };
  $('ts-logo-clear').onclick = () => { state.logo = null; $('ts-logo').value = ''; toggleLogo(false); if (state.data) render(); };
  function toggleLogo(on) { $('ts-logo-preview').classList.toggle('hidden', !on); $('ts-logo-clear').classList.toggle('hidden', !on); }
  // signed-in users: start with the logo saved in their profile (still replaceable or removable here)
  document.addEventListener('profile:logo', e => { if (!state.logo) { state.logo = e.detail; $('ts-logo-preview').src = e.detail; toggleLogo(true); if (state.data) render(); } });

  function showError(msg) { $('ts-error').innerHTML = msg ? `<div class="alert error">${esc(msg)}</div>` : ''; }
  function busy(btn, on, text) {
    btn.disabled = on;
    if (on) { btn.dataset.html = btn.innerHTML; btn.innerHTML = `<span class="spinner"></span> ${text}`; }
    else if (btn.dataset.html) btn.innerHTML = btn.dataset.html;
  }

  $('ts-run').onclick = async () => {
    showError('');
    const fd = new FormData();
    state.files.forEach(f => fd.append('files', f));
    busy($('ts-run'), true, 'جارٍ التنظيم...');
    try {
      const res = await fetch(`/tools/${TOOL}/process`, {method: 'POST', body: fd});
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || 'تعذر معالجة الملفات');
      state.data = body;
      setupFilters();
      render();
      $('ts-result').classList.remove('hidden');
      $('ts-result').scrollIntoView({behavior: 'smooth'});
    } catch (e) { showError(e.message); }
    finally { busy($('ts-run'), false); }
  };

  function conflicts(entries) {
    const g = new Map();
    entries.forEach((e, i) => {
      if (!e.trainer || e.trainer === 'غير محدد') return;
      const k = [e.trainer, e.day, e.time_slot].join('|');
      if (!g.has(k)) g.set(k, []);
      g.get(k).push(i);
    });
    const out = new Set();
    for (const [k, idx] of g) {
      if (new Set(idx.map(i => entries[i].level + '|' + entries[i].subject)).size > 1) out.add(k);
    }
    return out;
  }

  function fillSelect(sel, items, all) {
    const cur = sel.value;
    sel.innerHTML = `<option value="">${all}</option>` + items.map(v => `<option>${esc(v)}</option>`).join('');
    if (items.includes(cur)) sel.value = cur;
  }
  function setupFilters() {
    const d = state.data;
    d.trainers = [...new Set(d.entries.map(e => e.trainer))].sort((a, b) => a.localeCompare(b, 'ar'));
    d.specialties = [...new Set(d.entries.map(e => e.specialty).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'ar'));
    fillSelect($('f-trainer'), d.trainers, 'كل المدربين');
    fillSelect($('f-specialty'), d.specialties, 'كل التخصصات');
    fillSelect($('f-day'), d.days, 'كل الأيام');
  }
  ['ts-title', 'ts-org', 'ts-author'].forEach(id => $(id).addEventListener('input', () => { if (state.data) render(); }));
  ['f-trainer', 'f-specialty', 'f-day', 'f-conflicts'].forEach(id => $(id).addEventListener('change', render));
  $('f-search').addEventListener('input', render);

  function filtered() {
    const t = $('f-trainer').value, s = $('f-specialty').value, d = $('f-day').value;
    const q = $('f-search').value.trim().toLowerCase(), onlyBad = $('f-conflicts').checked;
    const bad = conflicts(state.data.entries);
    return state.data.entries.map((e, i) => ({e, i})).filter(({e}) =>
      (!t || e.trainer === t) && (!s || e.specialty === s) && (!d || e.day === d) &&
      (!q || Object.values(e).join(' ').toLowerCase().includes(q)) &&
      (!onlyBad || bad.has([e.trainer, e.day, e.time_slot].join('|'))));
  }

  const T_COLORS = ['#2F6E9E', '#B8860B', '#8E4B6B', '#1F6B4C', '#5B4A7A', '#A33A2B', '#0F4C5C', '#7A5C2E', '#3D6B8E', '#6B3D5C'];
  const S_COLORS = ['#2F6E9E', '#1F6B4C', '#8E4B6B', '#B8860B', '#5B4A7A', '#0F4C5C', '#A0522D', '#3D6B8E', '#6B3D5C', '#4A6B2F'];
  const initial = name => (String(name).replace(/^(أ|د|م|ا)\.?\s*/, '').trim()[0] || '؟');
  const colorOf = (list, palette, v) => palette[Math.max(0, list.indexOf(v)) % palette.length];
  // the trainers as buttons: a click shows that trainer's timetable only (the hidden select still holds the choice)
  function renderPeople(bad) {
    const d = state.data, cur = $('f-trainer').value;
    const count = t => d.entries.filter(e => e.trainer === t).length;
    const badOf = t => [...bad].filter(k => k.startsWith(t + '|')).length;
    $('ts-people').innerHTML = `<button type="button" class="ts-pp${cur ? '' : ' on'}" data-tr=""><span class="ts-av all">ك</span>كل المدربين <small>${d.entries.length}</small></button>` +
      d.trainers.map(t => { const b = badOf(t); return `<button type="button" class="ts-pp${t === cur ? ' on' : ''}${b ? ' bad' : ''}" data-tr="${esc(t)}" aria-pressed="${t === cur}">
        <span class="ts-av" style="background:${colorOf(d.trainers, T_COLORS, t)}">${esc(initial(t))}</span>${esc(t)} <small>${count(t)}${b ? ` · ${b === 1 ? 'تعارض' : b + ' تعارضات'}` : ''}</small></button>`; }).join('');
  }
  $('ts-people').addEventListener('click', e => {
    const b = e.target.closest('[data-tr]'); if (!b) return;
    $('f-trainer').value = b.dataset.tr;
    render();
  });

  function render() {
    const d = state.data, rows = filtered(), bad = conflicts(d.entries);
    const byT = new Map();
    rows.forEach(r => { if (!byT.has(r.e.trainer)) byT.set(r.e.trainer, []); byT.get(r.e.trainer).push(r); });
    const days = $('f-day').value ? [$('f-day').value] : d.days;
    const trainers = [...byT.keys()].sort((a, b) => a.localeCompare(b, 'ar'));
    const sub = [$('ts-org').value.trim(), $('ts-author').value.trim() && `إعداد: ${$('ts-author').value.trim()}`].filter(Boolean).join(' · ');
    $('ts-summary').innerHTML = `<div><h2>${esc($('ts-title').value.trim() || 'الجدول التدريبي')}</h2>${sub ? `<div class="ts-m">${esc(sub)}</div>` : ''}</div>
      <div class="ts-cn"><div><b>${new Set(d.entries.map(e => e.trainer)).size}</b><span>مدرب</span></div><div><b>${d.entries.length}</b><span>حصة</span></div>
        ${d.specialties.length ? `<div><b>${d.specialties.length}</b><span>تخصص</span></div>` : ''}<div class="${bad.size ? 'bad' : ''}"><b>${bad.size}</b><span>تعارض</span></div></div>`;
    renderPeople(bad);
    const subjects = [...new Set(d.entries.map(e => e.subject).filter(Boolean))];
    const warn = [...(d.warnings || [])];
    if (bad.size) warn.unshift(`يوجد ${bad.size} حالة لنفس المدرب بأكثر من شعبة في نفس التوقيت (مظللة باللون الأحمر).`);
    $('ts-warnings').innerHTML = warn.map(w => `<div class="alert">${esc(w)}</div>`).join('');
    const logo = state.logo ? `<img src="${state.logo}" alt="">` : '';
    const title = $('ts-title').value.trim();
    $('ts-tables').innerHTML = trainers.length ? trainers.map(tr => {
      const cells = new Map();
      byT.get(tr).forEach(r => { const k = r.e.day + '|' + r.e.time_slot; if (!cells.has(k)) cells.set(k, []); cells.get(k).push(r); });
      const specs = [...new Set(byT.get(tr).map(r => r.e.specialty).filter(Boolean))].join('، ');
      const head = d.slots.map((s, i) => `<th><b>الفترة ${i + 1}</b><small>${esc(s.replace(' - ', ' – '))}</small></th>`).join('');
      const nBad = [...bad].filter(k => k.startsWith(tr + '|')).length;
      const mine = byT.get(tr), subs = [...new Set(mine.map(r => r.e.subject).filter(Boolean))];
      const body = days.map(day => `<tr><th class="day">${esc(day)}</th>${d.slots.map(s => {
        const list = cells.get(day + '|' + s) || [];
        const isBad = bad.has([tr, day, s].join('|'));
        const cls = isBad ? 'conflict' : list.length ? '' : 'empty';
        const html = list.map(({e}) => `<div class="ses" style="--c:${colorOf(subjects, S_COLORS, e.subject)}"><div class="s">${esc(e.subject)}</div><div class="m">${esc([e.level && `شعبة ${e.level}`, e.room].filter(Boolean).join(' · '))}</div></div>`).join('');
        return `<td class="${cls}" data-t="${esc(tr)}" data-d="${esc(day)}" data-s="${esc(s)}" tabindex="0" aria-label="${esc(`${day}، ${s}${list.length ? '' : '، فاضية'}`)}">${isBad ? '<em class="ts-cf">تعارض</em>' : ''}${html}</td>`;
      }).join('')}</tr>`).join('');
      return `<div class="sched">
        <div class="sched-head"><span class="ts-av big" style="background:${colorOf(d.trainers, T_COLORS, tr)}">${esc(initial(tr))}</span>
        <div class="ts-who"><div class="t">${esc(tr)} <button class="btn secondary sm no-print" data-rename="${esc(tr)}" aria-label="تعديل اسم المدرب">✎</button></div>
        <div class="muted">${esc([`${mine.length} ${mine.length > 2 && mine.length < 11 ? 'حصص' : 'حصة'}`, subs.join('، '), specs && 'التخصص: ' + specs, title].filter(Boolean).join(' · '))}</div></div>
        ${nBad ? `<span class="ts-cfb">${nBad === 1 ? 'تعارض واحد' : nBad + ' تعارضات'}</span>` : ''}${logo}</div>
        <div class="table-wrap"><table class="tt"><thead><tr><th class="day">اليوم / الفترة</th>${head}</tr></thead><tbody>${body}</tbody></table></div></div>`;
    }).join('') : '<div class="card"><p class="muted">لا توجد نتائج مطابقة للفلاتر الحالية.</p></div>';
    $('ts-tables').querySelectorAll('td[data-t]').forEach(td => {
      td.onclick = () => openCell(td.dataset.t, td.dataset.d, td.dataset.s);
      td.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); td.click(); } };
    });
    $('ts-tables').querySelectorAll('[data-rename]').forEach(b => b.onclick = () => rename(b.dataset.rename, b));
  }

  async function rename(old, btn) {
    const name = await window.inlineName(btn.closest('.sched-head'), {value: old, label: 'الاسم الجديد للمدرب', max: 80});
    if (!name || name === old) return;
    state.data.entries.forEach(e => { if (e.trainer === old) e.trainer = name.trim(); });
    if ($('f-trainer').value === old) $('f-trainer').value = '';
    setupFilters();
    render();
  }

  function options(list, cur) { return list.map(v => `<option ${v === cur ? 'selected' : ''}>${esc(v)}</option>`).join(''); }
  function entryForm(e, i) {
    const d = state.data;
    const inp = f => `<label class="field">${FIELDS[f]}<input type="text" data-f="${f}" value="${esc(e[f])}"></label>`;
    return `<div class="entry-edit" data-i="${i}">${inp('subject')}${inp('level')}${inp('room')}${inp('specialty')}${inp('trainer')}
      <label class="field">اليوم<select data-f="day">${options(d.days, e.day)}</select></label>
      <label class="field">الفترة<select data-f="time_slot">${options(d.slots, e.time_slot)}</select></label>
      <div class="full"><button type="button" class="btn secondary sm" data-del>حذف الحصة</button></div></div>`;
  }
  function openCell(trainer, day, slot) {
    state.cell = {trainer, day, slot};
    const list = state.data.entries.map((e, i) => ({e, i})).filter(({e}) => e.trainer === trainer && e.day === day && e.time_slot === slot);
    $('ts-dlg-title').textContent = `${trainer} — ${day} — ${slot}`;
    $('ts-dlg-body').innerHTML = list.length ? list.map(({e, i}) => entryForm(e, i)).join('') : '';
    if (!list.length) addBlank();
    bindDel();
    $('ts-dialog').showModal();
  }
  function addBlank() {
    const {trainer, day, slot} = state.cell;
    $('ts-dlg-body').insertAdjacentHTML('beforeend', entryForm({trainer, day, time_slot: slot, subject: '', level: '', room: '', specialty: ''}, 'new'));
    bindDel();
  }
  function bindDel() { $('ts-dlg-body').querySelectorAll('[data-del]').forEach(b => b.onclick = () => { const box = b.closest('.entry-edit'); box.dataset.deleted = '1'; box.classList.add('hidden'); }); }
  $('ts-dlg-add').onclick = addBlank;
  $('ts-dialog').addEventListener('close', () => {
    if ($('ts-dialog').returnValue !== 'save') return;
    const entries = state.data.entries, remove = new Set();
    $('ts-dlg-body').querySelectorAll('.entry-edit').forEach(box => {
      const rec = {};
      box.querySelectorAll('[data-f]').forEach(el => rec[el.dataset.f] = el.value.trim());
      rec.trainer = rec.trainer || 'غير محدد';
      if (box.dataset.i === 'new') { if (!box.dataset.deleted && rec.subject) entries.push(rec); }
      else if (box.dataset.deleted) remove.add(+box.dataset.i);
      else Object.assign(entries[+box.dataset.i], rec);
    });
    state.data.entries = entries.filter((_, i) => !remove.has(i));
    setupFilters();
    render();
  });

  document.querySelectorAll('[data-export]').forEach(btn => btn.onclick = async () => {
    const fmt = btn.dataset.export;
    const entries = $('ts-export-filtered').checked ? filtered().map(r => r.e) : state.data.entries;
    if (!entries.length) { alert('لا توجد بيانات للتحميل'); return; }
    busy(btn, true, 'جارٍ التجهيز...');
    try {
      const res = await fetch(`/tools/${TOOL}/export/${fmt}`, {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({entries, logo: state.logo, title: $('ts-title').value.trim(),
          organization: $('ts-org').value.trim(), author: $('ts-author').value.trim()})});
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || 'تعذر تجهيز الملف');
      const blob = await res.blob();
      const name = (res.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/)?.[1] || `schedules.${fmt}`;
      const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(blob), download: name});
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    } catch (e) { alert(e.message); }
    finally { busy(btn, false); }
  });

  // drafts, reopening from "ملفاتي" and quick preview (workflow.js): the work is the list of sessions plus the header
  (window.WORK_TOOLS = window.WORK_TOOLS || []).push({
    id: TOOL, formats: ['pdf', 'xlsx'],
    title: () => $('ts-title').value.trim() || (state.data ? `${state.data.entries.length} حصة` : ''),
    collect: () => (state.data && state.data.entries.length ? {entries: state.data.entries, logo: state.logo,
      title: $('ts-title').value.trim(), organization: $('ts-org').value.trim(), author: $('ts-author').value.trim()} : null),
    apply: d => {
      state.data = {entries: (Array.isArray(d.entries) ? d.entries : []).filter(e => e && typeof e === 'object')};
      [['ts-title', 'title'], ['ts-org', 'organization'], ['ts-author', 'author']].forEach(([id, k]) => { if (typeof d[k] === 'string') $(id).value = d[k]; });
      showError('');
      setupFilters();
      render();
      $('ts-result').classList.remove('hidden');
    },
  });
})();
