/* «مُعدّ ملف الإنجاز»: the nine-step wizard. The whole state is one object (S): kept in sessionStorage for
   visitors, saved as a draft on the server for signed-in users (every minute when changed, and on demand). */
(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const CFG = JSON.parse($('pf-data').textContent);
  const STEPS = 9;
  const SS_STATE = 'pf-state', SS_DRAFT = 'pf-draft-id';
  const AUTOSAVE_MS = 60000;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const toast = (html, kind) => (window.platformToast ? window.platformToast(html, kind) : null);
  const confirmBox = (msg, opts) => (window.platformConfirm ? window.platformConfirm(msg, opts) : Promise.resolve(window.confirm(msg)));
  const uid = () => 'ax-' + Math.random().toString(36).slice(2, 10);
  // «name» (PDF): an extension after Arabic text would be shown on the wrong side, so it goes in its own badge
  const stem = n => String(n || '').replace(/\.[A-Za-z0-9]{2,5}$/, '');
  const kb = n => (n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB');
  const DAYS = ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس'];
  const QTYPES = {choice: 'اختيار من متعدد', checkbox: 'اختيار أكثر من إجابة', short: 'إجابة قصيرة', paragraph: 'إجابة مطوّلة', truefalse: 'صواب أو خطأ'};
  const STUDENT = [['name', 'اسم الطالب', 'text'], ['grade', 'الصف', 'text'], ['subject', 'المادة', 'text'], ['duration', 'المدة', 'text'],
    ['owner', 'المسؤول', 'text'], ['weaknesses', 'نقاط الضعف', 'area'], ['goals', 'الأهداف', 'area'],
    ['actions', 'الإجراءات والاستراتيجيات', 'area'], ['indicators', 'مؤشرات التحقق', 'area'], ['notes', 'ملاحظات', 'area']];
  const OUTPUTS = [['portfolio', 'ملف الإنجاز (الغلاف والنبذة والمحاور والشواهد)'], ['schedule', 'الجدول الدراسي'],
    ['curriculum', 'خطة توزيع المنهج'], ['lesson', 'إعداد الدرس'], ['activities', 'أنشطة الصف'],
    ['questions', 'أسئلة الاختبار'], ['remedial', 'الخطط العلاجية']];
  const FMT = {pdf: 'PDF', docx: 'Word', zip: 'ZIP'};

  const blank = () => ({version: 1, step: 1, files: {}, schedule: {}, curriculum: {weeks: 10, linked: true, header: {calendar: 'gregorian'}},
    lesson: {questions: 12, slides: 8}, activities: {mode: 'groups'}, questions: {title: '', items: [], approved: false},
    remedial: {students: []}, portfolio: {cover: {role: 'معلم'}, bio: '', axes: [], evidence: []}, logo: null,
    export: {outputs: OUTPUTS.map(o => o[0]), formats: ['pdf'], bundles: ['pdf']}});
  let S = blank();
  let draftId = null, dirty = false, saving = false, lastBuild = null;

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
    dirty = true;
    try { sessionStorage.setItem(SS_STATE, JSON.stringify(S)); } catch (e) { /* storage full: the server draft still works */ }
    renderProgress();
    if (CFG.signed_in) $('pf-save-state').textContent = 'توجد تغييرات لم تُحفظ بعد.';
  }

  // ---------------------------------------------------------------- completion and navigation
  const done = {
    1: () => Object.keys(S.files || {}).length >= 2,
    2: () => !!(S.schedule && S.schedule.result),
    3: () => !!(S.curriculum && S.curriculum.result),
    4: () => !!(S.lesson && S.lesson.pack),
    5: () => !!(S.activities && S.activities.pack),
    6: () => !!(S.questions && S.questions.items && S.questions.items.length && S.questions.approved),
    7: () => !!(S.remedial && S.remedial.students && S.remedial.students.some(s => (s.name || '').trim())),
    8: () => !!(S.portfolio && S.portfolio.cover && (S.portfolio.cover.name || '').trim() && (S.portfolio.axes || []).length),
    9: () => !!lastBuild,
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

  // ---------------------------------------------------------------- step 6: questions
  function renderQuestions() {
    fillBound(document.querySelector('.pf-panel[data-step="6"]'));
    const list = $('pf-q-list'), items = S.questions.items = S.questions.items || [];
    list.innerHTML = '';
    items.forEach((q, i) => {
      const li = document.createElement('li');
      li.className = 'pf-q';
      li.innerHTML = `<div class="pf-grid">
          <label class="field pf-wide">نص السؤال ${i + 1}<input type="text" maxlength="600" data-q="text" value="${esc(q.text)}"></label>
          <label class="field">النوع<select data-q="type">${Object.entries(QTYPES).map(([k, l]) => `<option value="${k}"${q.type === k ? ' selected' : ''}>${l}</option>`).join('')}</select></label>
        </div>
        <div class="pf-grid">
          <label class="field pf-wide">الخيارات (خيار في كل سطر)<textarea rows="3" data-q="options"${['choice', 'checkbox'].includes(q.type) ? '' : ' disabled'}>${esc((q.options || []).join('\n'))}</textarea></label>
          <label class="field">الإجابة الصحيحة<input type="text" maxlength="400" data-q="answer" value="${esc(q.answer || '')}" placeholder="${q.type === 'checkbox' ? 'افصل بين الإجابات بـ ؛' : ''}"></label>
        </div>
        <div class="row"><button type="button" class="btn ghost sm" data-q-del>حذف السؤال</button></div>`;
      li.querySelectorAll('[data-q]').forEach(el => el.addEventListener('input', () => {
        const k = el.dataset.q;
        q[k] = k === 'options' ? el.value.split('\n').map(s => s.trim()).filter(Boolean) : el.value;
        if (k === 'type') renderQuestions();
        S.questions.approved = false;
        touch();
      }));
      li.querySelector('[data-q="type"]').addEventListener('change', () => renderQuestions());
      li.querySelector('[data-q-del]').onclick = () => { items.splice(i, 1); touch(); renderQuestions(); };
      list.appendChild(li);
    });
    $('pf-q-count').textContent = items.length ? `${items.length} سؤالًا` : 'لم تُضف أسئلة بعد.';
    fillBound(document.querySelector('.pf-q-foot'));
  }
  $('pf-q-add').onclick = () => { S.questions.items.push({text: '', type: 'choice', options: [], answer: ''}); touch(); renderQuestions(); };
  $('pf-q-file').addEventListener('change', async e => {
    const file = e.target.files[0];
    e.target.value = '';
    if (!file) return;
    const fd = new FormData();
    fd.append('file', file);
    try {
      const out = await api('/portfolio/api/questions/import', {method: 'POST', form: fd});
      if (S.questions.items.length && !await confirmBox(`استُخرج ${out.items.length} سؤالًا. استبدال الأسئلة الحالية بها؟`, {ok: 'استبدال', cancel: 'إضافتها للحالية'})) {
        S.questions.items = S.questions.items.concat(out.items);
      } else S.questions.items = out.items;
      S.questions.approved = false;
      touch(); renderQuestions();
      msg(`تم استيراد ${out.items.length} سؤالًا؛ راجعها وعدّل ما يلزم ثم اعتمدها.`, 'ok');
    } catch (err) { msg(err.message, 'error'); }
  });
  if ($('pf-g-run')) $('pf-g-run').onclick = async () => {
    const btn = $('pf-g-run');
    busy(btn, true, 'جارٍ القراءة…');
    try {
      const out = await api('/portfolio/api/questions/google', {method: 'POST', json: {form: $('pf-g-form').value}});
      S.questions.items = out.items;
      if (out.title && !S.questions.title) S.questions.title = out.title;
      S.questions.approved = false;
      touch(); renderQuestions();
      msg(`تمت قراءة ${out.items.length} سؤالًا من الاستمارة.`, 'ok');
    } catch (err) { msg(err.message, 'error'); }
    finally { busy(btn, false); }
  };

  // ---------------------------------------------------------------- step 7: remedial plans
  function renderStudents() {
    const box = $('pf-students'), list = S.remedial.students = S.remedial.students || [];
    box.innerHTML = '';
    list.forEach((s, i) => {
      const card = document.createElement('fieldset');
      card.className = 'pf-student';
      card.innerHTML = `<legend>${esc(s.name || `طالب ${i + 1}`)}</legend><div class="pf-grid">${STUDENT.map(([k, l, t]) => t === 'area'
        ? `<label class="field pf-wide">${l}<textarea rows="2" maxlength="1500" data-s="${k}">${esc(s[k] || '')}</textarea></label>`
        : `<label class="field">${l}<input type="text" maxlength="120" data-s="${k}" value="${esc(s[k] || '')}"></label>`).join('')}</div>
        <div class="row"><button type="button" class="btn ghost sm" data-s-del>حذف خطة هذا الطالب</button></div>`;
      card.querySelectorAll('[data-s]').forEach(el => el.addEventListener('input', () => {
        s[el.dataset.s] = el.value;
        if (el.dataset.s === 'name') card.querySelector('legend').textContent = el.value || `طالب ${i + 1}`;
        touch();
      }));
      card.querySelector('[data-s-del]').onclick = async () => {
        if (!await confirmBox(`حذف خطة «${s.name || `طالب ${i + 1}`}»؟`, {ok: 'حذف', danger: true})) return;
        list.splice(i, 1); touch(); renderStudents();
      };
      box.appendChild(card);
    });
  }
  $('pf-add-student').onclick = () => {
    if (S.remedial.students.length >= CFG.limits.students) { msg(`الحد الأقصى ${CFG.limits.students} طالبًا.`, 'error'); return; }
    S.remedial.students.push({subject: (S.curriculum.header || {}).subject || '', grade: (S.curriculum.header || {}).stage || '',
      owner: (S.portfolio.cover || {}).name || ''});
    touch(); renderStudents();
    const last = $('pf-students').lastElementChild;
    if (last) last.querySelector('input').focus();
  };

  // ---------------------------------------------------------------- step 8: portfolio (axes and evidence)
  let dragFrom = null;
  function moveAxis(from, to) {
    const axes = S.portfolio.axes;
    if (to < 0 || to >= axes.length || from === to) return;
    const [a] = axes.splice(from, 1);
    axes.splice(to, 0, a);
    touch(); renderAxes(); renderEvidence();
    const btn = $('pf-axes').children[to] && $('pf-axes').children[to].querySelector(to > from ? '[data-down]' : '[data-up]');
    if (btn && !btn.disabled) btn.focus();
  }
  function renderAxes() {
    const list = $('pf-axes'), axes = S.portfolio.axes = S.portfolio.axes || [];
    list.innerHTML = '';
    axes.forEach((a, i) => {
      const li = document.createElement('li');
      li.className = 'pf-axis';
      li.draggable = true;
      li.innerHTML = `<span class="pf-handle" aria-hidden="true" title="اسحب لإعادة الترتيب">⠿</span>
        <div class="pf-axis-body"><label class="field">عنوان المحور ${i + 1}<input type="text" maxlength="160" data-a="title" value="${esc(a.title)}"></label>
        <label class="field">الوصف<textarea rows="2" maxlength="2500" data-a="description">${esc(a.description || '')}</textarea></label></div>
        <div class="pf-axis-tools">
          <button type="button" class="btn ghost sm" data-up aria-label="نقل المحور «${esc(a.title || i + 1)}» إلى الأعلى"${i === 0 ? ' disabled' : ''}>▲</button>
          <button type="button" class="btn ghost sm" data-down aria-label="نقل المحور «${esc(a.title || i + 1)}» إلى الأسفل"${i === axes.length - 1 ? ' disabled' : ''}>▼</button>
          <button type="button" class="btn ghost sm" data-del aria-label="حذف المحور «${esc(a.title || i + 1)}»">حذف</button></div>`;
      li.querySelectorAll('[data-a]').forEach(el => el.addEventListener('input', () => { a[el.dataset.a] = el.value; touch(); if (el.dataset.a === 'title') renderEvidence(); }));
      li.querySelector('[data-up]').onclick = () => moveAxis(i, i - 1);
      li.querySelector('[data-down]').onclick = () => moveAxis(i, i + 1);
      li.querySelector('[data-del]').onclick = async () => {
        if (!await confirmBox(`حذف المحور «${a.title || i + 1}»؟ تبقى شواهده ضمن «شواهد عامة».`, {ok: 'حذف', danger: true})) return;
        axes.splice(i, 1);
        S.portfolio.evidence.forEach(e => { if (e.axis === a.id) e.axis = ''; });
        touch(); renderAxes(); renderEvidence();
      };
      li.addEventListener('dragstart', e => { dragFrom = i; li.classList.add('dragging'); e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', String(i)); });
      li.addEventListener('dragend', () => { li.classList.remove('dragging'); dragFrom = null; });
      li.addEventListener('dragover', e => { if (dragFrom !== null) { e.preventDefault(); li.classList.add('over'); } });
      li.addEventListener('dragleave', () => li.classList.remove('over'));
      li.addEventListener('drop', e => { e.preventDefault(); li.classList.remove('over'); if (dragFrom !== null) moveAxis(dragFrom, i); });
      list.appendChild(li);
    });
  }
  $('pf-add-axis').onclick = () => {
    if (S.portfolio.axes.length >= CFG.limits.axes) { msg(`الحد الأقصى ${CFG.limits.axes} محورًا.`, 'error'); return; }
    S.portfolio.axes.push({id: uid(), title: '', description: ''});
    touch(); renderAxes(); renderEvidence();
    $('pf-axes').lastElementChild.querySelector('input').focus();
  };

  function renderEvidence() {
    const list = $('pf-evidence'), ev = S.portfolio.evidence = S.portfolio.evidence || [];
    list.innerHTML = '';
    const axisOpts = '<option value="">شواهد عامة (بلا محور)</option>' + S.portfolio.axes.map(a => `<option value="${esc(a.id)}">${esc(a.title || 'محور بلا عنوان')}</option>`).join('');
    ev.forEach((e, i) => {
      const li = document.createElement('li');
      li.className = 'pf-ev';
      li.innerHTML = `<img class="pf-thumb" alt="" loading="lazy" src="/portfolio/api/files/${encodeURIComponent(e.file)}/thumb">
        <div class="pf-ev-body"><div class="pf-grid">
          <label class="field">عنوان الشاهد<input type="text" maxlength="160" data-e="title" value="${esc(e.title || '')}"></label>
          <label class="field">المحور<select data-e="axis">${axisOpts}</select></label></div>
          <label class="field">الوصف<textarea rows="2" maxlength="1200" data-e="description">${esc(e.description || '')}</textarea></label>
          <div class="row"><span class="muted">«${esc(stem(e.name))}» <span class="badge">${esc((e.ext || '').toUpperCase())}</span></span>
          <button type="button" class="btn ghost sm" data-e-del>حذف الشاهد</button></div></div>`;
      li.querySelector('[data-e="axis"]').value = e.axis || '';
      li.querySelector('img').onerror = function () { this.replaceWith(Object.assign(document.createElement('div'), {className: 'pf-thumb missing', textContent: 'الملف غير متاح'})); };
      li.querySelectorAll('[data-e]').forEach(el => el.addEventListener(el.tagName === 'SELECT' ? 'change' : 'input', () => { e[el.dataset.e] = el.value; touch(); }));
      li.querySelector('[data-e-del]').onclick = async () => {
        if (!await confirmBox(`حذف الشاهد «${e.title || e.name}»؟`, {ok: 'حذف', danger: true})) return;
        api('/portfolio/api/files/' + encodeURIComponent(e.file), {method: 'DELETE'}).catch(() => {});
        ev.splice(i, 1); touch(); renderEvidence();
      };
      list.appendChild(li);
    });
    $('pf-ev-count').textContent = `${ev.length} من ${CFG.limits.evidence}`;
  }
  $('pf-ev-file').addEventListener('change', async e => {
    const files = [...e.target.files];
    e.target.value = '';
    const room = CFG.limits.evidence - S.portfolio.evidence.length;
    if (files.length > room) msg(`يمكن إضافة ${Math.max(room, 0)} شاهدًا فقط (الحد ${CFG.limits.evidence}).`, 'error');
    const drop = e.target.closest('.pf-drop');
    drop.classList.add('busy');
    let added = 0;
    for (const f of files.slice(0, Math.max(room, 0))) {
      try {
        const meta = await upload(f, 'evidence');
        S.portfolio.evidence.push({file: meta.id, title: meta.name.replace(/\.[a-z]+$/i, ''), description: '', axis: '', name: meta.name, ext: meta.ext});
        added++;
      } catch (err) { msg(`«${f.name}»: ${err.message}`, 'error'); }
    }
    drop.classList.remove('busy');
    if (added) { touch(); renderEvidence(); toast(`أُضيف ${added} شاهد.`, 'ok'); }
  });

  function renderLogo() {
    const box = $('pf-logo-current');
    box.innerHTML = '';
    if (S.logo && S.logo.id) {
      box.appendChild(fileChip(S.logo, () => { api('/portfolio/api/files/' + encodeURIComponent(S.logo.id), {method: 'DELETE'}).catch(() => {}); S.logo = null; touch(); renderLogo(); }));
    } else if (CFG.profile_logo) {
      box.innerHTML = `<img src="${esc(CFG.profile_logo)}" alt="شعار الملف الشخصي" class="pf-logo-img">`;
    }
  }
  $('pf-logo-file').addEventListener('change', async e => {
    const f = e.target.files[0];
    e.target.value = '';
    if (!f) return;
    try { S.logo = await upload(f, 'logo'); touch(); renderLogo(); } catch (err) { msg(err.message, 'error'); }
  });

  function renderPortfolio() {
    const cover = S.portfolio.cover = S.portfolio.cover || {};
    if (!cover.name && S.schedule && S.schedule.trainer) cover.name = S.schedule.trainer;
    if (!cover.field && S.curriculum.header && S.curriculum.header.subject) cover.field = S.curriculum.header.subject;
    fillBound(document.querySelector('.pf-panel[data-step="8"]'));
    renderLogo(); renderAxes(); renderEvidence();
  }

  // ---------------------------------------------------------------- step 9: export
  const hasContent = {
    portfolio: () => !!((S.portfolio.cover || {}).name || S.portfolio.bio || S.portfolio.axes.length),
    schedule: () => !!(S.schedule && S.schedule.result), curriculum: () => !!(S.curriculum && S.curriculum.result),
    lesson: () => !!(S.lesson && S.lesson.pack), activities: () => !!(S.activities && S.activities.pack),
    questions: () => !!S.questions.items.length, remedial: () => S.remedial.students.some(s => (s.name || '').trim()),
  };
  function renderExport() {
    const ex = S.export = S.export || {outputs: OUTPUTS.map(o => o[0]), formats: ['pdf'], bundles: ['pdf']};
    $('pf-outputs').innerHTML = OUTPUTS.map(([k, l]) => {
      const ok = hasContent[k]();
      return `<label class="pf-check${ok ? '' : ' off'}"><input type="checkbox" name="pf-out" value="${k}"${ok && ex.outputs.includes(k) ? ' checked' : ''}${ok ? '' : ' disabled'}> ${esc(l)}${ok ? '' : ' <span class="muted">(لا محتوى بعد)</span>'}</label>`;
    }).join('');
    document.querySelectorAll('input[name=pf-fmt]').forEach(c => { c.checked = ex.formats.includes(c.value); });
    document.querySelectorAll('input[name=pf-bundle]').forEach(c => { c.checked = ex.bundles.includes(c.value); });
    renderSummary();
  }
  document.addEventListener('change', e => {
    const n = e.target.name;
    if (!['pf-out', 'pf-fmt', 'pf-bundle'].includes(n)) return;
    const pick = name => [...document.querySelectorAll(`input[name=${name}]:checked`)].map(c => c.value);
    S.export = {outputs: pick('pf-out'), formats: pick('pf-fmt'), bundles: pick('pf-bundle')};
    touch();
  });
  function renderSummary() {
    const box = $('pf-summary');
    if (!lastBuild) { box.innerHTML = ''; return; }
    const rows = lastBuild.outputs.map(o => `<li class="pf-out">
        <span class="pf-out-name"><strong>${esc(o.title)}</strong><span class="muted">«${esc(stem(o.name))}»</span></span>
        <span class="badge">${FMT[o.fmt] || esc(o.fmt)}</span>
        <span class="muted">${o.pages ? `${o.pages} ${o.pages === 1 ? 'صفحة' : o.pages === 2 ? 'صفحتان' : 'صفحات'}${o.fmt === 'docx' ? ' تقريبًا' : ''}` : '—'}</span>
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
      lastBuild = await api('/portfolio/api/build', {method: 'POST', json: {state: S, outputs: ex.outputs, formats: ex.formats, bundles: ex.bundles}});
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
    if (n === 6) renderQuestions();
    if (n === 7) renderStudents();
    if (n === 8) renderPortfolio();
    if (n === 9) renderExport();
  }

  // ---------------------------------------------------------------- drafts (signed-in) and session (visitors)
  function load(state) {
    S = Object.assign(blank(), state || {});
    for (const k of ['schedule', 'curriculum', 'lesson', 'activities', 'questions', 'remedial', 'portfolio', 'export']) S[k] = Object.assign(blank()[k], S[k] || {});
    S.portfolio.cover = Object.assign({role: 'معلم'}, S.portfolio.cover || {});
    S.curriculum.header = Object.assign({calendar: 'gregorian'}, S.curriculum.header || {});
    lastBuild = null;
    fillBound();
    go(S.step || 1);
  }
  async function saveDraft(manual) {
    if (!CFG.signed_in || saving || (!dirty && !manual)) return;
    saving = true;
    const label = $('pf-save-state');
    try {
      const out = draftId ? await api('/portfolio/api/drafts/' + draftId, {method: 'PUT', json: {state: S}})
        : await api('/portfolio/api/drafts', {method: 'POST', json: {state: S}});
      draftId = out.draft.id;
      sessionStorage.setItem(SS_DRAFT, String(draftId));
      dirty = false;
      label.textContent = `حُفظت المسودة «${out.draft.title}» الساعة ${new Date().toLocaleTimeString('ar', {hour: '2-digit', minute: '2-digit'})}.`;
      if (manual) toast('تم حفظ المسودة.', 'ok');
    } catch (err) {
      label.textContent = 'تعذّر الحفظ التلقائي: ' + err.message;
      if (manual) msg(err.message, 'error');
    } finally { saving = false; }
  }
  if (CFG.signed_in) {
    $('pf-save').onclick = () => saveDraft(true);
    setInterval(() => saveDraft(false), AUTOSAVE_MS);
    window.addEventListener('beforeunload', e => { if (dirty) { e.preventDefault(); e.returnValue = ''; } });
    $('pf-drafts-btn').onclick = async () => {
      const d = $('pf-drafts'), list = $('pf-draft-list');
      list.innerHTML = '<li class="muted">جارٍ التحميل…</li>';
      d.showModal();
      try {
        const out = await api('/portfolio/api/drafts');
        $('pf-drafts-empty').hidden = !!out.drafts.length;
        list.innerHTML = '';
        out.drafts.forEach(dr => {
          const li = document.createElement('li');
          li.className = 'pf-draft' + (dr.id === draftId ? ' current' : '');
          li.innerHTML = `<span><strong>${esc(dr.title)}</strong><span class="muted">الخطوة ${dr.step} · آخر تحديث ${esc(dr.updated_at.replace('T', ' ').slice(0, 16))}</span></span>
            <span class="row"><button type="button" class="btn sm" data-open>فتح</button><button type="button" class="btn ghost sm" data-del>حذف</button></span>`;
          li.querySelector('[data-open]').onclick = async () => {
            if (dirty && !await confirmBox('لديك تغييرات غير محفوظة في المسودة الحالية. فتح المسودة الأخرى دون حفظها؟', {ok: 'فتح'})) return;
            const got = await api('/portfolio/api/drafts/' + dr.id);
            draftId = dr.id; sessionStorage.setItem(SS_DRAFT, String(draftId));
            load(got.draft.state); dirty = false;
            $('pf-save-state').textContent = `فُتحت المسودة «${dr.title}».`;
            d.close();
          };
          li.querySelector('[data-del]').onclick = async () => {
            if (!await confirmBox(`حذف المسودة «${dr.title}» نهائيًا؟`, {ok: 'حذف', danger: true})) return;
            await api('/portfolio/api/drafts/' + dr.id, {method: 'DELETE'});
            if (dr.id === draftId) { draftId = null; sessionStorage.removeItem(SS_DRAFT); }
            li.remove();
          };
          list.appendChild(li);
        });
      } catch (err) { list.innerHTML = `<li class="alert error">${esc(err.message)}</li>`; }
    };
  }
  document.querySelectorAll('dialog [data-close]').forEach(b => b.onclick = () => b.closest('dialog').close());

  $('pf-reset').onclick = async () => {
    if (!await confirmBox('بدء ملف إنجاز جديد؟ ' + (CFG.signed_in ? 'تبقى المسودة الحالية محفوظة في «مسوداتي».' : 'ستُمسح بيانات هذه الجلسة.'), {ok: 'بدء جديد'})) return;
    if (CFG.signed_in && dirty) await saveDraft(true);
    draftId = null; sessionStorage.removeItem(SS_DRAFT); sessionStorage.removeItem(SS_STATE);
    load(blank()); dirty = false;
  };

  $('pf-demo').onclick = async () => {
    if ((Object.keys(S.files).length || S.portfolio.axes.length) &&
        !await confirmBox('تعبئة المسار ببيانات تجريبية تستبدل ما في الصفحة الآن. متابعة؟', {ok: 'تعبئة'})) return;
    const btn = $('pf-demo');
    busy(btn, true, 'جارٍ تجهيز البيانات…');
    try {
      const out = await api('/portfolio/api/demo', {method: 'POST'});
      draftId = null; sessionStorage.removeItem(SS_DRAFT);
      load(out.state); touch();
      msg('عُبّئ المسار كاملًا ببيانات وصور تجريبية بأسماء وهمية. تنقّل بين الخطوات لمراجعتها، ثم ولّد الملفات من الخطوة الأخيرة.', 'ok');
    } catch (err) { msg(err.message, 'error'); }
    finally { busy(btn, false); }
  };

  // navigation
  $('pf-prev').onclick = () => go(S.step - 1, true);
  $('pf-next').onclick = () => go(S.step + 1, true);
  document.querySelectorAll('[data-go]').forEach(b => b.onclick = () => go(+b.dataset.go, true));

  // start: the visitor's session state, or the signed-in user's last draft
  (async () => {
    let state = null;
    try { state = JSON.parse(sessionStorage.getItem(SS_STATE) || 'null'); } catch (e) { state = null; }
    const id = +sessionStorage.getItem(SS_DRAFT) || null;
    if (CFG.signed_in && id) {
      try { const got = await api('/portfolio/api/drafts/' + id); draftId = id; state = got.draft.state; }
      catch (e) { sessionStorage.removeItem(SS_DRAFT); }
    }
    load(state);
    dirty = false;
  })();
})();
