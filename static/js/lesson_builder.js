(() => {
  const TOOL = 'lesson_builder';
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const LETTERS = ['أ', 'ب', 'ج', 'د'];
  const TIMES = [5, 10, 20, 30, 60, 90, 120, 240];
  const state = {file: null, logo: null, pack: null, tab: 'questions', library: []};

  const drop = $('lb-drop'), input = $('lb-file');
  drop.addEventListener('click', () => input.click());
  ['dragenter', 'dragover'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', ev => setFile(ev.dataTransfer.files[0]));
  input.addEventListener('change', () => { setFile(input.files[0]); input.value = ''; });

  function setFile(f) {
    showError('');
    if (!f) return;
    if (!/\.pdf$/i.test(f.name)) return showError('يرجى اختيار ملف بصيغة PDF');
    if (f.size > MAX_MB * 1048576) return showError(`حجم الملف يتجاوز ${MAX_MB} ميجابايت`);
    state.file = f;
    $('lb-file-list').innerHTML = `<li>${esc(f.name)} <button title="إزالة">✕</button></li>`;
    $('lb-file-list').querySelector('button').onclick = () => { state.file = null; $('lb-file-list').innerHTML = ''; $('lb-run').disabled = true; smartButton(); };
    $('lb-run').disabled = false;
    smartButton();
  }

  $('lb-logo-btn').onclick = () => $('lb-logo').click();
  $('lb-logo').onchange = () => {
    const f = $('lb-logo').files[0];
    if (!f) return;
    if (f.size > 5 * 1048576) return showError('حجم الشعار يجب ألا يتجاوز 5 ميجابايت');
    const r = new FileReader();
    r.onload = () => { state.logo = r.result; $('lb-logo-preview').src = r.result; toggleLogo(true); };
    r.readAsDataURL(f);
  };
  $('lb-logo-clear').onclick = () => { state.logo = null; $('lb-logo').value = ''; toggleLogo(false); };
  function toggleLogo(on) { $('lb-logo-preview').classList.toggle('hidden', !on); $('lb-logo-clear').classList.toggle('hidden', !on); }
  // signed-in users: start with the logo saved in their profile (still replaceable or removable here)
  document.addEventListener('profile:logo', e => { if (!state.logo) { state.logo = e.detail; $('lb-logo-preview').src = e.detail; toggleLogo(true); } });

  function showError(msg) { $('lb-error').innerHTML = msg ? `<div class="alert error">${esc(msg)}</div>` : ''; }
  function busy(btn, on, text) {
    btn.disabled = on;
    if (on) { btn.dataset.html = btn.innerHTML; btn.innerHTML = `<span class="spinner"></span> ${text}`; }
    else if (btn.dataset.html) btn.innerHTML = btn.dataset.html;
  }

  // A readable sentence for every way a request can fail: our own Arabic detail first, then the HTTP status
  // (a proxy timeout or an oversized upload returns HTML, not JSON), then the network itself.
  function failMessage(res, body, step) {
    if (body && typeof body.detail === 'string' && body.detail) return body.detail;
    if (res.status === 413) return 'حجم الملف أكبر من المسموح؛ جرّب ملفًا أصغر أو نطاق صفحات أقل.';
    if (res.status === 429) return 'طلبات كثيرة خلال وقت قصير؛ انتظر قليلًا ثم أعد المحاولة.';
    if (res.status === 422) return 'بعض البيانات المطلوبة ناقصة أو غير صحيحة؛ تحقق من الحقول ثم أعد المحاولة.';
    if (res.status === 502 || res.status === 503 || res.status === 504)
      return `انتهت مهلة الخادم أثناء ${step}؛ جرّب نطاق صفحات أقل (مثل 10 صفحات) ثم أعد المحاولة.`;
    return `تعذّر ${step} (رمز ${res.status})؛ يرجى المحاولة مرة أخرى.`;
  }
  const NETWORK = 'تعذّر الاتصال بالخادم؛ تحقق من اتصال الإنترنت ثم أعد المحاولة.';

  // the smart preparation: shown when the admin turned it on; subscribers only, a few lessons a day
  state.smart = {on: false};
  function smartButton() {
    const b = $('lb-smart'), st = state.smart, left = $('lb-smart-left');
    b.classList.toggle('hidden', !st.on);
    left.classList.toggle('hidden', !st.on);
    $('lb-run').classList.toggle('secondary', !!(st.on && st.allowed && st.left));
    if (!st.on) return;
    b.disabled = !state.file || !st.allowed || !st.left;
    left.innerHTML = !st.allowed
      ? (st.reason === 'guest' ? 'الإعداد بالذكاء الاصطناعي للمشتركين: <a href="/login">سجّل دخولك</a>.' : 'الإعداد بالذكاء الاصطناعي للمشتركين: <a href="/pricing">اطّلع على الباقات</a>.')
      : st.left ? `باقي لك اليوم: ${st.left} من ${st.daily} دروس` : `استخدمت دروسك لليوم (${st.daily}). يتجدد الحد غدًا، وتقدر تستخدم «إعداد المحتوى» الآن.`;
  }
  async function loadSmart() {
    try { const r = await fetch(`/tools/${TOOL}/smart`); if (r.ok) state.smart = await r.json(); } catch (_) {}
    smartButton();
  }
  loadSmart();
  $('lb-smart').onclick = () => run(true, $('lb-smart'));
  $('lb-run').onclick = () => run(false, $('lb-run'));

  async function run(smart, btn) {
    showError('');
    if (!state.file) return showError('اختر ملف PDF للكتاب أو المذكرة أولًا.');
    const s = +$('lb-start').value || 0, e = +$('lb-end').value || 0;
    if (s && e && e < s) return showError('صفحة النهاية يجب أن تكون بعد صفحة البداية');
    if (s && e && e - s + 1 > LESSON_MAX_PAGES) return showError(`الحد الأقصى ${LESSON_MAX_PAGES} صفحة في المرة الواحدة`);
    const fd = new FormData();
    fd.append('files', state.file);
    [['start_page', 'lb-start'], ['end_page', 'lb-end'], ['level', 'lb-level'], ['questions', 'lb-questions'], ['slides', 'lb-slides']]
      .forEach(([k, id]) => fd.append(k, $(id).value));
    if (smart) fd.append('ai', '1');
    busy(btn, true, smart ? 'جارٍ إعداد الدرس...' : 'جارٍ إعداد المحتوى...');
    $('lb-status').textContent = 'قد تستغرق المعالجة دقيقة أو أكثر حسب عدد الصفحات.';
    try {
      const res = await fetch(`/tools/${TOOL}/process`, {method: 'POST', body: fd}).catch(() => { throw new Error(NETWORK); });
      const body = await res.json().catch(() => null);
      if (!res.ok) throw new Error(failMessage(res, body, 'إعداد المحتوى'));
      if (!body || !(body.mcq || body.slides)) throw new Error('وصلت استجابة غير مكتملة من الخادم؛ يرجى المحاولة مرة أخرى.');
      state.pack = body;
      if (!$('lb-title').value && body.lessons?.[0]?.title) $('lb-title').value = body.lessons[0].title;
      renderHeader();
      render();
      $('lb-result').classList.remove('hidden');
      $('lb-result').scrollIntoView({behavior: 'smooth'});
    } catch (err) { showError(err.message); }
    finally { busy(btn, false); $('lb-status').textContent = ''; if (smart) loadSmart(); else smartButton(); }
  }

  function renderHeader() {
    const p = state.pack;
    const count = p.mcq.length + p.true_false.length + p.short_answer.length;
    $('lb-summary').innerHTML = `<span class="chip">الأسئلة<b>${count}</b></span><span class="chip">الشرائح<b>${p.slides.length}</b></span>
      <span class="chip">المسابقات<b>${p.quiz.length}</b></span><span class="chip">الاستراتيجيات<b>${p.strategies.length}</b></span>`;
    $('lb-warnings').innerHTML = (p.warnings || []).map(w => `<div class="alert">${esc(w)}</div>`).join('');
    $('lb-smart-foot').classList.toggle('hidden', !p.meta?.ai);
    $('lb-lessons').innerHTML = p.lessons.length ? '<b>الدروس المستخرجة:</b> ' + p.lessons.map(l => esc(l.title)).join(' • ') : '';
  }

  // manual entry: an empty lesson the teacher fills by hand, exported exactly like a generated one
  $('lb-manual').onclick = () => {
    showError('');
    if (state.pack && !confirm('سيُستبدل المحتوى الحالي بدرس فارغ، هل تريد المتابعة؟')) return;
    state.pack = {lessons: [], mcq: [BLANK.mcq()], true_false: [], short_answer: [], slides: [BLANK.slides()],
                  quiz: [BLANK.quiz()], strategies: [], warnings: ['أدخل الأسئلة والشرائح يدويًا ثم اختر صيغة التصدير.'], meta: {}};
    renderHeader();
    render();
    $('lb-result').classList.remove('hidden');
    $('lb-result').scrollIntoView({behavior: 'smooth'});
  };

  document.querySelectorAll('#lb-result .tab').forEach(t => t.onclick = () => {
    state.tab = t.dataset.tab;
    document.querySelectorAll('#lb-result .tab').forEach(x => x.classList.toggle('active', x === t));
    render();
  });

  const field = (label, path, value, opts = {}) => {
    const attrs = `data-path="${path}" ${opts.type ? `data-type="${opts.type}"` : ''} ${opts.max ? `maxlength="${opts.max}"` : ''}`;
    const v = opts.type === 'lines' ? (value || []).join('\n') : value;
    const ctl = opts.area
      ? `<textarea rows="${opts.rows || 2}" ${attrs}>${esc(v)}</textarea>`
      : `<input type="text" value="${esc(v)}" ${attrs}>`;
    return `<label class="field ${opts.full ? 'full-row' : ''}">${label}${ctl}</label>`;
  };
  const select = (label, path, value, items, type) => `<label class="field">${label}<select data-path="${path}" data-type="${type}">${
    items.map(([v, t]) => `<option value="${v}" ${String(v) === String(value) ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select></label>`;
  const AGAIN = ['mcq', 'true_false', 'short_answer', 'quiz'];
  const item = (title, path, body) => {
    const [list, idx] = path.split('.'), it = state.pack[list]?.[+idx] || {};
    const src = it.page ? ` <span class="q-src">من صفحة ${it.page}</span>` : '';
    const again = state.pack.meta?.ai && state.pack.meta?.ai_ref && AGAIN.includes(list)
      ? `<button type="button" class="btn secondary sm" data-again="${path}">↻ سؤال آخر</button>` : '';
    return `<div class="edit-item"><div class="edit-head"><b>${title}${src}</b>
    <span class="q-acts">${again}<button type="button" class="btn secondary sm" data-del="${path}">حذف</button></span></div><div class="edit-grid">${body}</div></div>`;
  };
  const textOf = q => q.question || q.statement || '';
  async function again(btn) {
    const [list, idx] = btn.dataset.again.split('.');
    busy(btn, true, '...');
    try {
      const res = await fetch(`/tools/${TOOL}/smart/again`, {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ref: state.pack.meta.ai_ref, kind: list, avoid: state.pack[list].map(textOf)})});
      const body = await res.json().catch(() => null);
      if (!res.ok || !body?.item?.length) throw new Error(body?.detail || 'تعذّر إعداد سؤال آخر الآن؛ حاول بعد قليل.');
      state.pack[list][+idx] = body.item[0];
      render();
    } catch (err) { busy(btn, false); alert(err.message); }
  }
  const addBtn = (list, label) => `<button type="button" class="btn secondary sm" data-add="${list}">＋ ${label}</button>`;

  const VIEWS = {
    questions: p => `<h3>أسئلة الاختيار من متعدد (${p.mcq.length})</h3>${p.mcq.map((q, i) => item(`سؤال ${i + 1}`, `mcq.${i}`,
        field('السؤال', `mcq.${i}.question`, q.question, {area: true, full: true}) +
        q.options.map((o, k) => field(`الخيار (${LETTERS[k]})`, `mcq.${i}.options.${k}`, o)).join('') +
        select('الإجابة الصحيحة', `mcq.${i}.answer_index`, q.answer_index, q.options.map((o, k) => [k, `(${LETTERS[k]}) ${o}`]), 'int') +
        field('شرح الإجابة', `mcq.${i}.explanation`, q.explanation, {area: true, full: true}))).join('')}${addBtn('mcq', 'سؤال اختيار من متعدد')}
      <h3 style="margin-top:24px">صواب أم خطأ (${p.true_false.length})</h3>${p.true_false.map((q, i) => item(`عبارة ${i + 1}`, `true_false.${i}`,
        field('العبارة', `true_false.${i}.statement`, q.statement, {area: true, full: true}) +
        select('الإجابة', `true_false.${i}.answer`, q.answer, [[true, 'صح'], [false, 'خطأ']], 'bool') +
        field('شرح الإجابة', `true_false.${i}.explanation`, q.explanation))).join('')}${addBtn('true_false', 'عبارة صواب أم خطأ')}
      <h3 style="margin-top:24px">أسئلة قصيرة (${p.short_answer.length})</h3>${p.short_answer.map((q, i) => item(`سؤال ${i + 1}`, `short_answer.${i}`,
        field('السؤال', `short_answer.${i}.question`, q.question, {area: true, full: true}) +
        field('الإجابة', `short_answer.${i}.answer`, q.answer, {area: true, full: true, rows: 3}))).join('')}${addBtn('short_answer', 'سؤال قصير')}`,
    slides: p => p.slides.map((s, i) => item(`الشريحة ${i + 1}`, `slides.${i}`,
        field('عنوان الشريحة', `slides.${i}.title`, s.title, {full: true}) +
        field('النقاط (نقطة في كل سطر)', `slides.${i}.bullets`, s.bullets, {area: true, full: true, rows: 5, type: 'lines'}) +
        field('ملاحظات الشرح للمعلم', `slides.${i}.notes`, s.notes, {area: true, full: true, rows: 3}))).join('') + addBtn('slides', 'شريحة'),
    quiz: p => `<p class="muted">جاهزة للتصدير إلى Kahoot و Quizizz و Wordwall. السؤال حتى 120 حرفًا والخيار حتى 75 حرفًا.</p>` +
      p.quiz.map((q, i) => item(`سؤال ${i + 1}`, `quiz.${i}`,
        field('السؤال', `quiz.${i}.question`, q.question, {full: true, max: 120}) +
        q.options.map((o, k) => field(`الخيار ${k + 1}`, `quiz.${i}.options.${k}`, o, {max: 75})).join('') +
        select('الإجابة الصحيحة', `quiz.${i}.correct`, q.correct, q.options.map((o, k) => [k + 1, `${k + 1}: ${o}`]), 'int') +
        select('الوقت (ثانية)', `quiz.${i}.time`, q.time, TIMES.map(t => [t, t]), 'int'))).join('') + addBtn('quiz', 'سؤال مسابقة'),
    strategies: p => p.strategies.length ? p.strategies.map((s, i) => item(`${esc(s.name)} — <span class="muted">${esc(s.lesson_title)}</span>`, `strategies.${i}`,
        `<div class="full-row muted">${esc(s.category || '')}</div>` +
        field('الدرس', `strategies.${i}.lesson_title`, s.lesson_title) +
        field('المدة المقترحة', `strategies.${i}.duration`, s.duration) +
        field('سبب اختيار الاستراتيجية لهذا الدرس', `strategies.${i}.reason`, s.reason, {area: true, full: true, rows: 3}) +
        field('الأدوات اللازمة (أداة في كل سطر)', `strategies.${i}.tools`, s.tools, {area: true, full: true, rows: 3, type: 'lines'}) +
        field('خطوات التنفيذ (خطوة في كل سطر)', `strategies.${i}.steps`, s.steps, {area: true, full: true, rows: 7, type: 'lines'}) +
        field('المهمة الختامية للتحقق من الفهم', `strategies.${i}.closing_task`, s.closing_task, {area: true, full: true, rows: 2}))).join('')
      : '<p class="muted">لا توجد استراتيجيات مقترحة.</p>',
  };

  function render() {
    $('lb-tab-body').innerHTML = VIEWS[state.tab](state.pack);
  }

  function setPath(path, raw, type) {
    const keys = path.split('.');
    let obj = state.pack;
    keys.slice(0, -1).forEach(k => obj = obj[k]);
    obj[keys.at(-1)] = type === 'int' ? +raw : type === 'bool' ? raw === 'true' : type === 'lines' ? raw.split('\n').map(x => x.trim()).filter(Boolean) : raw;
  }
  const body = $('lb-tab-body');
  body.addEventListener('input', e => { const p = e.target.dataset.path; if (p) setPath(p, e.target.value, e.target.dataset.type); });
  body.addEventListener('change', e => {
    const p = e.target.dataset.path;
    if (!p) return;
    setPath(p, e.target.value, e.target.dataset.type);
    if (/options\.\d+$/.test(p)) render();
  });
  const BLANK = {
    mcq: () => ({question: '', options: ['', '', '', ''], answer_index: 0, explanation: ''}),
    true_false: () => ({statement: '', answer: true, explanation: ''}),
    short_answer: () => ({question: '', answer: ''}),
    slides: () => ({title: 'شريحة جديدة', bullets: [], notes: ''}),
    quiz: () => ({question: '', options: ['', '', '', ''], correct: 1, time: 20}),
  };
  body.addEventListener('click', e => {
    const del = e.target.closest('[data-del]'), add = e.target.closest('[data-add]'), ag = e.target.closest('[data-again]');
    if (ag) return again(ag);
    if (del) {
      const [list, idx] = del.dataset.del.split('.');
      if (!confirm('حذف هذا العنصر؟')) return;
      state.pack[list].splice(+idx, 1);
    } else if (add) state.pack[add.dataset.add].push(BLANK[add.dataset.add]());
    else return;
    renderHeader();
    render();
  });

  document.querySelectorAll('[data-lb-export]').forEach(btn => btn.onclick = async () => {
    const fmt = btn.dataset.lbExport;
    if (!state.pack) return alert('أعدّ المحتوى أولًا ثم اختر صيغة التصدير.');
    busy(btn, true, 'جارٍ التجهيز...');
    try {
      // the logo only appears in the presentation and the PDF; the quiz files never need it
      const logo = (fmt === 'pptx' || fmt === 'pdf') ? state.logo : null;
      const res = await fetch(`/tools/${TOOL}/export/${fmt}`, {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({pack: state.pack, logo, title: $('lb-title').value.trim(),
          organization: $('lb-org').value.trim(), author: $('lb-author').value.trim()})}).catch(() => { throw new Error(NETWORK); });
      if (!res.ok) throw new Error(failMessage(res, await res.json().catch(() => null), 'تجهيز الملف'));
      const blob = await res.blob();
      const name = (res.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/)?.[1] || `lesson.${fmt}`;
      const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(blob), download: name});
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    } catch (err) { alert(err.message); }
    finally { busy(btn, false); }
  });

  // drafts, reopening from "ملفاتي" and quick preview (workflow.js)
  (window.WORK_TOOLS = window.WORK_TOOLS || []).push({
    id: TOOL, formats: ['pdf', 'pptx'],
    title: () => $('lb-title').value.trim() || state.pack?.lessons?.[0]?.title || '',
    collect: () => (state.pack ? {pack: state.pack, logo: state.logo, title: $('lb-title').value.trim(),
      organization: $('lb-org').value.trim(), author: $('lb-author').value.trim()} : null),
    apply: d => {
      if (!d.pack || typeof d.pack !== 'object') return;
      const p = d.pack;
      ['lessons', 'mcq', 'true_false', 'short_answer', 'slides', 'quiz', 'strategies', 'warnings'].forEach(k => { if (!Array.isArray(p[k])) p[k] = []; });
      p.meta = p.meta && typeof p.meta === 'object' ? p.meta : {};
      state.pack = p;
      [['lb-title', 'title'], ['lb-org', 'organization'], ['lb-author', 'author']].forEach(([id, k]) => { if (typeof d[k] === 'string') $(id).value = d[k]; });
      showError('');
      renderHeader();
      render();
      $('lb-result').classList.remove('hidden');
    },
  });
})();
