(() => {
  const TOOL = 'grade_calculator';
  const KEY = 'gc-draft-v1';
  const C = window.GradeCore;
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const fmt = x => (x === null || x === undefined ? '—' : String(Number.isInteger(x) ? x : +x.toFixed(2)));
  const gpa = x => (x === null || x === undefined ? '—' : x.toFixed(2));
  const HEADER = ['student', 'organization', 'stage', 'term', 'author', 'title'];
  const SIGNED_IN = !!$('gc-saved-list');

  const blankSubject = () => ({name: '', parts: [{label: '', earned: '', max: '100'}]});
  const splitSubject = () => ({name: '', parts: [{label: 'أعمال السنة', earned: '', max: '40'}, {label: 'الاختبار النهائي', earned: '', max: '60'}]});
  const blankCourse = () => ({name: '', hours: '', percent: '', letter: ''});
  const fresh = () => ({mode: 'grades', grades: {pass_mark: '50', subjects: [blankSubject(), blankSubject(), blankSubject()]},
    gpa: {scale: '5', prev_gpa: '', prev_hours: '', courses: [blankCourse(), blankCourse(), blankCourse(), blankCourse()]}, header: {}});
  let state = fresh(), logo = null;

  // ----- draft in this browser -----
  function load() {
    try {
      const d = JSON.parse(localStorage.getItem(KEY) || 'null');
      if (d && d.grades && d.gpa) state = sanitize(d);
    } catch (_) { /* keep defaults */ }
  }
  function sanitize(d) {
    const base = fresh();
    const s = {mode: d.mode === 'gpa' ? 'gpa' : 'grades', header: typeof d.header === 'object' && d.header ? d.header : {},
      grades: {pass_mark: String(d.grades?.pass_mark ?? '50'), subjects: (Array.isArray(d.grades?.subjects) ? d.grades.subjects : base.grades.subjects)
        .slice(0, 60).map(x => ({name: String(x?.name ?? ''), parts: (Array.isArray(x?.parts) && x.parts.length ? x.parts : [{label: '', earned: '', max: '100'}])
          .slice(0, 8).map(p => ({label: String(p?.label ?? ''), earned: String(p?.earned ?? ''), max: String(p?.max ?? '')}))}))},
      gpa: {scale: String(d.gpa?.scale) === '4' ? '4' : '5', prev_gpa: String(d.gpa?.prev_gpa ?? ''), prev_hours: String(d.gpa?.prev_hours ?? ''),
        courses: (Array.isArray(d.gpa?.courses) ? d.gpa.courses : base.gpa.courses).slice(0, 60)
          .map(x => ({name: String(x?.name ?? ''), hours: String(x?.hours ?? ''), percent: String(x?.percent ?? ''), letter: String(x?.letter ?? '')}))}};
    if (!s.grades.subjects.length) s.grades.subjects = [blankSubject()];
    if (!s.gpa.courses.length) s.gpa.courses = [blankCourse()];
    return s;
  }
  let saveTimer = null;
  function writeDraft() {
    saveTimer = null;
    try { localStorage.setItem(KEY, JSON.stringify(state)); $('gc-autosave').textContent = 'حُفظ في هذا المتصفح'; } catch (_) { /* storage full or off */ }
  }
  function persist() {
    HEADER.forEach(k => { state.header[k] = $('gc-' + k).value; });
    clearTimeout(saveTimer);
    saveTimer = setTimeout(writeDraft, 300);
  }
  // a reload or tab close right after typing must not lose the pending save
  const flush = () => { if (saveTimer) { clearTimeout(saveTimer); writeDraft(); } };
  addEventListener('pagehide', flush);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') flush(); });

  // ----- mode -----
  function setMode(mode) {
    state.mode = mode;
    document.querySelectorAll('[data-gc-mode]').forEach(b => { const on = b.dataset.gcMode === mode; b.classList.toggle('active', on); b.setAttribute('aria-selected', on); });
    $('gc-pane-grades').classList.toggle('hidden', mode !== 'grades');
    $('gc-pane-gpa').classList.toggle('hidden', mode !== 'gpa');
    $('gc-export-note').textContent = `يُصدَّر الحساب الظاهر حاليًا: ${mode === 'grades' ? 'الدرجات والنسبة المئوية' : 'المعدل الفصلي والتراكمي'}.`;
    $('gc-title').placeholder = mode === 'grades' ? 'كشف الدرجات والنسبة المئوية' : `كشف المعدل الفصلي والتراكمي (من ${state.gpa.scale})`;
  }
  document.querySelectorAll('[data-gc-mode]').forEach(b => b.onclick = () => { setMode(b.dataset.gcMode); persist(); });

  // the half dial on the result board: f is 0..1
  const arc = (id, f) => { const el = $(id); if (el) el.style.strokeDashoffset = String(100 - Math.max(0, Math.min(1, f || 0)) * 100); };
  // ===================== grades =====================
  const subjectsEl = $('gc-subjects');
  function renderSubjects() {
    subjectsEl.innerHTML = state.grades.subjects.map((s, i) => {
      const split = s.parts.length > 1;
      const one = s.parts[0];
      const parts = split ? `<div class="gc-parts">${s.parts.map((p, j) => `
          <div class="gc-part" data-p="${j}">
            <input type="text" data-f="label" value="${esc(p.label)}" placeholder="الجزء ${j + 1}" maxlength="60" aria-label="اسم الجزء">
            <input type="text" inputmode="decimal" data-f="earned" value="${esc(p.earned)}" placeholder="المكتسبة" aria-label="الدرجة المكتسبة في ${esc(p.label || 'الجزء')}">
            <span class="gc-of">من</span>
            <input type="text" inputmode="decimal" data-f="max" value="${esc(p.max)}" placeholder="العظمى" aria-label="الدرجة العظمى">
            <button type="button" class="icon-x" data-act="del-part" aria-label="حذف الجزء" ${s.parts.length < 2 ? 'disabled' : ''}>×</button>
          </div>`).join('')}
          <button type="button" class="linkish" data-act="add-part" ${s.parts.length >= 8 ? 'disabled' : ''}>+ جزء آخر</button>
        </div>` : '';
      return `<li class="gc-row ${split ? 'split' : ''}" data-i="${i}">
        <div class="gc-line">
          <span class="gc-n">${i + 1}</span>
          <input type="text" data-f="name" value="${esc(s.name)}" placeholder="اسم المادة" maxlength="120" aria-label="اسم المادة ${i + 1}">
          ${split ? '<output class="gc-out gc-sum" data-o="sum"></output><output class="gc-out gc-sum" data-o="summax"></output>'
            : `<input type="text" inputmode="decimal" data-p="0" data-f="earned" value="${esc(one.earned)}" placeholder="المكتسبة" aria-label="الدرجة المكتسبة">
               <input type="text" inputmode="decimal" data-p="0" data-f="max" value="${esc(one.max)}" placeholder="العظمى" aria-label="الدرجة العظمى">`}
          <span class="gc-pctw"><output class="gc-out gc-pct" data-o="pct">—</output><i class="gc-pbar" aria-hidden="true"><b data-o="pbar"></b></i></span>
          <span class="gc-badge" data-o="grade"></span>
          <span class="gc-acts">
            <button type="button" class="btn secondary sm" data-act="split" aria-pressed="${split}" title="${split ? 'دمج في درجة واحدة' : 'توزيع الدرجة على أعمال السنة والاختبارات'}">${split ? 'درجة واحدة' : 'توزيع'}</button>
            <button type="button" class="icon-x" data-act="del" aria-label="حذف المادة">×</button>
          </span>
        </div>
        ${parts}
        <p class="gc-err" data-o="err"></p>
      </li>`;
    }).join('');
    computeGrades();
  }
  function computeGrades() {
    const res = C.calcGrades(state.grades);
    res.subjects.forEach((r, i) => {
      const li = subjectsEl.querySelector(`.gc-row[data-i="${i}"]`);
      if (!li) return;
      const o = n => li.querySelector(`[data-o="${n}"]`);
      o('pct').textContent = r.complete ? `${fmt(r.percent)}%` : '—';
      o('pbar').style.width = r.complete ? `${Math.max(0, Math.min(100, r.percent))}%` : '0';
      o('pbar').className = r.complete ? (r.passed ? 'g-' + r.letter.replace('+', 'p') : 'fail') : '';
      const badge = o('grade');
      badge.textContent = r.complete ? r.grade : '';
      badge.className = 'gc-badge' + (r.complete ? (r.passed ? ' pass g-' + r.letter.replace('+', 'p') : ' fail') : '');
      if (o('sum')) { o('sum').textContent = r.complete ? fmt(r.earned) : '—'; o('summax').textContent = `من ${fmt(r.max || null)}`; }
      o('err').textContent = r.errors.length ? r.errors[0].message : '';
      li.classList.toggle('bad', !!r.errors.length);
      li.querySelectorAll('input[data-f=earned],input[data-f=max]').forEach(inp => {
        const p = +(inp.dataset.p ?? inp.closest('[data-p]')?.dataset.p ?? 0);
        inp.classList.toggle('invalid', r.errors.some(e => e.part === p));
      });
    });
    const s = res.summary;
    $('gc-g-percent').textContent = s.percent === null ? '—' : fmt(s.percent);
    $('gc-g-grade').textContent = s.percent === null ? 'أدخل الدرجات' : `${s.grade}`;
    $('gc-g-grade').className = 'gc-standing' + (s.percent === null ? '' : s.percent >= s.pass_mark ? ' pass' : ' fail');
    $('gc-g-bar').style.width = `${Math.max(0, Math.min(100, s.percent || 0))}%`;
    $('gc-g-passline').style.insetInlineStart = `${s.pass_mark}%`;
    arc('gc-g-arc', s.percent === null ? 0 : s.percent / 100);
    const pa = Math.PI * (1 - Math.max(0, Math.min(100, s.pass_mark)) / 100), tk = $('gc-g-tick');
    tk.setAttribute('x1', 100 + 66 * Math.cos(pa)); tk.setAttribute('y1', 108 - 66 * Math.sin(pa));
    tk.setAttribute('x2', 100 + 94 * Math.cos(pa)); tk.setAttribute('y2', 108 - 94 * Math.sin(pa));
    $('gc-g-total').textContent = s.max ? `${fmt(s.earned)} من ${fmt(s.max)}` : '—';
    $('gc-g-count').textContent = `${s.count} من ${s.rows}`;
    $('gc-g-pf').textContent = s.count ? `${s.passed} / ${s.failed}` : '—';
    $('gc-g-best').textContent = s.best || '—';
    $('gc-g-problems').innerHTML = res.problems.map(p => `<p>${esc(p)}</p>`).join('');
  }
  subjectsEl.addEventListener('input', e => {
    const el = e.target.closest('[data-f]');
    if (!el) return;
    const s = state.grades.subjects[+el.closest('.gc-row').dataset.i];
    if (el.dataset.f === 'name') s.name = el.value;
    else s.parts[+(el.dataset.p ?? el.closest('[data-p]').dataset.p)][el.dataset.f] = el.value;
    computeGrades();
    persist();
  });
  subjectsEl.addEventListener('click', e => {
    const b = e.target.closest('[data-act]');
    if (!b) return;
    const i = +b.closest('.gc-row').dataset.i, s = state.grades.subjects[i];
    if (b.dataset.act === 'del') {
      state.grades.subjects.splice(i, 1);
      if (!state.grades.subjects.length) state.grades.subjects.push(blankSubject());
    } else if (b.dataset.act === 'split') {
      if (s.parts.length > 1) {  // merge back into a single mark: keep the totals
        const r = C.calcGrades({subjects: [s]}).subjects[0];
        s.parts = [{label: '', earned: r.complete ? String(r.earned) : '', max: r.max ? String(r.max) : '100'}];
      } else {
        const one = s.parts[0];
        s.parts = one.earned === '' ? splitSubject().parts : [{label: 'الدرجة', earned: one.earned, max: one.max}, {label: 'الاختبار النهائي', earned: '', max: ''}];
      }
    } else if (b.dataset.act === 'add-part') s.parts.push({label: '', earned: '', max: ''});
    else if (b.dataset.act === 'del-part') s.parts.splice(+b.closest('[data-p]').dataset.p, 1);
    renderSubjects();
    persist();
    if (b.dataset.act === 'add-part') subjectsEl.querySelector(`.gc-row[data-i="${i}"] .gc-part:last-of-type [data-f=label]`)?.focus();
  });
  function addSubject(split) {
    if (state.grades.subjects.length >= 60) return;
    state.grades.subjects.push(split ? splitSubject() : blankSubject());
    renderSubjects();
    persist();
    subjectsEl.querySelector('.gc-row:last-child [data-f=name]')?.focus();
  }
  $('gc-add-subject').onclick = () => addSubject(false);
  $('gc-add-split').onclick = () => addSubject(true);
  $('gc-clear-grades').onclick = () => {
    if (!confirm('مسح كل المواد والدرجات؟')) return;
    state.grades.subjects = [blankSubject(), blankSubject(), blankSubject()];
    renderSubjects();
    persist();
  };
  $('gc-pass').addEventListener('input', () => { state.grades.pass_mark = $('gc-pass').value; computeGrades(); persist(); });

  // ===================== GPA =====================
  const coursesEl = $('gc-courses');
  function letterOptions(scale, current) {
    return '<option value="">التقدير</option>' + C.LETTERS.map(([code, , name, p5, p4]) =>
      `<option value="${code}" ${code === current ? 'selected' : ''}>${code} — ${name} (${(scale === '4' ? p4 : p5).toFixed(2)})</option>`).join('');
  }
  function renderCourses() {
    coursesEl.innerHTML = state.gpa.courses.map((c, i) => `<li class="gc-row" data-i="${i}">
      <div class="gc-line">
        <span class="gc-n">${i + 1}</span>
        <input type="text" data-f="name" value="${esc(c.name)}" placeholder="اسم المقرر" maxlength="120" aria-label="اسم المقرر ${i + 1}">
        <input type="text" inputmode="numeric" data-f="hours" value="${esc(c.hours)}" placeholder="الساعات" aria-label="الساعات المعتمدة">
        <input type="text" inputmode="decimal" data-f="percent" value="${esc(c.percent)}" placeholder="اختياري" aria-label="الدرجة من 100 (اختياري)">
        <select data-f="letter" aria-label="التقدير">${letterOptions(state.gpa.scale, c.letter)}</select>
        <output class="gc-out gc-pts" data-o="pts">—</output>
        <span class="gc-acts"><button type="button" class="icon-x" data-act="del" aria-label="حذف المقرر">×</button></span>
      </div>
      <p class="gc-err" data-o="err"></p>
    </li>`).join('');
    computeGpa();
  }
  function computeGpa() {
    const res = C.calcGpa(state.gpa);
    res.courses.forEach((r, i) => {
      const li = coursesEl.querySelector(`.gc-row[data-i="${i}"]`);
      if (!li) return;
      const sel = li.querySelector('[data-f=letter]');
      const fromPercent = state.gpa.courses[i].percent.trim() !== '' && !r.error;
      sel.disabled = fromPercent;
      if (fromPercent) sel.value = r.letter;
      else if (sel.value !== state.gpa.courses[i].letter) sel.value = state.gpa.courses[i].letter;
      sel.title = fromPercent ? 'التقدير محسوب من الدرجة' : '';
      li.querySelector('[data-o=pts]').innerHTML = r.counted ? `<b>${r.points.toFixed(2)}</b><small>× ${fmt(r.hours)} = ${fmt(r.quality)}</small>` : '—';
      li.querySelector('[data-o=err]').textContent = r.error;
      li.classList.toggle('bad', !!r.error);
      li.classList.toggle('fail', r.letter === 'F' && r.counted);
    });
    const s = res.summary;
    $('gc-a-cum').textContent = gpa(s.cumulative_gpa);
    $('gc-a-scale').textContent = `/ ${s.scale}`;
    $('gc-a-cum-standing').textContent = s.cumulative_gpa === null ? 'أدخل المقررات' : s.cumulative_standing;
    $('gc-a-cum-standing').className = 'gc-standing' + (s.cumulative_gpa === null ? '' : s.cumulative_standing === 'دون الحد الأدنى' ? ' fail' : ' pass');
    $('gc-a-bar').style.width = `${s.cumulative_gpa === null ? 0 : s.cumulative_gpa / s.scale * 100}%`;
    arc('gc-a-arc', s.cumulative_gpa === null ? 0 : s.cumulative_gpa / s.scale);
    $('gc-a-sem').textContent = s.semester_gpa === null ? '—' : `${gpa(s.semester_gpa)} (${s.semester_standing})`;
    $('gc-a-hours').textContent = fmt(s.hours);
    $('gc-a-earned').textContent = fmt(s.earned_hours);
    $('gc-a-total-earned').textContent = fmt(s.total_earned_hours);
    $('gc-a-qp').textContent = fmt(s.quality_points);
    $('gc-a-total').textContent = fmt(s.total_hours);
    $('gc-a-problems').innerHTML = res.problems.map(p => `<p>${esc(p)}</p>`).join('');
  }
  coursesEl.addEventListener('input', e => {
    const el = e.target.closest('[data-f]');
    if (!el || el.tagName === 'SELECT') return;
    state.gpa.courses[+el.closest('.gc-row').dataset.i][el.dataset.f] = el.value;
    computeGpa();
    persist();
  });
  coursesEl.addEventListener('change', e => {
    const el = e.target.closest('select[data-f=letter]');
    if (!el) return;
    state.gpa.courses[+el.closest('.gc-row').dataset.i].letter = el.value;
    computeGpa();
    persist();
  });
  coursesEl.addEventListener('click', e => {
    const b = e.target.closest('[data-act=del]');
    if (!b) return;
    state.gpa.courses.splice(+b.closest('.gc-row').dataset.i, 1);
    if (!state.gpa.courses.length) state.gpa.courses.push(blankCourse());
    renderCourses();
    persist();
  });
  $('gc-add-course').onclick = () => {
    if (state.gpa.courses.length >= 60) return;
    state.gpa.courses.push(blankCourse());
    renderCourses();
    persist();
    coursesEl.querySelector('.gc-row:last-child [data-f=name]')?.focus();
  };
  $('gc-clear-gpa').onclick = () => {
    if (!confirm('مسح كل المقررات والمعدل السابق؟')) return;
    Object.assign(state.gpa, {prev_gpa: '', prev_hours: '', courses: [blankCourse(), blankCourse(), blankCourse(), blankCourse()]});
    $('gc-prev-gpa').value = $('gc-prev-hours').value = '';
    renderCourses();
    persist();
  };
  function setScale(v) {
    state.gpa.scale = v;
    document.querySelectorAll('[data-gc-scale]').forEach(b => { const on = b.dataset.gcScale === v; b.classList.toggle('active', on); b.setAttribute('aria-checked', on); });
    $('gc-prev-gpa').placeholder = v === '4' ? 'مثال: 3.40' : 'مثال: 4.25';
    $('gc-title').placeholder = state.mode === 'grades' ? 'كشف الدرجات والنسبة المئوية' : `كشف المعدل الفصلي والتراكمي (من ${v})`;
  }
  document.querySelectorAll('[data-gc-scale]').forEach(b => b.onclick = () => { setScale(b.dataset.gcScale); renderCourses(); persist(); });
  ['prev_gpa', 'prev_hours'].forEach(k => $('gc-' + k.replace('_', '-')).addEventListener('input', e => { state.gpa[k] = e.target.value; computeGpa(); persist(); }));

  // ===================== apply a whole state =====================
  function apply(s) {
    state = sanitize(s);
    $('gc-pass').value = state.grades.pass_mark;
    $('gc-prev-gpa').value = state.gpa.prev_gpa;
    $('gc-prev-hours').value = state.gpa.prev_hours;
    HEADER.forEach(k => { if (state.header[k] !== undefined && state.header[k] !== '') $('gc-' + k).value = state.header[k]; });
    setScale(state.gpa.scale);
    setMode(state.mode);
    renderSubjects();
    renderCourses();
  }
  HEADER.forEach(k => $('gc-' + k).addEventListener('input', persist));

  // ===================== saved in the account =====================
  let saved = [];
  async function loadSaved() {
    if (!SIGNED_IN) return;
    try {
      const res = await fetch(`/profile/tool-data/${TOOL}`);
      const body = await res.json();
      saved = Array.isArray(body?.data?.items) ? body.data.items : [];
    } catch (_) { saved = []; }
    renderSaved();
  }
  function renderSaved(select) {
    const list = $('gc-saved-list');
    list.innerHTML = '<option value="">— اختر حسابًا محفوظًا —</option>' + saved.map(x =>
      `<option value="${esc(x.id)}">${esc(x.name)} · ${x.mode === 'gpa' ? 'معدل' : 'درجات'} · ${esc((x.saved_at || '').slice(0, 10))}</option>`).join('');
    if (select) list.value = select;
    syncSavedButtons();
  }
  function syncSavedButtons() { $('gc-open').disabled = $('gc-delete').disabled = !$('gc-saved-list').value; }
  async function putSaved(msg) {
    const res = await fetch(`/profile/tool-data/${TOOL}`, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({data: {items: saved}})});
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || 'تعذر الحفظ في الحساب');
    $('gc-autosave').textContent = msg;
  }
  if (SIGNED_IN) {
    const ask = (text, opts) => window.platformConfirm ? window.platformConfirm(text, opts) : Promise.resolve(confirm(text));
    $('gc-saved-list').onchange = syncSavedButtons;
    $('gc-save').onclick = async () => {
      persist(); flush();
      const name = $('gc-save-name').value.trim() || $('gc-student').value.trim() ||
        `${state.mode === 'gpa' ? 'حساب المعدل' : 'حساب الدرجات'} ${new Date().toLocaleDateString('en-CA')}`;
      const existing = saved.find(x => x.name === name);
      if (existing && !await ask(`يوجد حساب محفوظ بالاسم «${name}»، وسيُستبدل بالحساب الحالي.`, {title: 'استبدال الحساب المحفوظ؟', ok: 'استبدال'})) return;
      const item = {id: existing?.id || Date.now().toString(36), name, mode: state.mode, saved_at: new Date().toISOString(), state: JSON.parse(JSON.stringify(state))};
      const before = saved;
      saved = [item, ...saved.filter(x => x !== existing)].slice(0, 30);
      try { await putSaved(`حُفظ «${name}» في حسابك`); renderSaved(item.id); $('gc-save-name').value = ''; }
      catch (err) { saved = before; alert(err.message); }
    };
    $('gc-open').onclick = () => {
      const item = saved.find(x => x.id === $('gc-saved-list').value);
      if (!item) return;
      apply(item.state);
      persist(); flush();
      $('gc-autosave').textContent = `فُتح «${item.name}»`;
    };
    $('gc-delete').onclick = async () => {
      const item = saved.find(x => x.id === $('gc-saved-list').value);
      if (!item || !await ask(`سيُحذف «${item.name}» من حسابك نهائيًا.`, {title: 'حذف الحساب المحفوظ؟', ok: 'حذف', danger: true})) return;
      const before = saved;
      saved = saved.filter(x => x !== item);
      try { await putSaved(`حُذف «${item.name}»`); renderSaved(); } catch (err) { saved = before; alert(err.message); }
    };
  }

  // ===================== logo & export =====================
  $('gc-logo-btn').onclick = () => $('gc-logo').click();
  $('gc-logo').onchange = () => {
    const f = $('gc-logo').files[0];
    if (!f) return;
    if (f.size > 5 * 1048576) return alert('حجم الشعار يجب ألا يتجاوز 5 ميجابايت');
    const r = new FileReader();
    r.onload = () => setLogo(r.result);
    r.readAsDataURL(f);
  };
  $('gc-logo-clear').onclick = () => { $('gc-logo').value = ''; setLogo(null); };
  function setLogo(v) {
    logo = v;
    if (v) $('gc-logo-preview').src = v;
    $('gc-logo-preview').classList.toggle('hidden', !v);
    $('gc-logo-clear').classList.toggle('hidden', !v);
  }
  document.addEventListener('profile:logo', e => { if (!logo) setLogo(e.detail); });

  function busy(btn, on, text) {
    btn.disabled = on;
    if (on) { btn.dataset.html = btn.innerHTML; btn.innerHTML = `<span class="spinner"></span> ${text}`; }
    else if (btn.dataset.html) btn.innerHTML = btn.dataset.html;
  }
  function exportBody() {
    const header = Object.fromEntries(HEADER.map(k => [k, $('gc-' + k).value.trim()]));
    return {mode: state.mode, grades: state.grades, gpa: state.gpa, header, logo,
      title: header.student || header.title || (state.mode === 'gpa' ? 'المعدل' : 'الدرجات')};
  }
  // quick preview before downloading (workflow.js); this tool keeps its own saved calculations, so no draft
  (window.WORK_TOOLS = window.WORK_TOOLS || []).push({id: TOOL, draft: false, collect: exportBody, formats: ['pdf', 'xlsx']});
  document.querySelectorAll('[data-gc-export]').forEach(btn => btn.onclick = async () => {
    const fmtName = btn.dataset.gcExport;
    $('gc-error').innerHTML = '';
    persist();
    const payload = exportBody();
    busy(btn, true, 'جارٍ التجهيز...');
    try {
      const res = await fetch(`/tools/${TOOL}/export/${fmtName}`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)});
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || 'تعذر تجهيز الملف');
      const blob = await res.blob();
      const name = (res.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/)?.[1] || `report.${fmtName}`;
      const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(blob), download: name});
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    } catch (err) { $('gc-error').innerHTML = `<div class="alert error">${esc(err.message)}</div>`; }
    finally { busy(btn, false); }
  });

  load();
  apply(state);
  window.onToolOpen(TOOL, loadSaved);  // read from the account once the tool is opened
})();
