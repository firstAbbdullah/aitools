// جداول المعلمين: the manager or the vice (مشرف التدريب) sets each member's week with rooms, and sends it to them.
(() => {
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const ORD = ['الأولى', 'الثانية', 'الثالثة', 'الرابعة', 'الخامسة', 'السادسة', 'السابعة', 'الثامنة', 'التاسعة', 'العاشرة'];
  const clock = t => { let h = +t.slice(0, 2); const m = t.slice(3); const pm = h >= 12; h = h % 12 || 12; return `${h}:${m} ${pm ? 'م' : 'ص'}`; };
  const api = async (url, opts = {}) => {
    const res = await fetch(url, {headers: {'Content-Type': 'application/json'}, ...opts});
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail || 'تعذّر الطلب');
    return body;
  };
  const say = (id, text, err) => { $(id).innerHTML = text ? `<div class="alert ${err ? 'error' : 'ok'}" role="status">${esc(text)}</div>` : ''; };
  const stamp = v => v ? new Date(v).toLocaleString('ar-SA-u-ca-gregory', {day: 'numeric', month: 'long', hour: 'numeric', minute: '2-digit'}) : '';
  let S = null, rooms = [], periods = [], member = null, cells = {}, day = Math.min(new Date().getDay(), 4);

  // ---- rooms and period times ----
  const nextRoom = () => { let n = 1; while (rooms.includes(`قاعة ${n}`)) n++; return `قاعة ${n}`; };
  function drawSetup() {
    $('ot-rooms').innerHTML = rooms.length ? rooms.map((r, i) => `<span class="ot-room"><input type="text" maxlength="30" value="${esc(r)}" data-room="${i}" aria-label="اسم القاعة">
      <button type="button" class="icon-btn" data-room-del="${i}" aria-label="حذف ${esc(r)}">×</button></span>`).join('')
      : '<p class="muted">لا قاعات بعد. أضف القاعات بالزر، وتُرقَّم تلقائيًا: قاعة 1، قاعة 2…</p>';
    $('ot-times').innerHTML = periods.map((p, i) => `<div class="row"><span class="tt-num">${ORD[i] || i + 1}</span>
      <label class="field">تبدأ<input type="time" data-ps="${i}" value="${p.start}"></label><label class="field">تنتهي<input type="time" data-pe="${i}" value="${p.end}"></label>
      <button type="button" class="btn ghost sm" data-pdel="${i}" aria-label="حذف الحصة">✕</button></div>`).join('');
    $('ot-time-add').disabled = periods.length >= S.max_periods;
    $('ot-room-add').disabled = $('ot-room-many').disabled = rooms.length >= S.max_rooms;
  }
  $('ot-rooms').oninput = e => { const i = e.target.dataset.room; if (i !== undefined) rooms[+i] = e.target.value; };
  $('ot-rooms').onclick = e => { const b = e.target.closest('[data-room-del]'); if (b) { rooms.splice(+b.dataset.roomDel, 1); drawSetup(); } };
  $('ot-room-add').onclick = () => {
    const name = $('ot-room-name').value.trim() || nextRoom();
    if (!rooms.includes(name)) rooms.push(name);
    $('ot-room-name').value = ''; drawSetup();
  };
  $('ot-room-name').onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); $('ot-room-add').click(); } };
  $('ot-room-many').onclick = () => $('ot-many-row').classList.toggle('hidden');
  $('ot-many-go').onclick = () => {
    const n = Math.max(1, Math.min(+$('ot-many').value || 0, S.max_rooms - rooms.length));
    for (let k = 0; k < n; k++) rooms.push(nextRoom());
    $('ot-many-row').classList.add('hidden'); drawSetup();
  };
  $('ot-times').oninput = e => {
    const s = e.target.dataset.ps, t = e.target.dataset.pe;
    if (s !== undefined) periods[+s].start = e.target.value;
    if (t !== undefined) periods[+t].end = e.target.value;
  };
  $('ot-times').onclick = e => { const b = e.target.closest('[data-pdel]'); if (b) { periods.splice(+b.dataset.pdel, 1); drawSetup(); } };
  $('ot-time-add').onclick = () => {
    const last = periods[periods.length - 1];
    const add = (t, m) => { const x = +t.slice(0, 2) * 60 + +t.slice(3) + m; return `${String(Math.floor(x / 60) % 24).padStart(2, '0')}:${String(x % 60).padStart(2, '0')}`; };
    periods.push(last ? {start: last.end, end: add(last.end, 45)} : {start: '07:00', end: '07:45'}); drawSetup();
  };
  $('ot-setup-save').onclick = async e => {
    const btn = e.currentTarget; btn.disabled = true;
    try {
      S = await api('/school/api/timetables/setup', {method: 'PUT', body: JSON.stringify({rooms: rooms.map(r => r.trim()).filter(Boolean), periods})});
      rooms = [...S.rooms]; periods = S.periods.map(p => ({...p})); drawSetup(); drawWeek();
      say('ot-setup-msg', 'حُفظت القاعات وأوقات الحصص.');
    } catch (err) { say('ot-setup-msg', err.message, true); }
    btn.disabled = false;
  };

  // ---- one member's week ----
  // edits not sent yet are kept per member while the page is open, so moving between members loses nothing
  const drafts = {};
  const sentOf = uid => (S.members[uid] || {}).cells || {};
  const same = (a, b) => JSON.stringify(Object.entries(a).sort()) === JSON.stringify(Object.entries(b).sort());
  const status = uid => drafts[uid] && !same(drafts[uid], sentOf(uid)) ? 'draft' : (S.members[uid] || {}).sent_at ? 'sent' : 'none';
  const CHIP = {sent: ['ok', 'أُرسل'], draft: ['mid', 'لم يُرسل بعد'], none: ['no', 'لم يُبدأ']};
  const busy = (key, room) => room && Object.entries(S.members).find(([uid, m]) => uid !== String(member) && (m.cells[key] || {}).room === room);
  const who = uid => (S.people.find(p => String(p.id) === uid) || {}).name || '';
  const nameOf = uid => (S.people.find(p => String(p.id) === uid) || {}).name || '';
  const taught = () => Object.keys(cells).filter(k => +k.split('-')[1] < S.periods.length).length;
  // one colour for each subject (or class when there is no subject), the same wherever it shows
  const TONES = 6;
  const toneOf = c => { const s = (c.subject || c.course || '').trim(); let h = 0; for (const ch of s) h = (h * 31 + ch.codePointAt(0)) >>> 0; return h % TONES; };
  const slots = () => S.days.length * S.periods.length || 1;
  const filled = uid => Object.keys(uid === member ? cells : (drafts[uid] || sentOf(uid))).filter(k => +k.split('-')[1] < S.periods.length).length;
  function drawPeople() {
    $('ot-people-n').textContent = `(${S.people.length})`;
    $('ot-plist').innerHTML = S.people.map(p => {
      const [cls, label] = CHIP[status(String(p.id))];
      return `<button type="button" role="listitem" class="ot-p${String(p.id) === member ? ' on' : ''}" data-p="${p.id}"${String(p.id) === member ? ' aria-current="true"' : ''}>
        <span class="ot-av" aria-hidden="true">${esc((p.name.replace(/^أ\.\s*/, '').trim()[0]) || '؟')}</span>
        <span><b>${esc(p.name)}</b><small>${esc(p.role)}</small><i class="ot-meter" title="${filled(String(p.id))} حصة من ${slots()}"><i style="width:${Math.round(100 * Math.min(1, filled(String(p.id)) / slots()))}%"></i></i></span><span class="ot-chip ${cls}">${label}</span></button>`;
    }).join('') || '<p class="muted">لا يوجد أعضاء بعد؛ ادعُهم من تبويب «الأعضاء والدعوة».</p>';
  }
  function drawGrid() {
    const head = `<div class="ot-gh"></div>` + S.days.map((n, d) => `<button type="button" class="ot-gh ot-gday${d === day ? ' on' : ''}" data-gd="${d}" title="اختر اليوم للنسخ">${n}</button>`).join('');
    const rows = S.periods.map((p, i) => `<div class="ot-gp"><b>${ORD[i] || i + 1}</b><small>${clock(p.start)}</small></div>` + S.days.map((_, d) => {
      const k = `${d}-${i}`, c = cells[k], clash = c && busy(k, c.room);
      if (!c) return `<button type="button" class="ot-gc empty" data-cell="${k}" aria-label="${S.days[d]}، الحصة ${ORD[i] || i + 1}: فارغة">+</button>`;
      return `<button type="button" class="ot-gc t${toneOf(c)}${clash ? ' warn' : ''}" data-cell="${k}" aria-label="${S.days[d]}، الحصة ${ORD[i] || i + 1}">
        <b><bdi>${esc(c.course)}</bdi></b><span>${esc([c.subject, c.room].filter(Boolean).join(' · '))}</span>
        ${clash ? `<em>القاعة محجوزة لـ<bdi>${esc(who(clash[0]))}</bdi></em>` : ''}</button>`;
    }).join('')).join('');
    $('ot-grid').style.setProperty('--days', S.days.length);
    $('ot-grid').innerHTML = head + rows;
    const clashes = Object.entries(cells).filter(([k, c]) => +k.split('-')[1] < S.periods.length && busy(k, c.room)).length;
    $('ot-tally').innerHTML = `${taught()} حصة من ${slots()}${clashes ? ` · <b class="ot-tally-x">${clashes === 1 ? 'تعارض واحد' : clashes === 2 ? 'تعارضان' : `${clashes} تعارضات`} في القاعات</b>` : ''}`;
  }
  function drawWeek() {
    drawPeople();
    if (!member) { $('ot-grid').innerHTML = $('ot-rows').innerHTML = ''; $('ot-week-h').textContent = 'جدول معلم'; return; }
    const n = taught();
    $('ot-week-h').textContent = `${nameOf(member)}${n ? ` · ${n} ${n === 1 ? 'حصة' : n === 2 ? 'حصتان' : n <= 10 ? 'حصص' : 'حصة'}` : ''}`;
    const sent = (S.members[member] || {}).sent_at;
    $('ot-sent').textContent = (sent ? `أُرسل آخر جدول ${stamp(sent)}. إن عدّل عليه بعدها فتعديله في جدوله هو.` : 'لم يُرسل له جدول بعد.')
      + (status(member) === 'draft' ? ' عندك تعديلات لم تُرسل.' : '');
    $('ot-copy').textContent = `نسخ حصص ${S.days[day]} لكل الأيام`;
    drawGrid();
    const count = d => S.periods.filter((_, k) => cells[`${d}-${k}`]).length || '';
    $('ot-days').innerHTML = S.days.map((n, i) => `<button type="button" role="tab" class="tt-day${i === day ? ' on' : ''}" aria-selected="${i === day}" data-d="${i}">${n}<small>${count(i)}</small></button>`).join('');
    $('ot-rows').innerHTML = S.periods.map((p, i) => {
      const k = `${day}-${i}`, c = cells[k] || {}, clash = busy(k, c.room);
      return `<div class="tt-row ot-row${c.course ? ' set' : ''}"><span class="tt-num">${ORD[i] || i + 1}<small>${clock(p.start)} – ${clock(p.end)}</small></span>
        <input type="text" maxlength="60" data-k="course" data-i="${i}" value="${esc(c.course || '')}" placeholder="الصف (فراغ: بلا حصة)" list="ot-courses" aria-label="صف الحصة ${ORD[i] || i + 1}">
        <input type="text" maxlength="40" data-k="subject" data-i="${i}" value="${esc(c.subject || '')}" placeholder="المادة" aria-label="مادة الحصة ${ORD[i] || i + 1}" ${c.course ? '' : 'disabled'}>
        <select data-k="room" data-i="${i}" aria-label="قاعة الحصة ${ORD[i] || i + 1}" ${c.course ? '' : 'disabled'}><option value="">— بلا قاعة —</option>${S.rooms.map(r => `<option ${r === c.room ? 'selected' : ''}>${esc(r)}</option>`).join('')}</select>
        ${clash ? `<span class="ot-clash" role="alert">القاعة محجوزة في هذه الحصة لـ <bdi>${esc(who(clash[0]))}</bdi></span>` : ''}</div>`;
    }).join('');
  }
  $('ot-days').onclick = e => { const b = e.target.closest('[data-d]'); if (b) { day = +b.dataset.d; drawWeek(); } };
  $('ot-rows').oninput = e => {
    const k = `${day}-${e.target.dataset.i}`, f = e.target.dataset.k; if (!f) return;
    const c = cells[k] || (cells[k] = {course: '', subject: '', room: ''});
    c[f] = e.target.value;
    if (f === 'course' && !c.course.trim()) delete cells[k];
    if (f !== 'subject') { const at = e.target.selectionStart; drawWeek(); const el = $('ot-rows').querySelector(`[data-k="${f}"][data-i="${e.target.dataset.i}"]`); if (el) { el.focus(); if (at != null && el.setSelectionRange) el.setSelectionRange(at, at); } }
    else drawPeople();
  };
  // the small form of one period
  const dlg = $('ot-dlg');
  let editing = null;
  function clashNote() {
    const c = busy(editing, $('ot-d-room').value);
    $('ot-d-clash').classList.toggle('hidden', !c);
    $('ot-d-clash').innerHTML = c ? `هذه القاعة محجوزة في هذه الحصة لـ <bdi>${esc(who(c[0]))}</bdi>. اختر قاعة أخرى أو احفظ إن كان مقصودًا.` : '';
  }
  function openCell(k) {
    editing = k;
    const [d, i] = k.split('-').map(Number), c = cells[k] || {};
    $('ot-dlg-h').textContent = `${S.days[d]} · الحصة ${ORD[i] || i + 1} (${clock(S.periods[i].start)} – ${clock(S.periods[i].end)})`;
    $('ot-d-course').value = c.course || ''; $('ot-d-subject').value = c.subject || '';
    $('ot-d-room').innerHTML = `<option value="">— بلا قاعة —</option>${S.rooms.map(r => `<option ${r === c.room ? 'selected' : ''}>${esc(r)}</option>`).join('')}`;
    $('ot-d-clear').classList.toggle('hidden', !cells[k]);
    clashNote();
    dlg.showModal(); $('ot-d-course').focus();
  }
  $('ot-d-room').onchange = clashNote;
  $('ot-dlg-form').onsubmit = e => {
    e.preventDefault();
    const course = $('ot-d-course').value.trim();
    if (course) cells[editing] = {course, subject: $('ot-d-subject').value.trim(), room: $('ot-d-room').value};
    else delete cells[editing];
    dlg.close(); drawWeek();
  };
  $('ot-d-clear').onclick = () => { delete cells[editing]; dlg.close(); drawWeek(); };
  $('ot-d-cancel').onclick = () => dlg.close();
  $('ot-grid').onclick = e => {
    const c = e.target.closest('[data-cell]'); if (c) return openCell(c.dataset.cell);
    const d = e.target.closest('[data-gd]'); if (d) { day = +d.dataset.gd; drawWeek(); }
  };
  $('ot-plist').onclick = e => { const b = e.target.closest('[data-p]'); if (b) { $('ot-member').value = b.dataset.p; pick(b.dataset.p); } };
  $('ot-copy').onclick = () => {
    for (let d = 0; d < S.days.length; d++) {
      if (d === day) continue;
      S.periods.forEach((_, i) => { const c = cells[`${day}-${i}`]; if (c) cells[`${d}-${i}`] = {...c}; else delete cells[`${d}-${i}`]; });
    }
    drawWeek(); say('ot-msg', `نُسخت حصص ${S.days[day]} لباقي الأيام؛ عدّل ما يختلف ثم أرسل.`);
  };
  async function pick(id) {
    member = id ? String(id) : null;
    if (member && !drafts[member]) drafts[member] = JSON.parse(JSON.stringify(sentOf(member)));
    cells = member ? drafts[member] : {};
    say('ot-msg', ''); drawWeek();
    if (!member) return;
    try {
      const r = await api(`/school/api/timetables/${member}/courses`);
      $('ot-courses').innerHTML = r.courses.map(n => `<option value="${esc(n)}">`).join('');
    } catch { $('ot-courses').innerHTML = ''; }
  }
  $('ot-member').onchange = e => pick(e.target.value);
  $('ot-send').onclick = async e => {
    if (!member) return;
    const btn = e.currentTarget; btn.disabled = true;
    try {
      const r = await api(`/school/api/timetables/${member}`, {method: 'PUT', body: JSON.stringify({cells})});
      S = r.state; cells = drafts[member] = JSON.parse(JSON.stringify(sentOf(member))); drawWeek();
      const bits = ['أُرسل الجدول، ويظهر الآن في «صفوفي» عنده.'];
      if (r.made.length) bits.push(`أُضيفت له: ${r.made.join('، ')}.`);
      if ((r.subjects || []).length) bits.push(`وفي بنك الأسئلة: ${r.subjects.join('، ')}.`);
      if (r.skipped.length) bits.push(`لم تُضف: ${r.skipped.join('، ')} (مؤرشفة عنده أو اكتمل عدد صفوفه).`);
      if (r.conflicts.length) bits.push(`تنبيه: ${r.conflicts.map(c => `${c.room} يوم ${c.day} الحصة ${c.period} محجوزة لـ${c.with}`).join('؛ ')}.`);
      say('ot-msg', bits.join(' '), !!r.conflicts.length);
    } catch (err) { say('ot-msg', err.message, true); }
    btn.disabled = false;
  };
  window.addEventListener('beforeunload', e => { if (S && Object.keys(drafts).some(u => status(u) === 'draft')) { e.preventDefault(); e.returnValue = ''; } });

  api('/school/api/timetables').then(st => {
    S = st; rooms = [...S.rooms]; periods = S.periods.map(p => ({...p}));
    $('ot-member').innerHTML = S.people.map(p => `<option value="${p.id}">${esc(p.name)} — ${esc(p.role)}</option>`).join('');
    drawSetup();
    const first = S.people.find(p => p.role !== (S.people[0] || {}).role) || S.people[0];
    if (first) $('ot-member').value = first.id;
    pick(first && first.id);
  }).catch(err => say('ot-msg', err.message, true));
})();
