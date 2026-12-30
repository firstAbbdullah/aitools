(() => {
  const TOOL = 'study_planner';
  const KEY = 'sp-data-v1', HKEY = 'sp-header-v1';
  const P = window.PlannerCore;
  const $ = id => document.getElementById(id);
  if (!P || !$('sp-root')) return;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const SIGNED_IN = $('sp-root').dataset.signedIn === '1';
  const MAX = 300;
  const read = (k, d) => { try { return JSON.parse(localStorage.getItem(k) || 'null') ?? d; } catch (_) { return d; } };
  const write = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (_) { /* storage full or off */ } };
  const newId = p => p + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
  const prio = v => (P.PRIORITY[v] ? v : 'normal');

  function clean(d) {
    const str = (v, n) => String(v ?? '').replace(/\s+/g, ' ').trim().slice(0, n);
    const exams = (Array.isArray(d?.exams) ? d.exams : []).filter(e => e && P.valid(e.date) && (e.subject || e.title)).slice(0, MAX)
      .map(e => ({id: str(e.id, 40) || newId('x'), subject: str(e.subject, 80), title: str(e.title, 160), date: e.date,
        time: /^([01]\d|2[0-3]):[0-5]\d$/.test(e.time || '') ? e.time : '', place: str(e.place, 60), kind: str(e.kind, 30), priority: prio(e.priority)}));
    const tasks = (Array.isArray(d?.tasks) ? d.tasks : []).filter(t => t && str(t.title, 160)).slice(0, MAX)
      .map(t => ({id: str(t.id, 40) || newId('t'), title: str(t.title, 160), subject: str(t.subject, 80), due: P.valid(t.due) ? t.due : '',
        priority: prio(t.priority), done: t.done === true}));
    return {exams, tasks, saved_at: +d?.saved_at || 0};
  }
  let data = clean(read(KEY, {}));
  const view = {showPast: false, status: 'all', subject: '', order: 'due', ...read('sp-view-v1', {})};
  let logo = null, lastDeleted = null, undoTimer = null;

  // ===================== saving: browser + account =====================
  let pushTimer = null, accountReady = false;
  function save() {
    data.saved_at = Date.now();
    write(KEY, data);
    pushAccount();
  }
  function pushAccount() {
    if (!SIGNED_IN || !accountReady) return;
    clearTimeout(pushTimer);
    $('sp-sync').textContent = 'جارٍ الحفظ...';
    pushTimer = setTimeout(async () => {
      try {
        const res = await fetch(`/profile/tool-data/${TOOL}`, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({data})});
        $('sp-sync').textContent = res.ok ? 'محفوظ في حسابك' : ((await res.json().catch(() => ({}))).detail || 'تعذر الحفظ في حسابك؛ عملك محفوظ في هذا المتصفح.');
      } catch (_) { $('sp-sync').textContent = 'تعذر الحفظ في حسابك؛ عملك محفوظ في هذا المتصفح.'; }
    }, 500);
  }
  async function loadAccount() {
    if (!SIGNED_IN) { $('sp-sync').textContent = data.saved_at ? 'محفوظ في هذا المتصفح' : ''; return; }
    try {
      const res = await fetch(`/profile/tool-data/${TOOL}`);
      if (!res.ok) throw new Error();
      const remote = (await res.json())?.data;
      accountReady = true;
      // the newer copy wins: work done on another device replaces an older copy here, and vice versa
      if (remote && (+remote.saved_at || 0) > data.saved_at) { data = clean(remote); write(KEY, data); render(); $('sp-sync').textContent = 'محفوظ في حسابك'; }
      else if (data.exams.length || data.tasks.length) pushAccount();
      else $('sp-sync').textContent = 'محفوظ في حسابك';
    } catch (_) { $('sp-sync').textContent = 'تعذر الوصول إلى حسابك؛ عملك محفوظ في هذا المتصفح.'; }
  }
  addEventListener('storage', e => { if (e.key === KEY) { data = clean(read(KEY, {})); render(); } });

  // ===================== rendering =====================
  const today = () => P.localToday();
  const ltr = s => `\u2066${s}\u2069`;  // keep 2026-12-13 in order inside Arabic text
  const PRIO_CLASS = {high: 'p-high', medium: 'p-medium', normal: 'p-normal'};
  const prioBadge = p => `<span class="sp-prio ${PRIO_CLASS[p]}">${P.PRIORITY[p]}</span>`;
  const relClass = (days, done, kind) => (done ? 'done' : days === null ? 'none' : days < 0 ? (kind === 'exam' ? 'past' : 'late') : days <= P.SOON ? 'soon' : days <= P.NEAR ? 'near' : 'later');

  const MONTHS = ['يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر'];
  function render() {
    const t = today();
    const exams = P.orderExams(data.exams, t), tasks = P.orderTasks(data.tasks, t, view.order), s = P.summarize(exams, tasks);
    // counters
    $('sp-c-upcoming').textContent = s.exams_upcoming;
    $('sp-c-week').textContent = s.exams_week;
    $('sp-c-open').textContent = s.tasks_open;
    $('sp-c-overdue').textContent = s.tasks_overdue;
    $('sp-c-overdue').parentElement.classList.toggle('on', s.tasks_overdue > 0);
    $('sp-c-done').textContent = s.tasks_done;
    const n = s.next_exam;
    $('sp-next').className = `sp-next ${n ? 'st-' + n.state : ''}`;
    $('sp-next-title').textContent = n ? `${n.subject || n.title}${n.subject && n.title ? ' — ' + n.title : ''}` : 'لا اختبارات قادمة';
    $('sp-next-when').textContent = n ? `${n.day} ${ltr(n.date)}${n.time ? ' · ' + ltr(n.time) : ''}${n.place ? ' · ' + n.place : ''}` : 'أضف اختبارًا ليظهر هنا';
    $('sp-next-d').textContent = n ? String(+n.date.slice(8)) : '—';
    $('sp-next-m').textContent = n ? `${n.day} · ${MONTHS[+n.date.slice(5, 7) - 1]}` : '';
    $('sp-next-cd').textContent = n ? n.rel : '';
    // agenda
    const ag = P.agenda(exams, tasks, t), byDate = new Map(ag.map(d => [d.date, d]));
    // every one of the 14 days, the empty ones too, so the strip reads like a calendar
    const t0 = Date.UTC(+t.slice(0, 4), +t.slice(5, 7) - 1, +t.slice(8, 10));
    const all = Array.from({length: 14}, (_, i) => {
      const date = new Date(t0 + i * 86400000).toISOString().slice(0, 10);
      return byDate.get(date) || {date, day: P.weekday(date), days: i, items: []};
    });
    $('sp-agenda').innerHTML = all.map(d => `<li class="sp-ag-day ${d.days === 0 ? 'today' : d.days <= P.SOON ? 'soon' : ''}${d.items.length ? '' : ' empty'}${/الجمعة|السبت/.test(d.day) ? ' wkend' : ''}">
      <div class="sp-ag-date"><b>${+d.date.slice(8)}</b><small>${d.days === 0 ? 'اليوم' : d.days === 1 ? 'غدًا' : esc(d.day)}</small></div>
      <ul>${d.items.map(i => i.type === 'exam'
        ? `<li class="ex"><span class="sp-dot"></span>اختبار ${esc(i.subject || i.title)}${i.time ? ` <small>${esc(i.time)}</small>` : ''}</li>`
        : `<li class="tk"><span class="sp-dot"></span>${esc(i.title)}</li>`).join('')}</ul></li>`).join('');
    $('sp-agenda-empty').classList.toggle('hidden', ag.length > 0);
    // exams
    const shown = exams.filter(e => view.showPast || e.days >= 0), pastCount = exams.length - exams.filter(e => e.days >= 0).length;
    $('sp-exams-count').textContent = s.exams_upcoming;
    $('sp-show-past').checked = view.showPast;
    $('sp-show-past').parentElement.querySelector('input').nextSibling.textContent = ` إظهار المنتهية${pastCount ? ` (${pastCount})` : ''}`;
    $('sp-exam-list').innerHTML = shown.map(e => `<li class="sp-item exam st-${e.state}${editing.exam === e.id ? ' editing' : ''}" data-id="${esc(e.id)}">
      <div class="sp-when ${relClass(e.days, false, 'exam')}"><b>${+String(e.date).slice(8) || '—'}</b><small>${esc(e.day)}</small><em>${esc(e.rel)}</em></div>
      <div class="sp-body">
        <div class="sp-line1"><b class="sp-subj">${esc(e.subject || e.title)}</b>${e.subject && e.title ? `<span class="sp-title">${esc(e.title)}</span>` : ''}</div>
        <div class="sp-meta"><bdi dir="ltr">${esc(e.date)}</bdi><span class="sp-hijri">${esc(P.hijri(e.date))}</span>${e.time ? `<span>الساعة <bdi dir="ltr">${esc(e.time)}</bdi></span>` : ''}
          ${e.place ? `<span>${esc(e.place)}</span>` : ''}${e.kind ? `<span class="sp-kind">${esc(e.kind)}</span>` : ''}${prioBadge(e.priority)}</div>
      </div>
      <div class="sp-acts"><button type="button" class="btn secondary sm" data-edit="exam">تعديل</button><button type="button" class="icon-x" data-del="exam" aria-label="حذف اختبار ${esc(e.subject || e.title)}">×</button></div></li>`).join('');
    $('sp-exam-empty').textContent = exams.length ? 'كل الاختبارات منتهية. فعّل «إظهار المنتهية» لعرضها.' : 'لا اختبارات بعد. أضف المادة والتاريخ على الأقل.';
    $('sp-exam-empty').classList.toggle('hidden', shown.length > 0);
    // tasks
    const subjects = [...new Set([...data.exams.map(e => e.subject), ...data.tasks.map(x => x.subject)].filter(Boolean))].sort((a, b) => a.localeCompare(b, 'ar'));
    $('sp-subjects').innerHTML = subjects.map(x => `<option value="${esc(x)}"></option>`).join('');
    const taskSubjects = [...new Set(data.tasks.map(x => x.subject).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'ar'));
    if (view.subject && !taskSubjects.includes(view.subject)) view.subject = '';
    $('sp-filter-subject').innerHTML = '<option value="">كل المواد</option>' + taskSubjects.map(x => `<option${x === view.subject ? ' selected' : ''}>${esc(x)}</option>`).join('');
    document.querySelectorAll('[data-sp-status]').forEach(b => { const on = b.dataset.spStatus === view.status; b.classList.toggle('active', on); b.setAttribute('aria-selected', on); });
    document.querySelectorAll('[data-sp-order]').forEach(b => { const on = b.dataset.spOrder === view.order; b.classList.toggle('active', on); b.setAttribute('aria-selected', on); });
    const list = tasks.filter(x => (view.status === 'all' || (view.status === 'done') === x.done) && (!view.subject || x.subject === view.subject));
    $('sp-tasks-count').textContent = s.tasks_open;
    $('sp-remaining').textContent = tasks.length ? `المتبقية ${s.tasks_open} من ${tasks.length}${list.length !== tasks.length ? ` · المعروض ${list.length}` : ''}` : '';
    $('sp-task-list').innerHTML = list.map(x => `<li class="sp-item task ${x.done ? 'done' : ''}${x.overdue ? ' late' : ''}${editing.task === x.id ? ' editing' : ''}" data-id="${esc(x.id)}">
      <label class="sp-check"><input type="checkbox" data-toggle ${x.done ? 'checked' : ''} aria-label="${x.done ? 'إرجاع إلى قيد التنفيذ' : 'تعليم كمكتملة'}: ${esc(x.title)}"></label>
      <div class="sp-body">
        <div class="sp-line1"><b class="sp-task-title">${esc(x.title)}</b></div>
        <div class="sp-meta">${x.subject ? `<span class="sp-kind">${esc(x.subject)}</span>` : ''}${x.due ? `<span>${esc(x.day)} <bdi dir="ltr">${esc(x.due)}</bdi></span>` : '<span>بلا تاريخ</span>'}
          <span class="sp-rel ${relClass(x.days, x.done, 'task')}">${esc(x.rel)}</span>${prioBadge(x.priority)}</div>
      </div>
      <div class="sp-acts"><button type="button" class="btn secondary sm" data-edit="task">تعديل</button><button type="button" class="icon-x" data-del="task" aria-label="حذف مهمة ${esc(x.title)}">×</button></div></li>`).join('');
    $('sp-task-empty').textContent = tasks.length ? 'لا مهام تطابق التصفية الحالية.' : 'لا مهام بعد.';
    $('sp-task-empty').classList.toggle('hidden', list.length > 0);
    write('sp-view-v1', view);
  }

  // ===================== forms: add & edit =====================
  const editing = {exam: null, task: null};
  const forms = {exam: $('sp-exam-form'), task: $('sp-task-form')};
  const listOf = kind => (kind === 'exam' ? data.exams : data.tasks);
  function dayHint(form) {
    form.querySelectorAll('[data-day-for]').forEach(el => {
      const v = form.elements[el.dataset.dayFor].value;
      el.textContent = P.valid(v) ? `${P.weekday(v)} · ${P.hijri(v)}` : '';
    });
  }
  function setEditing(kind, id) {
    editing[kind] = id;
    const form = forms[kind], btn = form.querySelector('[type=submit]');
    btn.textContent = id ? btn.dataset.labelEdit : btn.dataset.labelAdd;
    form.querySelector('[data-cancel]').classList.toggle('hidden', !id);
    form.classList.toggle('editing', !!id);
    form.querySelector('[data-err]').textContent = '';
    if (!id) { form.reset(); dayHint(form); }
    render();
  }
  function fill(kind, item) {
    const f = forms[kind].elements;
    Object.keys(item).forEach(k => { if (f[k]) f[k].value = k === 'done' ? (item.done ? '1' : '') : item[k]; });
    dayHint(forms[kind]);
  }
  function readForm(kind) {
    const f = forms[kind].elements, v = k => (f[k].value || '').replace(/\s+/g, ' ').trim();
    if (kind === 'exam') {
      if (!v('subject') && !v('title')) return {error: 'اكتب اسم المادة أو عنوان الاختبار.', field: 'subject'};
      if (!P.valid(v('date'))) return {error: 'اختر تاريخ الاختبار.', field: 'date'};
      return {item: {subject: v('subject'), title: v('title'), date: v('date'), time: v('time'), place: v('place'), kind: v('kind'), priority: prio(v('priority'))}};
    }
    if (!v('title')) return {error: 'اكتب عنوان المهمة.', field: 'title'};
    if (v('due') && !P.valid(v('due'))) return {error: 'تاريخ الاستحقاق غير صحيح.', field: 'due'};
    return {item: {title: v('title'), subject: v('subject'), due: v('due'), priority: prio(v('priority')), done: f.done.value === '1'}};
  }
  Object.entries(forms).forEach(([kind, form]) => {
    form.addEventListener('input', e => { if (e.target.type === 'date') dayHint(form); form.querySelector('[data-err]').textContent = ''; });
    form.querySelector('[data-cancel]').onclick = () => setEditing(kind, null);
    form.addEventListener('submit', e => {
      e.preventDefault();
      const r = readForm(kind);
      if (r.error) { form.querySelector('[data-err]').textContent = r.error; form.elements[r.field].focus(); return; }
      const list = listOf(kind);
      if (editing[kind]) {
        const i = list.findIndex(x => x.id === editing[kind]);
        if (i >= 0) list[i] = {...list[i], ...r.item};
        save(); setEditing(kind, null);
        announce(kind === 'exam' ? 'حُفظ تعديل الاختبار.' : 'حُفظ تعديل المهمة.');
      } else {
        if (list.length >= MAX) { form.querySelector('[data-err]').textContent = `الحد الأقصى ${MAX} عنصر؛ احذف بعض القديم أولًا.`; return; }
        list.push({id: newId(kind === 'exam' ? 'x' : 't'), ...r.item});
        save();
        const keep = kind === 'exam' ? {} : {subject: form.elements.subject.value, priority: form.elements.priority.value};
        form.reset();
        Object.entries(keep).forEach(([k, val]) => { form.elements[k].value = val; });  // quick entry of several tasks for one subject
        dayHint(form); render();
        form.elements[kind === 'exam' ? 'subject' : 'title'].focus();
        announce(kind === 'exam' ? 'أُضيف الاختبار.' : 'أُضيفت المهمة.');
      }
    });
  });
  function announce(msg) { $('sp-undo-text').textContent = msg; $('sp-undo-btn').classList.add('hidden'); $('sp-undo').classList.remove('hidden'); clearTimeout(undoTimer); undoTimer = setTimeout(() => $('sp-undo').classList.add('hidden'), 3000); }

  // ===================== list actions =====================
  function onListClick(kind) {
    return e => {
      const li = e.target.closest('.sp-item');
      if (!li) return;
      const id = li.dataset.id, list = listOf(kind), item = list.find(x => x.id === id);
      if (!item) return;
      if (e.target.closest('[data-edit]')) {
        setEditing(kind, id); fill(kind, item);
        forms[kind].scrollIntoView({block: 'nearest', behavior: 'smooth'});
        forms[kind].elements[kind === 'exam' ? 'subject' : 'title'].focus();
      } else if (e.target.closest('[data-del]')) {
        const at = list.indexOf(item);
        list.splice(at, 1);
        if (editing[kind] === id) setEditing(kind, null);
        lastDeleted = {kind, item, at};
        save(); render();
        $('sp-undo-text').textContent = `حُذف «${kind === 'exam' ? (item.subject || item.title) : item.title}».`;
        $('sp-undo-btn').classList.remove('hidden');
        $('sp-undo').classList.remove('hidden');
        clearTimeout(undoTimer); undoTimer = setTimeout(() => $('sp-undo').classList.add('hidden'), 8000);
      }
    };
  }
  $('sp-exam-list').addEventListener('click', onListClick('exam'));
  $('sp-task-list').addEventListener('click', onListClick('task'));
  $('sp-task-list').addEventListener('change', e => {
    if (!e.target.matches('[data-toggle]')) return;
    const item = data.tasks.find(x => x.id === e.target.closest('.sp-item').dataset.id);
    if (item) { item.done = e.target.checked; save(); render(); }
  });
  $('sp-undo-btn').onclick = () => {
    if (!lastDeleted) return;
    listOf(lastDeleted.kind).splice(lastDeleted.at, 0, lastDeleted.item);
    lastDeleted = null; save(); render();
    $('sp-undo').classList.add('hidden');
  };
  $('sp-show-past').onchange = () => { view.showPast = $('sp-show-past').checked; render(); };
  document.querySelectorAll('[data-sp-status]').forEach(b => b.onclick = () => { view.status = b.dataset.spStatus; render(); });
  document.querySelectorAll('[data-sp-order]').forEach(b => b.onclick = () => { view.order = b.dataset.spOrder; render(); });
  $('sp-filter-subject').onchange = () => { view.subject = $('sp-filter-subject').value; render(); };

  // ===================== header, logo & export =====================
  const HEADER = ['name', 'organization', 'term', 'title'];
  const savedHeader = read(HKEY, {});
  HEADER.forEach(k => {
    const inp = $('sp-' + k);
    if (savedHeader[k] && !inp.value) inp.value = savedHeader[k];
    inp.addEventListener('input', () => write(HKEY, Object.fromEntries(HEADER.map(x => [x, $('sp-' + x).value]))));
  });
  $('sp-logo-btn').onclick = () => $('sp-logo').click();
  $('sp-logo').onchange = () => {
    const f = $('sp-logo').files[0];
    if (!f) return;
    if (f.size > 5 * 1048576) return alert('حجم الشعار يجب ألا يتجاوز 5 ميجابايت');
    const r = new FileReader();
    r.onload = () => setLogo(r.result);
    r.readAsDataURL(f);
  };
  $('sp-logo-clear').onclick = () => { $('sp-logo').value = ''; setLogo(null); };
  function setLogo(v) {
    logo = v;
    if (v) $('sp-logo-preview').src = v;
    $('sp-logo-preview').classList.toggle('hidden', !v);
    $('sp-logo-clear').classList.toggle('hidden', !v);
  }
  document.addEventListener('profile:logo', e => { if (!logo) setLogo(e.detail); });
  function busy(btn, on, text) {
    btn.disabled = on;
    if (on) { btn.dataset.html = btn.innerHTML; btn.innerHTML = `<span class="spinner"></span> ${text}`; }
    else if (btn.dataset.html) btn.innerHTML = btn.dataset.html;
  }
  function exportBody() {
    const header = Object.fromEntries(HEADER.map(k => [k, $('sp-' + k).value.trim()]));
    const include = $('sp-include').value;
    return {exams: data.exams, tasks: data.tasks, today: today(), header, logo,
      options: {include, task_order: view.order, hide_past: $('sp-hide-past').checked, hide_done: $('sp-hide-done').checked},
      title: header.title || header.name || header.term || ''};
  }
  // quick preview before downloading (workflow.js); the plan already saves itself, so no separate draft
  (window.WORK_TOOLS = window.WORK_TOOLS || []).push({id: TOOL, draft: false, formats: ['pdf', 'xlsx'],
    collect: () => (data.exams.length || data.tasks.length ? exportBody() : null)});
  document.querySelectorAll('[data-sp-export]').forEach(btn => btn.onclick = async () => {
    const fmtName = btn.dataset.spExport;
    $('sp-error').innerHTML = '';
    const payload = exportBody();
    const include = payload.options.include;
    const t = today(), o = payload.options;
    const nExams = include === 'tasks' ? 0 : P.orderExams(data.exams, t).filter(e => !(o.hide_past && e.days < 0)).length;
    const nTasks = include === 'exams' ? 0 : data.tasks.filter(x => !(o.hide_done && x.done)).length;
    if (!nExams && !nTasks) {
      $('sp-error').innerHTML = '<div class="alert error">لا يوجد ما يُصدَّر: أضف اختبارًا أو مهمة، أو غيّر خيارات التصدير (المحتوى، أو إخفاء المنتهية والمكتملة).</div>';
      return;
    }
    busy(btn, true, 'جارٍ التجهيز...');
    try {
      const res = await fetch(`/tools/${TOOL}/export/${fmtName}`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)});
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || 'تعذر تجهيز الملف');
      const blob = await res.blob();
      const name = (res.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/)?.[1] || `study-plan.${fmtName}`;
      const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(blob), download: name});
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    } catch (err) { $('sp-error').innerHTML = `<div class="alert error">${esc(err.message)}</div>`; }
    finally { busy(btn, false); }
  });

  // the date changes at midnight: refresh the countdowns
  let lastDay = today();
  setInterval(() => { if (today() !== lastDay) { lastDay = today(); render(); } }, 60000);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible' && today() !== lastDay) { lastDay = today(); render(); } });

  Object.values(forms).forEach(dayHint);
  render();
  window.onToolOpen(TOOL, loadAccount);
})();
