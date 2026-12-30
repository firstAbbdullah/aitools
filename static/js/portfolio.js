/* «ملف الإنجاز»: the step-by-step wizard. The whole state is one object (S), kept in sessionStorage so every
   step survives a reload and going back and forth. */
(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const CFG = JSON.parse($('pf-data').textContent);
  const STEPS = 8;
  const SS_STATE = 'pf-state';
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const toast = (html, kind) => (window.platformToast ? window.platformToast(html, kind) : null);
  const confirmBox = (msg, opts) => (window.platformConfirm ? window.platformConfirm(msg, opts) : Promise.resolve(window.confirm(msg)));
  // «name» (PDF): an extension after Arabic text would be shown on the wrong side, so it goes in its own badge
  const stem = n => String(n || '').replace(/\.[A-Za-z0-9]{2,5}$/, '');
  const kb = n => (n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB');
  const DAYS = ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس'];
  const CATS = {qualification: 'المؤهل العلمي', cv: 'السيرة الذاتية', certificate: 'الدورات والشهادات'};
  const OUTPUTS = [['personal', 'المؤهل العلمي والسيرة الذاتية والشهادات'], ['schedule', 'الجدول الدراسي'], ['curriculum', 'خطة توزيع المنهج'], ['lesson', 'إعداد الدرس'],
    ['activities', 'أنشطة الصف'], ['decks', 'عروض الدروس والاختبارات'], ['remedial', 'حالات الضعف وعلاجها']];
  const FMT = {pdf: 'PDF', zip: 'ZIP', docx: 'Word'};

  const blank = () => ({version: 1, step: 1, personal: [], files: {}, logo: null, colors: null, schedule: {}, curriculum: {weeks: 10, linked: true, header: {calendar: 'gregorian'}},
    lesson: {questions: 12, slides: 8}, activities: {mode: 'groups'}, decks: [], remedial: {cases: [], evidence: []},
    export: {outputs: OUTPUTS.map(o => o[0]), bundles: ['pdf']}});
  let S = blank();
  let lastBuild = null;

  // ---------------------------------------------------------------- helpers
  function msg(text, kind) {
    const box = $('pf-msg');
    box.innerHTML = text ? `<div class="alert ${kind || ''}" role="${kind === 'error' ? 'alert' : 'status'}">${esc(text)}</div>` : '';
    if (text && kind === 'error') box.scrollIntoView({block: 'nearest', behavior: 'smooth'});
  }
  async function api(url, opts = {}) {
    const init = {method: opts.method || 'GET', headers: {}};
    if (opts.json !== undefined) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(opts.json); }
    if (opts.form) init.body = opts.form;
    const res = await fetch(url, init);
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (!res.ok) {
      const d = data && data.detail;
      throw new Error(typeof d === 'string' ? d : (res.status === 413 ? 'حجم الملف أكبر من المسموح.' : 'تعذّر إتمام الطلب، حاول مرة أخرى.'));
    }
    return data;
  }
  function busy(btn, on, label) {
    if (!btn) return;
    if (on) { btn.dataset.label = btn.textContent; btn.textContent = label || 'جارٍ العمل…'; btn.disabled = true; btn.setAttribute('aria-busy', 'true'); }
    else { btn.textContent = btn.dataset.label || btn.textContent; btn.disabled = false; btn.removeAttribute('aria-busy'); }
  }
  const get = (path) => path.split('.').reduce((o, k) => (o == null ? undefined : o[k]), S);
  function set(path, value) {
    const keys = path.split('.'), last = keys.pop();
    let o = S;
    for (const k of keys) { if (typeof o[k] !== 'object' || o[k] === null) o[k] = {}; o = o[k]; }
    o[last] = value;
    touch();
  }
  function touch() {
    try { sessionStorage.setItem(SS_STATE, JSON.stringify(S)); } catch (e) { /* storage full: the page still works */ }
    renderProgress();
  }

  // ---------------------------------------------------------------- completion and navigation
  const done = {
    1: () => !!(S.personal && S.personal.length),
    2: () => !!(S.schedule && S.schedule.result),
    3: () => !!(S.curriculum && S.curriculum.result),
    4: () => !!(S.lesson && S.lesson.pack),
    5: () => !!(S.activities && S.activities.pack),
    6: () => !!(S.decks && S.decks.length),
    7: () => !!(S.remedial && (S.remedial.cases.length || S.remedial.evidence.length)),
    8: () => !!lastBuild,
  };
  function renderProgress() {
    let n = 0;
    for (let i = 1; i <= STEPS; i++) {
      const ok = done[i]();
      if (ok) n++;
      const b = $('pf-step-' + i);
      b.classList.toggle('done', ok);
      b.querySelector('.pf-step-state').textContent = ok ? ' (مكتملة)' : '';
      if (i === S.step) b.setAttribute('aria-current', 'step'); else b.removeAttribute('aria-current');
    }
    $('pf-progress-bar').style.width = (100 * n / STEPS) + '%';
    $('pf-progress').setAttribute('aria-valuenow', n);
    $('pf-progress-label').textContent = `اكتمل ${n} من ${STEPS} خطوات`;
    $('pfi-arc').setAttribute('stroke-dasharray', `${264 * n / STEPS} 264`);
    $('pfi-arc').style.opacity = n ? 1 : 0;
    $('pfi-ring-n').textContent = `${n}/${STEPS}`;
    $('pfi-count').textContent = `${n} من ${STEPS} خطوات`;
    let next = 1; while (next < STEPS && done[next]()) next++;
    const rb = $('pf-resume'); rb.dataset.resume = next;
    rb.textContent = n === STEPS ? 'افتح المراجعة والتصدير' : `أكمل من الخطوة ${next}`;
  }
  function go(step, focus) {
    S.step = Math.max(1, Math.min(STEPS, step));
    document.querySelectorAll('.pf-panel').forEach(p => { p.hidden = +p.dataset.step !== S.step; });
    $('pf-prev').disabled = S.step === 1;
    $('pf-next').hidden = S.step === STEPS;
    $('pf-where').textContent = `الخطوة ${S.step} من ${STEPS}`;
    const nameOf = i => { const l = document.querySelector(`#pf-step-${i} .pf-step-label`); return l ? l.textContent.trim() : ''; };
    if (S.step > 1) $('pf-prev').textContent = `السابق: ${nameOf(S.step - 1)}`;
    if (S.step < STEPS) $('pf-next').textContent = `التالي: ${nameOf(S.step + 1)}`;
    renderStep(S.step);
    renderProgress();
    msg('');
    try { sessionStorage.setItem(SS_STATE, JSON.stringify(S)); } catch (e) { /* ignore */ }
    if (focus) { const h = document.querySelector(`.pf-panel[data-step="${S.step}"] h2`); if (h) { h.setAttribute('tabindex', '-1'); h.focus(); } }
  }

  // ---------------------------------------------------------------- bound fields (data-bind="a.b.c")
  function fillBound(root) {
    (root || document).querySelectorAll('[data-bind]').forEach(el => {
      const v = get(el.dataset.bind);
      if (el.type === 'checkbox') el.checked = !!v;
      else el.value = v == null ? '' : v;
    });
  }
  document.addEventListener('input', e => {
    const el = e.target.closest('[data-bind]');
    if (!el || el.type === 'checkbox') return;
    set(el.dataset.bind, el.type === 'number' ? (el.value === '' ? null : +el.value) : el.value);
  });
  document.addEventListener('change', e => {
    const el = e.target.closest('[data-bind]');
    if (el && (el.type === 'checkbox' || el.tagName === 'SELECT')) set(el.dataset.bind, el.type === 'checkbox' ? el.checked : el.value);
  });

  // ---------------------------------------------------------------- uploads (step 1 and the tool steps)
  async function upload(file, role) {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('role', role);
    return (await api('/portfolio/api/files', {method: 'POST', form: fd})).file;
  }
  const forget = f => api('/portfolio/api/files/' + encodeURIComponent(f.id), {method: 'DELETE'}).catch(() => {});
  // drag and drop: a zone lights up under dragged files and hands the dropped files to its own handler
  const dropHandlers = new Map();
  document.querySelectorAll('.pf-drop').forEach(zone => {
    ['dragenter', 'dragover'].forEach(ev => zone.addEventListener(ev, e => { e.preventDefault(); zone.classList.add('over'); }));
    zone.addEventListener('dragleave', () => zone.classList.remove('over'));
    zone.addEventListener('drop', e => {
      e.preventDefault();
      zone.classList.remove('over');
      const files = [...((e.dataTransfer && e.dataTransfer.files) || [])];
      const handle = dropHandlers.get(zone);
      if (files.length && handle) handle(files);
    });
  });

  // ---------------------------------------------------------------- step 1: the teacher's own documents
  function renderDocs() {
    const list = $('pf-docs'), docs = S.personal = S.personal || [];
    $('pf-docs-empty').hidden = docs.length > 0;
    list.innerHTML = '';
    docs.forEach((d, i) => {
      const li = document.createElement('li');
      li.className = 'pf-doc' + (d.missing ? ' missing' : '');
      li.innerHTML = `<span class="pf-doc-file"><span class="pf-chip-name">«${esc(stem(d.name))}»</span> <span class="badge">${esc((d.ext || '').toUpperCase())}</span> <span class="muted">${kb(d.size || 0)}</span>${d.missing ? '<span class="pf-doc-gone" role="alert">لم يعد هذا الملف على الخادم؛ احذفه وارفعه مرة أخرى.</span>' : ''}</span>
        <label class="field">النوع<select data-k="category">${Object.entries(CATS).map(([k, l]) => `<option value="${k}"${d.category === k ? ' selected' : ''}>${l}</option>`).join('')}</select></label>
        <label class="field pf-doc-title">العنوان في ملف الإنجاز<input type="text" maxlength="160" data-k="title" value="${esc(d.title || '')}"></label>
        <span class="row pf-doc-tools"><button type="button" class="btn ghost sm" data-up aria-label="نقل «${esc(d.title || d.name)}» للأعلى"${i ? '' : ' disabled'}>▲</button><button type="button" class="btn ghost sm" data-down aria-label="نقل «${esc(d.title || d.name)}» للأسفل"${i < docs.length - 1 ? '' : ' disabled'}>▼</button><button type="button" class="btn ghost sm" data-del aria-label="حذف «${esc(d.title || d.name)}»">حذف</button></span>`;
      li.querySelectorAll('[data-k]').forEach(el => el.addEventListener(el.tagName === 'SELECT' ? 'change' : 'input', () => { d[el.dataset.k] = el.value; touch(); }));
      const move = to => { docs.splice(to, 0, docs.splice(i, 1)[0]); touch(); renderDocs(); list.children[to].querySelector(to < i ? '[data-up]' : '[data-down]').focus(); };
      li.querySelector('[data-up]').onclick = () => move(i - 1);
      li.querySelector('[data-down]').onclick = () => move(i + 1);
      li.querySelector('[data-del]').onclick = async () => {
        if (!await confirmBox(`حذف «${d.title || d.name}» من ملف الإنجاز؟`, {ok: 'حذف', danger: true})) return;
        forget(d); docs.splice(i, 1); touch(); renderDocs();
      };
      list.appendChild(li);
    });
  }
  async function addPersonal(files) {
    const room = CFG.limits.personal - S.personal.length;
    if (room <= 0) { msg(`وصلت إلى الحد الأقصى (${CFG.limits.personal} ملفًا).`, 'error'); return; }
    const drop = $('pf-personal-drop'), errors = [];
    drop.classList.add('busy');
    let added = 0;
    for (const file of files.slice(0, room)) {  // one by one: each file is checked on its own
      try {
        const f = await upload(file, 'personal');
        S.personal.push({...f, category: f.category || 'certificate', title: stem(f.name)});
        added++; touch(); renderDocs();
      } catch (err) { errors.push(`«${file.name}»: ${err.message}`); }
    }
    drop.classList.remove('busy');
    if (files.length > room) errors.push(`أُضيف ${room} فقط؛ الحد الأقصى ${CFG.limits.personal} ملفًا.`);
    if (errors.length) msg((added ? `أُضيف ${added} من ${files.length}. ` : '') + errors.join(' · '), 'error');
    else msg(added === 1 ? 'تمت إضافة الملف. راجع نوعه وعنوانه.' : `تمت إضافة ${added} ملفات. راجع نوع كل ملف وعنوانه.`, 'ok');
  }
  $('pf-personal-file').addEventListener('change', e => {
    const files = [...e.target.files];
    e.target.value = '';
    if (files.length) addPersonal(files);
  });
  dropHandlers.set($('pf-personal-drop'), addPersonal);

  // ---------------------------------------------------------------- the file of each tool step
  function fileChip(f, onRemove) {
    const div = document.createElement('div');
    div.className = 'pf-chip';
    div.innerHTML = `<span class="pf-chip-name">«${esc(stem(f.name))}»</span> <span class="badge">${esc((f.ext || '').toUpperCase())}</span> <span class="muted">${kb(f.size || 0)}</span>`;
    if (onRemove) {
      const x = document.createElement('button');
      x.type = 'button'; x.className = 'btn ghost sm'; x.textContent = 'إزالة';
      x.setAttribute('aria-label', `إزالة الملف ${f.name}`);
      x.onclick = onRemove;
      div.appendChild(x);
    }
    return div;
  }
  function renderFiles() {
    document.querySelectorAll('[data-file-of]').forEach(box => {
      const slot = box.dataset.fileOf, f = S.files[slot];
      box.innerHTML = '';
      if (f) box.appendChild(fileChip(f, async () => {
        if (!await confirmBox(`إزالة «${f.name}»؟`, {ok: 'إزالة', danger: true})) return;
        forget(f); delete S.files[slot]; touch(); renderFiles();
      }));
      else if (slot === 'activities' && S.files.lesson) box.innerHTML = `<span class="muted">يُستخدم ملف الدرس: «${esc(stem(S.files.lesson.name))}»</span>`;
    });
  }
  async function uploadSlot(slot, file, drop) {
    drop.classList.add('busy');
    try {
      const old = S.files[slot];
      S.files[slot] = await upload(file, 'source');
      if (old) forget(old);
      touch(); renderFiles();
      msg(`تم رفع «${file.name}». اضغط زر الخطوة لتشغيلها.`, 'ok');
    } catch (err) { msg(err.message, 'error'); }
    finally { drop.classList.remove('busy'); }
  }
  document.querySelectorAll('[data-upload]').forEach(input => {
    const slot = input.dataset.upload, drop = input.closest('.pf-drop');
    input.addEventListener('change', () => {
      const file = input.files[0];
      input.value = '';
      if (file) uploadSlot(slot, file, drop);
    });
    dropHandlers.set(drop, files => {
      if (files.length > 1) msg('هذه الخطوة تأخذ ملفًا واحدًا؛ رُفع أولها.', 'error');
      uploadSlot(slot, files[0], drop);
    });
  });
  const fileFor = step => (S.files[step] || (step === 'activities' ? S.files.lesson : null) || {}).id || '';

  // ---------------------------------------------------------------- steps 2-5: the platform's tools
  async function run(step, btn) {
    const st = S[step] = S[step] || {};
    st.file = fileFor(step);
    if (!st.file) { msg(step === 'activities' ? 'ارفع ملف الدرس في الخطوة 4، أو ارفع ملفًا هنا.' : 'ارفع الملف أولًا في هذه الخطوة.', 'error'); return; }
    const body = {file: st.file, start_page: st.start_page || null, end_page: st.end_page || null};
    if (step === 'curriculum') {
      body.weeks = st.weeks || 10;
      if (st.linked && S.schedule && S.schedule.result) body.days = teachingDays();
    }
    if (step === 'lesson') Object.assign(body, {questions: st.questions || 12, slides: st.slides || 8});
    if (step === 'activities') body.mode = st.mode || 'groups';
    busy(btn, true);
    msg('');
    try {
      const out = await api('/portfolio/api/run/' + step, {method: 'POST', json: body});
      if (out.result) st.result = out.result;
      if (out.pack) st.pack = out.pack;
      if (step === 'curriculum') st.days = out.result.days || [];
      touch();
      renderStep(S.step);
      msg('تمت الخطوة بنجاح. يمكنك مراجعة النتيجة ثم الانتقال إلى الخطوة التالية.', 'ok');
    } catch (err) { msg(err.message, 'error'); }
    finally { busy(btn, false); }
  }
  document.querySelectorAll('[data-run]').forEach(b => b.addEventListener('click', () => run(b.dataset.run, b)));

  function teachingDays() {
    const r = S.schedule && S.schedule.result;
    if (!r) return [];
    const days = new Set();
    (r.entries || []).forEach(e => {
      if (S.schedule.trainer && e.trainer !== S.schedule.trainer) return;
      if (S.schedule.subject && e.subject !== S.schedule.subject) return;
      const d = DAYS.indexOf(String(e.day || '').trim());
      if (d >= 0) days.add(d);
    });
    return [...days].sort();
  }

  function table(head, rows) {
    return `<div class="pf-table-wrap"><table class="pf-table"><thead><tr>${head.map(h => `<th scope="col">${esc(h)}</th>`).join('')}</tr></thead>
      <tbody>${rows.map(r => `<tr>${r.map(c => `<td>${esc(c).replace(/\n/g, '<br>')}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
  }
  const chips = list => `<div class="chips">${list.map(([l, v]) => `<span class="chip">${esc(l)}<b>${esc(v)}</b></span>`).join('')}</div>`;

  function renderSchedule() {
    const box = $('pf-r-schedule'), r = S.schedule && S.schedule.result;
    if (!r) { box.innerHTML = ''; return; }
    const trainers = r.trainers || [...new Set((r.entries || []).map(e => e.trainer))];
    if (!S.schedule.trainer || !trainers.includes(S.schedule.trainer)) S.schedule.trainer = trainers[0] || '';
    const mine = (r.entries || []).filter(e => e.trainer === S.schedule.trainer);
    const subjects = [...new Set(mine.map(e => e.subject).filter(Boolean))];
    if (!subjects.includes(S.schedule.subject)) S.schedule.subject = subjects[0] || '';
    const slots = r.slots && r.slots.length ? r.slots : [...new Set(mine.map(e => e.time_slot))];
    const rows = DAYS.map(d => [d, ...slots.map(s => mine.filter(e => e.day === d && e.time_slot === s).map(e => [e.subject, e.level, e.room].filter(Boolean).join(' - ')).join('\n'))]);
    box.innerHTML = chips([['الحصص', (r.entries || []).length], ['المعلمون', trainers.length]]) +  // no conflicts note in the portfolio
      `<div class="pf-grid"><label class="field">أنا<select id="pf-trainer">${trainers.map(t => `<option>${esc(t)}</option>`).join('')}</select></label>
       <label class="field">المادة المرتبطة بالخطة<select id="pf-subject">${subjects.map(t => `<option>${esc(t)}</option>`).join('')}</select></label></div>` +
      table(['اليوم', ...slots], rows);
    $('pf-trainer').value = S.schedule.trainer;
    $('pf-subject').value = S.schedule.subject;
    $('pf-trainer').onchange = e => { S.schedule.trainer = e.target.value; S.schedule.subject = ''; touch(); renderSchedule(); };
    $('pf-subject').onchange = e => { S.schedule.subject = e.target.value; touch(); };
  }

  function renderCurriculum() {
    const c = S.curriculum = S.curriculum || {};
    c.header = c.header || {};
    if (S.schedule && S.schedule.trainer && !c.header.teacher) c.header.teacher = S.schedule.trainer;
    if (S.schedule && S.schedule.subject && !c.header.subject) c.header.subject = S.schedule.subject;
    fillBound(document.querySelector('.pf-panel[data-step="3"]'));
    const days = teachingDays();
    $('pf-days-note').textContent = days.length ? days.map(d => DAYS[d]).join('، ') : 'نفّذ الخطوة 2 واختر المادة أولًا';
    const box = $('pf-r-curriculum'), r = c.result;
    if (!r) { box.innerHTML = ''; return; }
    const rows = (r.grid || []).map((w, i) => [`الأسبوع ${i + 1}`, ...w]);
    box.innerHTML = chips([['الدروس', (r.lessons || []).length], ['الوحدات', (r.units || []).length], ['الأسابيع', (r.grid || []).length]]) +
      ((r.warnings || []).map(w => `<div class="alert">${esc(w)}</div>`).join('')) + table(['الأسبوع', ...DAYS], rows);
  }

  function renderLesson() {
    fillBound(document.querySelector('.pf-panel[data-step="4"]'));
    const box = $('pf-r-lesson'), p = S.lesson && S.lesson.pack;
    if (!p) { box.innerHTML = ''; return; }
    box.innerHTML = chips([['اختيار من متعدد', (p.mcq || []).length], ['صواب وخطأ', (p.true_false || []).length],
      ['إجابة قصيرة', (p.short_answer || []).length], ['الشرائح', (p.slides || []).length]]) +
      `<ol class="pf-preview-list">${(p.mcq || []).slice(0, 5).map(q => `<li>${esc(q.question)}</li>`).join('')}</ol>`;
  }

  function renderActivities() {
    fillBound(document.querySelector('.pf-panel[data-step="5"]'));
    const box = $('pf-r-activities'), p = S.activities && S.activities.pack;
    if (!p) { box.innerHTML = ''; return; }
    box.innerHTML = chips([['الأنشطة', (p.activities || []).length], ['البطاقات', (p.cards || []).length], ['الجولات', (p.rounds || []).length],
      ['صواب وخطأ', (p.true_false || []).length], ['التوصيل', (p.matching || []).length]]) +
      `<ul class="pf-preview-list">${(p.activities || []).map(a => `<li><strong>${esc(a.name)}</strong> — ${esc(a.objective || '')}</li>`).join('')}</ul>`;
  }

  // ---------------------------------------------------------------- steps 6 and 7: uploaded lists (decks, evidence)
  // A list of uploaded files the teacher can title, reorder and remove; `opts`: {list, empty, label}
  function renderFileList(arr, opts) {
    const list = $(opts.list);
    if (opts.empty) $(opts.empty).hidden = arr.length > 0;
    list.innerHTML = '';
    arr.forEach((d, i) => {
      const li = document.createElement('li');
      li.className = 'pf-doc pf-doc3' + (d.missing ? ' missing' : '');
      const view = d.missing ? '' : ` <a class="btn ghost sm" href="/portfolio/api/files/${encodeURIComponent(d.id)}" target="_blank" rel="noopener">فتح</a>`;
      li.innerHTML = `<span class="pf-doc-file"><span class="pf-num-sm">${i + 1}</span> <span class="pf-chip-name">«${esc(stem(d.name))}»</span> <span class="badge">${esc((d.ext || '').toUpperCase())}</span>${view}${d.missing ? '<span class="pf-doc-gone" role="alert">لم يعد هذا الملف على الخادم؛ احذفه وارفعه مرة أخرى.</span>' : ''}</span>
        <span class="pf-doc-meta">${opts.kinds ? (d.kind && d.kind !== 'deck'
          ? `<label class="field">النوع<select data-k="kind">${Object.entries(CFG.exam_kinds).map(([k, l]) => `<option value="${k}"${d.kind === k ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select></label>`
          : '<span class="badge">عرض درس · الصفحة الأولى</span>') : ''}
        <label class="field pf-doc-title">${opts.label}<input type="text" maxlength="160" data-k="title" value="${esc(d.title || '')}"></label></span>
        <span class="row pf-doc-tools"><button type="button" class="btn ghost sm" data-up aria-label="نقل «${esc(d.title || d.name)}» للأعلى"${i ? '' : ' disabled'}>▲</button><button type="button" class="btn ghost sm" data-down aria-label="نقل «${esc(d.title || d.name)}» للأسفل"${i < arr.length - 1 ? '' : ' disabled'}>▼</button><button type="button" class="btn ghost sm" data-del aria-label="حذف «${esc(d.title || d.name)}»">حذف</button></span>`;
      li.querySelectorAll('[data-k]').forEach(el => el.addEventListener(el.tagName === 'SELECT' ? 'change' : 'input', () => { d[el.dataset.k] = el.value; touch(); }));
      const move = to => { arr.splice(to, 0, arr.splice(i, 1)[0]); touch(); renderFileList(arr, opts); list.children[to].querySelector(to < i ? '[data-up]' : '[data-down]').focus(); };
      li.querySelector('[data-up]').onclick = () => move(i - 1);
      li.querySelector('[data-down]').onclick = () => move(i + 1);
      li.querySelector('[data-del]').onclick = async () => {
        if (!await confirmBox(`حذف «${d.title || d.name}» من ملف الإنجاز؟`, {ok: 'حذف', danger: true})) return;
        forget(d); arr.splice(i, 1); touch(); renderFileList(arr, opts); if (opts.after) opts.after();
      };
      list.appendChild(li);
    });
    if (opts.after) opts.after();
  }
  async function addFiles(files, arr, role, max, drop, render, noun, skipped, extra) {
    const room = max - arr.length;
    if (room <= 0) { msg(`وصلت إلى الحد الأقصى (${max} ${noun}).`, 'error'); return; }
    const errors = [...(skipped || [])];
    let added = 0;
    drop.classList.add('busy');
    for (const file of files.slice(0, room)) {  // one by one: each file is checked on its own
      try {
        const f = await upload(file, role);
        arr.push({...f, title: stem(f.name), ...(extra ? extra(f) : {})});
        added++; touch(); render();
      } catch (err) { errors.push(`«${file.name}»: ${err.message}`); }
    }
    drop.classList.remove('busy');
    if (files.length > room) errors.push(`أُضيف ${room} فقط؛ الحد الأقصى ${max} ${noun}.`);
    if (errors.length) msg((added ? `أُضيف ${added} من ${files.length}. ` : '') + errors.join(' · '), 'error');
    else msg(added === 1 ? 'تمت إضافة الملف. راجع عنوانه.' : `تمت إضافة ${added} ملفات. راجع عناوينها وترتيبها.`, 'ok');
  }
  function wireDrop(inputId, dropId, handler) {
    $(inputId).addEventListener('change', e => {
      const files = [...e.target.files];
      e.target.value = '';
      if (files.length) handler(files);
    });
    dropHandlers.set($(dropId), handler);
  }

  // step 6: the lessons' presentations (the server keeps the first page of each)
  function renderDecks() {
    renderFileList(S.decks, {list: 'pf-decks', empty: 'pf-decks-empty', label: 'العنوان في ملف الإنجاز', kinds: true,
      after: () => {
        const n = S.decks.filter(d => d.kind === 'deck' || !d.kind).length, x = S.decks.length - n;
        $('pf-decks-count').textContent = S.decks.length ? `${n} عرضًا و${x} اختبارًا (${S.decks.length} من ${CFG.limits.decks} ملفًا)` : '';
      }});
  }
  const examKind = f => ({kind: /نهائي|نهائى|final/i.test(f.name) ? 'final' : 'midterm'});
  wireDrop('pf-exams-file', 'pf-exams-drop', files => {
    const pdfs = files.filter(f => /\.pdf$/i.test(f.name));
    const skipped = files.filter(f => !/\.pdf$/i.test(f.name)).map(f => `«${f.name}»: ارفع الاختبار بصيغة PDF.`);
    if (!pdfs.length) { msg(skipped.join(' · '), 'error'); return; }
    addFiles(pdfs, S.decks, 'exam', CFG.limits.decks, $('pf-exams-drop'), renderDecks, 'ملفًا', skipped, examKind);
  });
  wireDrop('pf-decks-file', 'pf-decks-drop', files => {
    const pdfs = files.filter(f => /\.pdf$/i.test(f.name));
    const skipped = files.filter(f => !/\.pdf$/i.test(f.name)).map(f => `«${f.name}»: احفظ العرض PDF من PowerPoint («ملف ← حفظ باسم ← PDF») ثم ارفعه.`);
    if (!pdfs.length) { msg(skipped.join(' · '), 'error'); return; }
    addFiles(pdfs, S.decks, 'deck', CFG.limits.decks, $('pf-decks-drop'), renderDecks, 'ملفًا', skipped, () => ({kind: 'deck'}));
  });

  // step 7: the students followed up for a weakness, and the evidence of the remedies
  const CASE_FIELDS = [['student', 'اسم الطالب', 120], ['grade', 'الصف / الفصل', 60], ['subject', 'المادة', 80],
    ['weakness', 'موطن الضعف (المهارة)', 300], ['cause', 'سبب الضعف', 300], ['period', 'مدة العلاج', 80]];
  function renderRemedial() { renderCases(); renderEvidence(); }
  function renderCases() {
    const box = $('pf-cases'), cases = S.remedial.cases;
    $('pf-cases-empty').hidden = cases.length > 0;
    $('pf-cases-count').textContent = cases.length ? `${cases.length} من ${CFG.limits.cases} حالة` : '';
    $('pf-case-add').disabled = cases.length >= CFG.limits.cases;
    box.innerHTML = '';
    cases.forEach((c, i) => {
      c.remedies = Array.isArray(c.remedies) ? c.remedies : [];
      const fs = document.createElement('fieldset');
      fs.className = 'pf-case';
      const id = `pf-case-${i}`;
      fs.innerHTML = `<legend>الحالة ${i + 1}${c.student ? ` — ${esc(c.student)}` : ''}</legend>
        <div class="pf-case-grid">${CASE_FIELDS.map(([k, l, max]) => `<label class="field pf-cf-${k}">${l}<input type="text" maxlength="${max}" data-k="${k}" value="${esc(c[k] || '')}"></label>`).join('')}
          <label class="field pf-cf-result">النتيجة<select data-k="result"><option value="">—</option>${CFG.results.map(r => `<option${c.result === r ? ' selected' : ''}>${esc(r)}</option>`).join('')}</select></label></div>
        <fieldset class="pf-remedies"><legend>الإجراءات العلاجية <small class="muted">(اختر ما ينطبق)</small></legend>
          <div class="pf-remedy-list">${CFG.remedies.map((r, k) => `<label class="pf-check"><input type="checkbox" value="${esc(r)}" id="${id}-r${k}"${c.remedies.includes(r) ? ' checked' : ''}> ${esc(r)}</label>`).join('')}</div>
          <label class="field">إجراء آخر (اختياري)<input type="text" maxlength="200" data-k="other" value="${esc(c.other || '')}"></label></fieldset>
        <div class="row pf-case-tools"><button type="button" class="btn ghost sm" data-del>حذف الحالة</button></div>`;
      fs.querySelectorAll('[data-k]').forEach(el => el.addEventListener(el.tagName === 'SELECT' ? 'change' : 'input', () => {
        c[el.dataset.k] = el.value; touch();
        if (el.dataset.k === 'student') fs.querySelector('legend').textContent = `الحالة ${i + 1}${c.student ? ` — ${c.student}` : ''}`;
      }));
      fs.querySelectorAll('.pf-remedy-list input').forEach(cb => cb.addEventListener('change', () => {
        c.remedies = CFG.remedies.filter(r => fs.querySelector(`.pf-remedy-list input[value="${CSS.escape(r)}"]`).checked);
        touch();
      }));
      fs.querySelector('[data-del]').onclick = async () => {
        if ((c.student || c.weakness) && !await confirmBox(`حذف الحالة ${i + 1}${c.student ? ` (${c.student})` : ''}؟`, {ok: 'حذف', danger: true})) return;
        cases.splice(i, 1); touch(); renderCases();
      };
      box.appendChild(fs);
    });
  }
  $('pf-case-add').onclick = () => {
    const cases = S.remedial.cases;
    if (cases.length >= CFG.limits.cases) return;
    const prev = cases[cases.length - 1] || {};
    cases.push({student: '', grade: prev.grade || '', subject: prev.subject || '', weakness: '', cause: '', remedies: [], other: '', period: '', result: ''});
    touch(); renderCases();
    const inputs = $('pf-cases').querySelectorAll('.pf-case:last-child [data-k="student"]');
    if (inputs.length) inputs[0].focus();
  };
  function renderEvidence() {
    renderFileList(S.remedial.evidence, {list: 'pf-evidence', label: 'عنوان الشاهد في ملف الإنجاز'});
  }
  wireDrop('pf-evidence-file', 'pf-evidence-drop', files => addFiles(files, S.remedial.evidence, 'evidence', CFG.limits.evidence,
    $('pf-evidence-drop'), renderEvidence, 'ملفًا'));

  // ---------------------------------------------------------------- step 8: export
  const hasContent = {
    personal: () => !!(S.personal && S.personal.length),
    schedule: () => !!(S.schedule && S.schedule.result), curriculum: () => !!(S.curriculum && S.curriculum.result),
    lesson: () => !!(S.lesson && S.lesson.pack), activities: () => !!(S.activities && S.activities.pack),
    decks: () => !!(S.decks && S.decks.length),
    remedial: () => !!(S.remedial && (S.remedial.cases.some(c => c.student || c.weakness) || S.remedial.evidence.length)),
  };
  function renderExport() {
    const ex = S.export = S.export || {outputs: OUTPUTS.map(o => o[0]), bundles: ['pdf']};
    $('pf-outputs').innerHTML = OUTPUTS.map(([k, l]) => {
      const ok = hasContent[k]();
      return `<label class="pf-check${ok ? '' : ' off'}"><input type="checkbox" name="pf-out" value="${k}"${ok && ex.outputs.includes(k) ? ' checked' : ''}${ok ? '' : ' disabled'}> ${esc(l)}${ok ? '' : ' <span class="muted">(لا محتوى بعد)</span>'}</label>`;
    }).join('');
    document.querySelectorAll('input[name=pf-bundle]').forEach(c => { c.checked = ex.bundles.includes(c.value); });
    document.querySelectorAll('input[name=pf-design]').forEach(c => { c.checked = c.value === (S.design || 'waves'); });
    renderLogo();
    renderSummary();
  }

  // ---------------------------------------------------------------- step 8: the logo and its colours
  const SOURCE_NOTE = {
    logo: 'تأخذ الملفات ألوان هذا الشعار.',
    custom: 'ألوان اخترتها بنفسك.',
    profile: 'ألوان اخترتها في ملفك الشخصي.',
    neutral: 'ألوان الشعار أسود ورمادي، فتُستخدم درجات رمادية تناسبه.',
    none: 'تعذّر استخراج ألوان من الشعار؛ تُستخدم ألوان التصميم (كحلي وفيروزي).',
  };
  function swatches(c) {
    if (!c) return '';
    return [[c.primary, 'اللون الأساسي'], [c.secondary, 'لون التمييز'], [c.soft, 'لون الخلفيات']]
      .map(([hex, label]) => `<span class="pf-swatch"><i style="background:#${/^[0-9A-Fa-f]{6}$/.test(hex) ? hex : 'ccc'}"></i>${label}</span>`).join('');
  }
  function renderLogo() {
    const own = S.logo, prof = CFG.profile_logo && CFG.profile_colors;
    const src = own ? '/portfolio/api/files/' + encodeURIComponent(own.id) : prof ? CFG.profile_logo : '';
    $('pf-logo-preview').innerHTML = src ? `<img src="${esc(src)}" alt="">` : '<span class="muted">بلا شعار</span>';
    const colors = S.colors && S.colors.palette ? S.colors.palette : own ? own.colors : prof ? CFG.profile_colors : null;
    $('pf-logo-note').innerHTML = own ? `شعار هذا الملف: «${esc(own.name)}». ${SOURCE_NOTE[(own.colors || {}).source] || ''}`
      : prof ? `يُستخدم شعار <a href="/profile#identity">ملفك الشخصي</a>. ${SOURCE_NOTE[CFG.profile_colors.source] || ''}`
      : 'لا يوجد شعار بعد، فتُستخدم ألوان التصميم (كحلي وفيروزي). ارفع شعار جهتك لتظهر هويتها في الملف.';
    if (S.colors) $('pf-logo-note').innerHTML += ' ' + SOURCE_NOTE.custom;
    $('pf-logo-colors').innerHTML = swatches(colors);
    renderPicker(src, colors);
    const rm = $('pf-logo-remove');
    rm.hidden = !own;
    rm.textContent = prof ? 'العودة إلى شعار ملفي الشخصي' : 'إزالة الشعار';
  }
  async function setLogo(file) {
    file = await MJLogo.choose(file);
    if (!file) return;
    const drop = $('pf-logo-drop');
    drop.classList.add('busy');
    try {
      const f = await upload(file, 'logo');
      if (S.logo) forget(S.logo);
      S.logo = {id: f.id, name: f.name, colors: f.colors};
      lastBuild = null;
      touch(); renderLogo();
      msg(`تم رفع الشعار «${file.name}». ولّد الملفات لتظهر هويته فيها.`, 'ok');
    } catch (err) { msg(err.message, 'error'); }
    finally { drop.classList.remove('busy'); }
  }
  $('pf-logo-file').addEventListener('change', () => {
    const file = $('pf-logo-file').files[0];
    $('pf-logo-file').value = '';
    if (file) setLogo(file);
  });
  dropHandlers.set($('pf-logo-drop'), files => { if (files[0]) setLogo(files[0]); });
  // picking the colours by hand: the eyedropper on the logo (a click on the drawn logo; the browser's own
  // eyedropper too where it has one) or the colour box. The server answers with the colours really used.
  let dropperFor = null, pickedSrc = '';
  const hex6 = c => '#' + c.map(v => v.toString(16).padStart(2, '0')).join('');
  function renderPicker(src, colors) {
    const cv = $('pf-pick-canvas'), empty = $('pf-pick-empty');
    cv.hidden = !src; empty.hidden = !!src;
    if (src && src !== pickedSrc) {
      pickedSrc = src;
      const img = new Image();
      img.onload = () => {
        const ctx = cv.getContext('2d', {willReadFrequently: true});
        const sc = Math.min(cv.width / img.width, cv.height / img.height, 4);
        ctx.clearRect(0, 0, cv.width, cv.height);
        ctx.drawImage(img, (cv.width - img.width * sc) / 2, (cv.height - img.height * sc) / 2, img.width * sc, img.height * sc);
      };
      img.src = src;
    }
    const c = S.colors || {};
    $('pf-c-primary').value = c.primary || '#' + ((colors && colors.primary) || '164E3B').toLowerCase();
    $('pf-c-secondary').value = c.secondary || '#' + ((colors && colors.secondary) || 'A8721F').toLowerCase();
    $('pf-colors-auto').hidden = !S.colors;
    if (S.colors) $('pf-pick').open = true;
  }
  async function pickColor(slot, value) {
    const prev = S.colors || {primary: $('pf-c-primary').value, secondary: $('pf-c-secondary').value};
    const next = {primary: prev.primary, secondary: prev.secondary, [slot]: value.toLowerCase()};
    try {
      const pal = await api('/portfolio/api/colors', {method: 'POST', json: {primary: next.primary, secondary: next.secondary}});
      S.colors = {...next, palette: pal};
      lastBuild = null;
      touch(); renderLogo();
      const changed = pal.primary.toLowerCase() !== next.primary.slice(1) ? ' اللون الأساسي فاتح جدًا، فغُمِّق قليلًا ليبقى النص الأبيض عليه مقروءًا.' : '';
      $('pf-pick-state').textContent = 'اختير اللون.' + changed;
    } catch (err) { msg(err.message, 'error'); }
  }
  function armDropper(slot) {
    dropperFor = slot;
    document.querySelectorAll('[data-dropper]').forEach(b => b.classList.toggle('active', b.dataset.dropper === slot));
    $('pf-pick-stage').classList.add('picking');
    $('pf-pick-state').textContent = 'اضغط الآن على اللون الذي تريده في الشعار.';
  }
  function disarm() {
    dropperFor = null;
    document.querySelectorAll('[data-dropper]').forEach(b => b.classList.remove('active'));
    $('pf-pick-stage').classList.remove('picking');
  }
  document.querySelectorAll('[data-dropper]').forEach(btn => btn.onclick = async () => {
    const slot = btn.dataset.dropper;
    if (!pickedSrc && 'EyeDropper' in window) {  // no logo drawn: the browser's eyedropper picks from the screen
      try { const r = await new window.EyeDropper().open(); return pickColor(slot, r.sRGBHex); } catch (_) { return; }
    }
    if (!pickedSrc) { $('pf-pick-state').textContent = 'ارفع شعارًا أولًا، أو اختر اللون من المربع الملوّن.'; return; }
    armDropper(slot);
  });
  $('pf-pick-canvas').addEventListener('click', e => {
    if (!dropperFor) { armDropper('primary'); }
    const cv = e.currentTarget, r = cv.getBoundingClientRect();
    const x = Math.floor((e.clientX - r.left) * cv.width / r.width), y = Math.floor((e.clientY - r.top) * cv.height / r.height);
    const [R, G, B, A] = cv.getContext('2d', {willReadFrequently: true}).getImageData(x, y, 1, 1).data;
    if (A < 128) { $('pf-pick-state').textContent = 'هذا المكان شفاف؛ اضغط على جزء ملوّن من الشعار.'; return; }
    const slot = dropperFor;
    disarm();
    pickColor(slot, hex6([R, G, B]));
  });
  document.querySelectorAll('[data-color]').forEach(inp => inp.addEventListener('change', () => pickColor(inp.dataset.color, inp.value)));
  $('pf-colors-auto').onclick = () => {
    S.colors = null; lastBuild = null; disarm();
    $('pf-pick-state').textContent = 'عادت الألوان كما قُرئت من الشعار.';
    touch(); renderLogo();
  };

  $('pf-logo-remove').onclick = () => {
    if (S.logo) forget(S.logo);
    S.logo = null;
    touch(); renderLogo();
  };
  document.addEventListener('change', e => {
    const n = e.target.name;
    if (n === 'pf-design') { S.design = e.target.value; lastBuild = null; touch(); return; }
    if (!['pf-out', 'pf-bundle'].includes(n)) return;
    const pick = name => [...document.querySelectorAll(`input[name=${name}]:checked`)].map(c => c.value);
    S.export = {outputs: pick('pf-out'), bundles: pick('pf-bundle')};
    touch();
  });
  function renderSummary() {
    const box = $('pf-summary');
    if (!lastBuild) { box.innerHTML = ''; return; }
    const rows = lastBuild.outputs.map(o => `<li class="pf-out">
        <span class="pf-out-name"><strong>${esc(o.title)}</strong><span class="muted">«${esc(stem(o.name))}»</span></span>
        <span class="badge">${FMT[o.fmt] || esc(o.fmt)}</span>
        <span class="muted">${o.pages ? `${o.pages} ${o.pages === 1 ? 'صفحة' : o.pages === 2 ? 'صفحتان' : 'صفحات'}` : '—'}</span>
        <span class="muted">${esc(o.size_text)}</span>
        ${o.saved ? '<span class="badge ok">محفوظ في «ملفاتي»</span>' : ''}
        <span class="row pf-out-actions">${o.fmt === 'pdf' ? `<button type="button" class="btn secondary sm" data-preview="${esc(o.key)}">معاينة</button>` : ''}
        <a class="btn sm" href="/portfolio/api/build/${esc(lastBuild.token)}/${esc(o.key)}" download="${esc(o.name)}" data-dl="${esc(o.key)}">تنزيل</a></span></li>`).join('');
    box.innerHTML = `<h3>الملفات الجاهزة</h3>${(lastBuild.warnings || []).map(w => `<div class="alert">${esc(w)}</div>`).join('')}
      ${lastBuild.guest ? '<p class="muted">تُحذف نسخة كل ملف من الخادم بعد تنزيله، وتنتهي صلاحية الملفات بعد ساعتين.</p>' : ''}<ul class="pf-out-list">${rows}</ul>`;
    box.querySelectorAll('[data-preview]').forEach(b => b.onclick = () => preview(b.dataset.preview));
    if (lastBuild.guest) box.querySelectorAll('[data-dl]').forEach(a => a.addEventListener('click', () => setTimeout(() => {
      a.replaceWith(Object.assign(document.createElement('span'), {className: 'badge ok', textContent: 'تم التنزيل'}));
    }, 400)));
  }
  $('pf-build').onclick = async () => {
    const btn = $('pf-build'), ex = S.export;
    if (!ex.outputs.length && !ex.bundles.length) { msg('اختر مخرجًا واحدًا على الأقل.', 'error'); return; }
    busy(btn, true, 'جارٍ توليد الملفات…');
    msg('');
    try {
      lastBuild = await api('/portfolio/api/build', {method: 'POST', json: {state: S, outputs: ex.outputs, bundles: ex.bundles}});
      renderSummary(); renderProgress();
      $('pf-summary').scrollIntoView({block: 'nearest', behavior: 'smooth'});
    } catch (err) { msg(err.message, 'error'); }
    finally { busy(btn, false); }
  };

  let pv = null;
  async function preview(key, start) {
    const d = $('pf-preview'), pages = $('pf-preview-pages');
    if (!start) { pages.innerHTML = '<p class="muted">جارٍ تجهيز المعاينة…</p>'; if (!d.open) d.showModal(); }
    try {
      const out = await api(`/portfolio/api/build/${encodeURIComponent(lastBuild.token)}/${encodeURIComponent(key)}/preview` + (start ? `?start=${start}&count=6` : ''));
      if (!start) { pages.innerHTML = ''; $('pf-preview-title').textContent = `معاينة: «${stem(out.filename)}»`; }
      if (out.kind !== 'pages') { pages.innerHTML = `<p class="muted">${esc(out.message || 'لا تتوفر معاينة.')}</p>`; return; }
      out.pages.forEach(p => {
        const img = document.createElement('img');
        img.src = p.src; img.alt = `الصفحة ${p.n}`; img.width = p.width; img.height = p.height;
        pages.appendChild(img);
      });
      pv = {key, next: out.next};
      $('pf-preview-more').hidden = !out.next;
    } catch (err) { pages.innerHTML = `<div class="alert error">${esc(err.message)}</div>`; }
  }
  $('pf-preview-more').onclick = () => pv && pv.next && preview(pv.key, pv.next);

  // ---------------------------------------------------------------- render a step
  function renderStep(n) {
    if (n === 1) renderDocs();
    renderFiles();
    if (n === 2) renderSchedule();
    if (n === 3) renderCurriculum();
    if (n === 4) renderLesson();
    if (n === 5) renderActivities();
    if (n === 6) renderDecks();
    if (n === 7) renderRemedial();
    if (n === 8) renderExport();
  }

  // files the page remembers but the server no longer has (expired, or the site was restarted): marked, never
  // silently left out of the portfolio
  async function checkFiles() {
    const ids = [...S.personal.map(d => d.id), ...Object.values(S.files).map(f => f.id), ...(S.logo ? [S.logo.id] : []),
      ...S.decks.map(d => d.id), ...S.remedial.evidence.map(d => d.id)].filter(Boolean);
    if (!ids.length) return;
    let missing;
    try { missing = new Set((await api('/portfolio/api/files/check', {method: 'POST', json: {ids}})).missing); } catch (_) { return; }
    S.personal.forEach(d => { d.missing = missing.has(d.id) || undefined; });
    [...S.decks, ...S.remedial.evidence].forEach(d => { d.missing = missing.has(d.id) || undefined; });
    const lost = [...S.decks, ...S.remedial.evidence].filter(d => d.missing).length;
    if (lost) { renderDecks(); renderEvidence(); }
    if (lost && !S.personal.some(d => d.missing)) {
      msg('بعض عروض الدروس أو شواهد العلاج لم تعد موجودة على الخادم (انتهت مدة حفظها أو أُعيد تشغيل الموقع). احذفها من خطوتها وارفعها مرة أخرى لتظهر في ملف الإنجاز.', 'error');
      touch();
    }
    for (const [slot, f] of Object.entries(S.files)) if (missing.has(f.id)) delete S.files[slot];
    if (S.logo && missing.has(S.logo.id)) S.logo = null;
    const gone = S.personal.filter(d => d.missing).length;
    renderDocs(); renderFiles();
    if (gone) msg(gone === 1 ? 'ملف من ملفاتك الشخصية لم يعد موجودًا على الخادم (انتهت مدة حفظه أو أُعيد تشغيل الموقع). احذفه من الخطوة 1 وارفعه مرة أخرى ليظهر في ملف الإنجاز.'
      : 'بعض ملفاتك الشخصية لم تعد موجودة على الخادم (انتهت مدة حفظها أو أُعيد تشغيل الموقع). احذفها من الخطوة 1 وارفعها مرة أخرى لتظهر في ملف الإنجاز.', 'error');
    touch();
  }

  // ---------------------------------------------------------------- the session state
  function load(state) {
    S = Object.assign(blank(), state || {});
    S.step = Math.max(1, Math.min(STEPS, +S.step || 1));
    for (const k of ['schedule', 'curriculum', 'lesson', 'activities', 'export']) S[k] = Object.assign(blank()[k], S[k] || {});
    if (!Array.isArray(S.personal)) S.personal = [];
    if (!Array.isArray(S.decks)) S.decks = [];
    if (!S.remedial || typeof S.remedial !== 'object') S.remedial = {};
    if (!Array.isArray(S.remedial.cases)) S.remedial.cases = [];
    if (!Array.isArray(S.remedial.evidence)) S.remedial.evidence = [];
    S.remedial.cases = S.remedial.cases.filter(c => c && typeof c === 'object');
    if (!S.files || typeof S.files !== 'object') S.files = {};
    if (!S.logo || typeof S.logo !== 'object' || !S.logo.id) S.logo = null;
    checkFiles();
    if (!S.cover || typeof S.cover !== 'object') S.cover = {};
    if (!S.colors || typeof S.colors !== 'object' || !/^#[0-9a-f]{6}$/i.test(S.colors.primary || '')) S.colors = null;
    S.curriculum.header = Object.assign({calendar: 'gregorian'}, S.curriculum.header || {});
    lastBuild = null;
    fillBound();
    go(S.step || 1);
  }
  document.querySelectorAll('dialog [data-close]').forEach(b => b.onclick = () => b.closest('dialog').close());

  $('pf-reset').onclick = async () => {
    if (!await confirmBox('البدء من جديد؟ ستُمسح خطوات هذه الجلسة' + (CFG.signed_in ? '، وتبقى الملفات التي صدّرتها في «ملفاتي».' : '.'), {ok: 'البدء من جديد', danger: true})) return;
    sessionStorage.removeItem(SS_STATE);
    load(blank());
  };

  $('pf-demo').onclick = async () => {
    if ((Object.keys(S.files).length || S.personal.length || S.decks.length || S.remedial.cases.length) &&
        !await confirmBox('تعبئة المسار ببيانات تجريبية تستبدل ما في الصفحة الآن. متابعة؟', {ok: 'تعبئة'})) return;
    const btn = $('pf-demo');
    busy(btn, true, 'جارٍ تجهيز البيانات…');
    try {
      const out = await api('/portfolio/api/demo', {method: 'POST'});
      load(out.state); touch();
      msg('عُبّئ المسار كاملًا بملفات تجريبية وأسماء وهمية. تنقّل بين الخطوات لمراجعتها، ثم ولّد الملفات من هذه الخطوة.', 'ok');
    } catch (err) { msg(err.message, 'error'); }
    finally { busy(btn, false); }
  };

  // navigation
  $('pf-prev').onclick = () => go(S.step - 1, true);
  $('pf-next').onclick = () => go(S.step + 1, true);
  $('pf-resume').onclick = e => go(+e.currentTarget.dataset.resume || 1, true);
  document.querySelectorAll('[data-go]').forEach(b => b.onclick = () => go(+b.dataset.go, true));

  // start: this session's state (a reload keeps every step)
  let saved = null;
  try { saved = JSON.parse(sessionStorage.getItem(SS_STATE) || 'null'); } catch (e) { saved = null; }
  load(saved);
})();
