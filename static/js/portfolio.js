/* «مسار ملف الإنجاز»: the step-by-step wizard. The whole state is one object (S), kept in sessionStorage so every
   step survives a reload and going back and forth. */
(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const CFG = JSON.parse($('pf-data').textContent);
  const STEPS = 6;
  const SS_STATE = 'pf-state';
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const toast = (html, kind) => (window.platformToast ? window.platformToast(html, kind) : null);
  const confirmBox = (msg, opts) => (window.platformConfirm ? window.platformConfirm(msg, opts) : Promise.resolve(window.confirm(msg)));
  // «name» (PDF): an extension after Arabic text would be shown on the wrong side, so it goes in its own badge
  const stem = n => String(n || '').replace(/\.[A-Za-z0-9]{2,5}$/, '');
  const kb = n => (n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB');
  const DAYS = ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس'];
  const OUTPUTS = [['schedule', 'الجدول الدراسي'], ['curriculum', 'خطة توزيع المنهج'], ['lesson', 'إعداد الدرس'],
    ['activities', 'أنشطة الصف']];
  const FMT = {pdf: 'PDF', zip: 'ZIP'};

  const blank = () => ({version: 1, step: 1, files: {}, schedule: {}, curriculum: {weeks: 10, linked: true, header: {calendar: 'gregorian'}},
    lesson: {questions: 12, slides: 8}, activities: {mode: 'groups'},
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
    1: () => Object.keys(S.files || {}).length >= 2,
    2: () => !!(S.schedule && S.schedule.result),
    3: () => !!(S.curriculum && S.curriculum.result),
    4: () => !!(S.lesson && S.lesson.pack),
    5: () => !!(S.activities && S.activities.pack),
    6: () => !!lastBuild,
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
  }
  function go(step, focus) {
    S.step = Math.max(1, Math.min(STEPS, step));
    document.querySelectorAll('.pf-panel').forEach(p => { p.hidden = +p.dataset.step !== S.step; });
    $('pf-prev').disabled = S.step === 1;
    $('pf-next').hidden = S.step === STEPS;
    $('pf-where').textContent = `الخطوة ${S.step} من ${STEPS}`;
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

  // ---------------------------------------------------------------- step 1: files
  const ROLE_OF = {schedule: 'source', curriculum: 'source', support: 'source'};
  async function upload(file, role) {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('role', role);
    return (await api('/portfolio/api/files', {method: 'POST', form: fd})).file;
  }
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
        if (!await confirmBox(`إزالة «${f.name}» من المسار؟`, {ok: 'إزالة', danger: true})) return;
        api('/portfolio/api/files/' + encodeURIComponent(f.id), {method: 'DELETE'}).catch(() => {});
        delete S.files[slot]; touch(); renderFiles();
      }));
    });
  }
  document.querySelectorAll('[data-upload]').forEach(input => input.addEventListener('change', async () => {
    const file = input.files[0], slot = input.dataset.upload;
    input.value = '';
    if (!file) return;
    const drop = input.closest('.pf-drop');
    drop.classList.add('busy');
    try {
      const old = S.files[slot];
      S.files[slot] = await upload(file, ROLE_OF[slot]);
      if (old) api('/portfolio/api/files/' + encodeURIComponent(old.id), {method: 'DELETE'}).catch(() => {});
      touch(); renderFiles();
      msg(`تم رفع «${file.name}».`, 'ok');
    } catch (err) { msg(err.message, 'error'); }
    finally { drop.classList.remove('busy'); }
  }));

  // file pickers of the tool steps: which step-1 file each one reads
  const DEFAULT_SLOT = {schedule: 'schedule', curriculum: 'curriculum', lesson: 'support', activities: 'support'};
  function fileOptions(sel, step) {
    const slots = [['schedule', 'الجدول المدرسي'], ['curriculum', 'المنهج'], ['support', 'الملف الداعم']].filter(([k]) => S.files[k]);
    const cur = (S[step] && S[step].file) || (S.files[DEFAULT_SLOT[step]] || {}).id || (S.files.curriculum || {}).id || '';
    sel.innerHTML = slots.length ? slots.map(([k, l]) => `<option value="${esc(S.files[k].id)}">${esc(l)}: ${esc(stem(S.files[k].name))} (${esc((S.files[k].ext || '').toUpperCase())})</option>`).join('')
      : '<option value="">ارفع الملفات في الخطوة الأولى</option>';
    if (cur && slots.some(([k]) => S.files[k].id === cur)) sel.value = cur;
    sel.onchange = () => { S[step] = S[step] || {}; S[step].file = sel.value; touch(); };
  }

  // ---------------------------------------------------------------- steps 2-5: the platform's tools
  async function run(step, btn) {
    const sel = document.querySelector(`[data-file-select="${step}"]`);
    const st = S[step] = S[step] || {};
    st.file = sel ? sel.value : st.file;
    if (!st.file) { msg('ارفع الملفات المطلوبة في الخطوة الأولى أولًا.', 'error'); return; }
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
    box.innerHTML = chips([['الحصص', (r.entries || []).length], ['المعلمون', trainers.length], ['التعارضات', (r.conflicts || []).length]]) +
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

  // ---------------------------------------------------------------- step 6: export
  const hasContent = {
    schedule: () => !!(S.schedule && S.schedule.result), curriculum: () => !!(S.curriculum && S.curriculum.result),
    lesson: () => !!(S.lesson && S.lesson.pack), activities: () => !!(S.activities && S.activities.pack),
  };
  function renderExport() {
    const ex = S.export = S.export || {outputs: OUTPUTS.map(o => o[0]), bundles: ['pdf']};
    $('pf-outputs').innerHTML = OUTPUTS.map(([k, l]) => {
      const ok = hasContent[k]();
      return `<label class="pf-check${ok ? '' : ' off'}"><input type="checkbox" name="pf-out" value="${k}"${ok && ex.outputs.includes(k) ? ' checked' : ''}${ok ? '' : ' disabled'}> ${esc(l)}${ok ? '' : ' <span class="muted">(لا محتوى بعد)</span>'}</label>`;
    }).join('');
    document.querySelectorAll('input[name=pf-bundle]').forEach(c => { c.checked = ex.bundles.includes(c.value); });
    renderSummary();
  }
  document.addEventListener('change', e => {
    const n = e.target.name;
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
        <span class="row pf-out-actions">${o.fmt !== 'zip' ? `<button type="button" class="btn secondary sm" data-preview="${esc(o.key)}">معاينة</button>` : ''}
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
    if (n === 1) renderFiles();
    document.querySelectorAll('[data-file-select]').forEach(sel => fileOptions(sel, sel.dataset.fileSelect));
    if (n === 2) renderSchedule();
    if (n === 3) renderCurriculum();
    if (n === 4) renderLesson();
    if (n === 5) renderActivities();
    if (n === 6) renderExport();
  }

  // ---------------------------------------------------------------- the session state
  function load(state) {
    S = Object.assign(blank(), state || {});
    S.step = Math.max(1, Math.min(STEPS, +S.step || 1));
    for (const k of ['schedule', 'curriculum', 'lesson', 'activities', 'export']) S[k] = Object.assign(blank()[k], S[k] || {});
    S.curriculum.header = Object.assign({calendar: 'gregorian'}, S.curriculum.header || {});
    lastBuild = null;
    fillBound();
    go(S.step || 1);
  }
  document.querySelectorAll('dialog [data-close]').forEach(b => b.onclick = () => b.closest('dialog').close());

  $('pf-reset').onclick = async () => {
    if (!await confirmBox('البدء من جديد؟ ستُمسح خطوات هذه الجلسة' + (CFG.signed_in ? '، وتبقى الملفات التي صدّرتها في «ملفاتي».' : '.'), {ok: 'البدء من جديد'})) return;
    sessionStorage.removeItem(SS_STATE);
    load(blank());
  };

  $('pf-demo').onclick = async () => {
    if (Object.keys(S.files).length &&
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
  document.querySelectorAll('[data-go]').forEach(b => b.onclick = () => go(+b.dataset.go, true));

  // start: this session's state (a reload keeps every step)
  let saved = null;
  try { saved = JSON.parse(sessionStorage.getItem(SS_STATE) || 'null'); } catch (e) { saved = null; }
  load(saved);
})();
