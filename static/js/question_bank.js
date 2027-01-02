// بنك الأسئلة: the teacher's grades (named by them), the subjects of each grade, and in each subject, per term,
// units, lessons and questions; kept in the account, the subject saved a moment after each change.
(() => {
  const $ = id => document.getElementById(`qb-${id}`);
  if (!$('grades')) return;
  const CFG = JSON.parse($('config').textContent), L = CFG.limits;
  const D = window.Dictation;
  const LETTERS = ['أ', 'ب', 'ج', 'د', 'هـ', 'و'];
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const rid = () => Math.random().toString(36).slice(2, 12);
  const ask = (t, o) => window.platformConfirm ? window.platformConfirm(t, o) : Promise.resolve(confirm(t));
  const qWord = n => n === 0 ? 'لا أسئلة' : n === 1 ? 'سؤال واحد' : n === 2 ? 'سؤالان' : n <= 10 ? `${n} أسئلة` : `${n} سؤالًا`;
  const msg = (box, text, err) => { $(box).innerHTML = text ? `<div class="alert ${err ? 'error' : 'ok'}" role="status">${esc(text)}</div>` : ''; };
  async function call(url, init = {}) {
    if (init.json !== undefined) { init = {...init, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(init.json)}; delete init.json; }
    const res = await fetch(url, init).catch(() => { throw new Error('تعذّر الاتصال بالخادم؛ تحقق من اتصال الإنترنت.'); });
    if (res.status === 401) { location.href = '/login?next=/classes'; throw new Error('سجّل الدخول من جديد.'); }
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail || 'تعذّر إتمام الطلب، أعد المحاولة.');
    return body;
  }


  // the four colours of the site, one per grade in turn; a grade's subjects take its colour
  const TONES = ['accent', 'second', 'third', 'fourth'];
  const tone = gi => TONES[gi % TONES.length];
  const sWord = n => n === 0 ? 'لا مواد' : n === 1 ? 'مادة واحدة' : n === 2 ? 'مادتان' : n <= 10 ? `${n} مواد` : `${n} مادة`;
  let tree = [], grade = null, cur = null, term = '1', lessonId = null;
  const U = () => cur.terms[term].units;
  const gIndex = g => tree.findIndex(x => x.id === g.id);

  // ---------- where the teacher is: grades › a grade › a subject ----------
  // each screen is a step in the browser's history, so the phone's and the browser's Back go one step back
  let routing = true, current = 'grades', toolKey = '';
  function mark(hash) {
    if (hash === location.hash) return;
    (routing ? history.replaceState : history.pushState).call(history, null, '', hash || location.pathname + location.search);
  }
  const PARENT = {hub: 'grades', subjects: 'hub', editor: 'bank', tool: 'hub'};
  async function goTo(where) {
    await flush(); if (window.ClassTools) await ClassTools.leave();
    ({grades: showGrades, hub: () => showHub(grade), bank: () => showGrade(grade), games: () => openTool('games')})[where]();
  }
  // the grades screen's tabs; each has its own address, so a reload or Back opens the same one
  const TABS = {grades: 'qb-grades-view', schedule: 'tt-box', calendar: 'sc-box'};
  let tab = 'grades';
  function showTab(t) {
    tab = TABS[t] ? t : 'grades';
    for (const [k, id] of Object.entries(TABS)) document.getElementById(id)?.classList.toggle('hidden', k !== tab);
    $('tabs').querySelectorAll('[data-tab]').forEach(a => a.dataset.tab === tab ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
  }
  const VIEWS = {grades: 'grades-view', hub: 'hub-view', subjects: 'subjects-view', editor: 'editor', tool: 'tool-view'};
  function view(which, toolLabel) {
    current = which;
    $('back').classList.toggle('hidden', which === 'grades');
    for (const [k, id] of Object.entries(VIEWS)) $(id).classList.toggle('hidden', k !== which);
    $('tabs').classList.toggle('hidden', which !== 'grades');  // جدول حصصي والتقويم: tabs beside the grades only
    if (which === 'grades') showTab(tab); else for (const id of ['tt-box', 'sc-box']) document.getElementById(id)?.classList.add('hidden');
    const t = grade ? tone(gIndex(grade)) : 'accent';
    for (const id of ['hub-view', 'subjects-view', 'editor', 'tool-view']) $(id).style.setProperty('--tc', `var(--${t})`);
    const link = (go, label) => `<a href="#" data-go="${go}"><bdi>${esc(label)}</bdi></a>`, here = label => `<b><bdi>${esc(label)}</bdi></b>`;
    const parts = [which === 'grades' ? here('صفوفي') : link('grades', 'صفوفي')];
    if (grade && which !== 'grades') parts.push(which === 'hub' ? here(grade.name) : link('hub', grade.name));
    if (which === 'subjects') parts.push(here('بنك الأسئلة'));
    if (which === 'editor') parts.push(link('bank', 'بنك الأسئلة'), here(cur.name));
    if (which === 'tool' && toolKey.startsWith('games-')) parts.push(link('games', 'الألعاب التعليمية'));
    if (which === 'tool') parts.push(here(toolLabel));
    $('crumbs').innerHTML = parts.join('<span aria-hidden="true">›</span>');
    document.querySelector('.qb-nav').classList.toggle('hidden', which === 'grades');
    document.querySelectorAll('.pg-board, .pg-ledge').forEach(el => el.classList.toggle('hidden', which !== 'grades'));  // inside a grade its cover takes the board's place  // the page title already says «صفوفي»
    $('crumbs').querySelectorAll('[data-go]').forEach(a => {
      a.onclick = e => { e.preventDefault(); goTo(a.dataset.go); };
    });
    window.scrollTo({top: 0});
  }

  // what a grade holds: the bank first, then the class tools (class_tools.js)
  const SVG = d => `<svg class="ico" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
  const HUB = [
    {k: 'bank', label: 'بنك الأسئلة', icon: '<path d="M5.5 3.5h9l4 4v13h-13z"/><path d="M14.5 3.5v4h4"/><path d="M8.5 10.5h1.5M12 10.5h3.5M8.5 14h1.5M12 14h3.5M8.5 17.5h1.5M12 17.5h2.5"/>',
      hint: g => `${sWord(g.subjects.length)} · ${qWord(g.subjects.reduce((n, s) => n + s.counts.questions, 0))}`},
    {k: 'students', label: 'كشف الطلاب', icon: '<circle cx="9" cy="8" r="3"/><path d="M3.5 19c.6-3.2 2.8-5 5.5-5s4.9 1.8 5.5 5"/><circle cx="17" cy="9" r="2.3"/><path d="M15.5 14.2c2.4-.3 4.4 1.2 5 4.3"/>',
      hint: g => g.students ? (g.students === 1 ? 'طالب واحد' : g.students === 2 ? 'طالبان' : g.students <= 10 ? `${g.students} طلاب` : `${g.students} طالبًا`) : 'أضف أسماء الطلاب أولًا'},
    {k: 'attendance', label: 'الغياب والحضور', icon: '<rect x="3.5" y="4.5" width="17" height="16" rx="1.5"/><path d="M3.5 9.5h17M8 3v3M16 3v3"/><path d="M8.5 14.5l2 2 4-4"/>', hint: () => 'تحضير بضغطة، وتقرير أو كشف لأي فترة'},
    {k: 'marks', label: 'سجل الدرجات', icon: '<rect x="3.5" y="4" width="17" height="16.5" rx="1.5"/><path d="M3.5 9h17M3.5 14h17M9.5 4v16.5"/>', hint: () => 'درجات الاختبارات والمشاركة لكل طالب'},
    {k: 'notes', label: 'الملاحظات السلوكية', icon: '<path d="M5.5 3.5h13v17h-13z"/><path d="M9 8h6M9 12h6M9 16h3"/><path d="M16.5 15.5l1.2 1.2 2.3-2.4"/>', hint: () => 'ملاحظة بضغطة لطالب أو أكثر، وتقرير PDF للطالب'},
    {k: 'remedial', label: 'الخطة العلاجية', icon: '<path d="M12 21s-7-4.5-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 11c0 5.5-7 10-7 10z"/><path d="M12 10v5M9.5 12.5h5"/>', hint: () => 'خطة للطلاب المتأخرين: للمجموعة أو صفحة لكل طالب'},
    {k: 'monthly', label: 'التقرير الشهري للمدير', icon: '<rect x="4" y="3.5" width="16" height="17" rx="2"/><path d="M8 15v-3M12 15V9M16 15v-5"/>', hint: () => 'الحضور والملاحظات والخطط والاختبارات في شهر'},
    {k: 'parents', label: 'تقارير أولياء الأمور', icon: '<circle cx="8" cy="7.5" r="2.8"/><path d="M3 18.5c.5-3 2.4-4.8 5-4.8s4.5 1.8 5 4.8"/><rect x="13.5" y="9.5" width="7.5" height="10" rx="1.2"/><path d="M15.5 13h3.5M15.5 16h2.5"/>', hint: () => 'رابط خاص لكل طالب يُرسل بالواتساب، وPDF للطباعة'},
    {k: 'mquiz', label: 'الاختبارات القصيرة', icon: '<rect x="6.5" y="2.5" width="11" height="19" rx="2"/><path d="M10.5 18.5h3"/><path d="M9.5 9l1.8 1.8L15 7.2M9.5 13.5h5"/>', hint: () => 'فصلي بالجوال برمز QR، أو إلكتروني برابط يُرسل للبيت؛ ويتصحح تلقائيًا'},
    {k: 'paper', label: 'تحليل الاختبار الورقي', icon: '<path d="M6 3.5h8.5l3.5 3.5v13.5H6z"/><path d="M14.5 3.5V7H18"/><path d="M9 17v-3M12 17v-6M15 17v-4"/>', hint: () => 'درجة كل طالب في كل سؤال، ومتوسط الأسئلة، ومن تحت النجاح'},
    {k: 'certificates', label: 'شهادات الشكر والتقدير', icon: '<rect x="3.5" y="4.5" width="17" height="12" rx="1.5"/><path d="M7.5 8.5h9M8.5 11.5h7"/><circle cx="12" cy="17.5" r="2.5"/><path d="M10.8 19.7l-.8 2.8 2-1 2 1-.8-2.8"/>', hint: () => 'شهادة جاهزة باسم كل طالب'},
    {k: 'random', label: 'الاختيار العشوائي والمجموعات', icon: '<rect x="3.5" y="3.5" width="17" height="17" rx="3"/><circle cx="8.5" cy="8.5" r="1.1"/><circle cx="15.5" cy="15.5" r="1.1"/><circle cx="15.5" cy="8.5" r="1.1"/><circle cx="8.5" cy="15.5" r="1.1"/><circle cx="12" cy="12" r="1.1"/>', hint: () => 'من يجاوب؟ أو قسّم الصف لمجموعات'},
    {k: 'games', label: 'الألعاب التعليمية', icon: '<path d="M7 9.5h10a4 4 0 0 1 3.9 4.9l-.6 2.6a2.4 2.4 0 0 1-4 1.2L14.5 16h-5l-1.8 2.2a2.4 2.4 0 0 1-4-1.2l-.6-2.6A4 4 0 0 1 7 9.5z"/><path d="M8 12v3M6.5 13.5h3M15.5 12.8h.01M17.5 14.5h.01M12 9.5V6.5a2 2 0 0 1 2-2"/>', hint: () => 'لوحة الشرف، نقاط، مسابقة، صح وخطأ، ذاكرة، بنغو، عجلة الحظ، الفرق، وألعاب لمس'},
    {k: 'plan', label: 'توزيع المنهج', icon: '<rect x="3.5" y="4" width="17" height="16.5" rx="1.5"/><path d="M9 4v16.5M15 4v16.5M3.5 9h17"/><path d="M5.6 12.5h1.6M11.2 15h1.6M16.8 17.5h1.6"/>', hint: () => 'وحدات البنك ودروسه على أسابيع الفصل'},
  ];
  // the grade's tools on three shelves; random picks sit with the lesson's big buttons
  const SHELVES = [['السجلات', ['students', 'attendance', 'marks', 'notes']], ['التقويم والأسئلة', ['bank', 'mquiz', 'paper', 'plan', 'remedial']],
    ['التقارير والمشاركة', ['parents', 'monthly', 'certificates', 'games']]];
  function showHub(g) {
    grade = g; cur = null;
    mark(`#g${g.id}`);
    $('hub-h').innerHTML = `${INST && g.diploma ? `<small class="qb-hub-path" data-noterms><bdi>${esc(g.diploma)}</bdi>${g.level ? ` · <bdi>${esc(g.level)}</bdi>` : ''}</small>` : ''}<bdi>${esc(g.name)}</bdi>`;
    $('hub-sub').innerHTML = g.archived
      ? `<span class="qb-archived">صف في أرشيف ${esc(g.archived)}: تفتح أدواته وتنزّل تقاريره، ولا يُعدَّل.</span> <button type="button" class="btn ghost sm" id="qb-restore">إرجاعه من الأرشيف</button>`
      : '';
    if (g.archived) $('hub-sub').querySelector('#qb-restore').onclick = async () => {
      if (!await ask(`إرجاع «${g.name}» إلى صفوف هذا العام لتعدّل فيه؟`, {title: 'إرجاع من الأرشيف؟', ok: 'إرجاع'})) return;
      try { const r = await call(`/profile/classes/${g.id}/restore`, {method: 'POST'}); g.archived = null; g.name = r.name; showHub(g); }
      catch (err) { msg('msg', err.message, true); }
    };
    const a = g.glance || {}, n = g.students || 0;
    $('hub-meta').innerHTML = [g.subjects.length ? g.subjects.map(x => `<bdi>${esc(x.name)}</bdi>`).join('، ') : 'لا مواد بعد', esc(HUB[1].hint(g))].join(' · ');
    const kpi = (v, label, cls) => `<div class="qb-kpi${cls ? ' ' + cls : ''}"><b>${v}</b><small>${label}</small></div>`;
    $('kpis').innerHTML = n ? kpi(a.marked ? (a.absent || 0) : '—', a.marked ? 'غائب اليوم' : 'لم يُحضَّر اليوم', a.absent ? 'r' : '')
      + kpi(pct(a.rate), 'الحضور', a.rate != null ? 'g' : '') + kpi(a.quizzes || 0, 'اختبارات قصيرة') : '';
    const big = (k, mark, label, sub, cls) => `<button type="button" class="qb-big ${cls}" data-tool="${k}"><i aria-hidden="true">${mark}</i><span><b>${label}</b><small>${sub}</small></span></button>`;
    $('today').innerHTML = g.archived ? '' : n
      ? big('attendance', '✓', 'حضّر الغياب', a.marked ? 'حُضِّر اليوم، افتحه للتعديل' : 'لم يُحضَّر اليوم', 'a')
        + big('random', '?', 'اختيار عشوائي', 'من يجاوب؟ أو مجموعات', 'b') + big('mquiz', 'QR', 'اختبار قصير جديد', 'بالجوال أو إلكتروني', 'c')
      : big('students', '+', 'أضف طلاب الصف', 'بالأسماء أو من ملف Excel', 'a');
    const first = gIndex(g);  // the grade's own colour first, then the other three in turn
    let ti = 0;
    $('hub').innerHTML = SHELVES.map(([title, keys]) => `<section class="qb-shelf"><h3>${title}</h3><div class="qb-shelf-row">${keys.map(k => {
      const h = HUB.find(x => x.k === k);
      return `<button type="button" class="qb-tool" style="--tc:var(--${tone(first + ti++)})" data-tool="${h.k}">
        <span class="qb-hub-ico">${SVG(h.icon)}</span><span><b>${esc(h.label)}</b><small>${esc(h.hint(g))}</small></span></button>`;
    }).join('')}</div></section>`).join('');
    $('hub-view').querySelectorAll('[data-tool]').forEach(b => { b.onclick = () => openTool(b.dataset.tool); });
    view('hub');
  }
  window.addEventListener('qb-goto', e => { if (grade) openTool(e.detail); });
  function openTool(k) {
    if (k === 'bank') return showGrade(grade);
    const game = k.startsWith('games-') && window.ClassTools.GAMES[k.slice(6)];
    const h = game ? {label: game} : HUB.find(x => x.k === k);
    if (!h) return showHub(grade);
    toolKey = k;
    mark(`#g${grade.id}-${k}`);
    $('tool-h').textContent = h.label;
    $('tool-sub').innerHTML = `<bdi>${esc(grade.name)}</bdi>`;
    const hk = HUB.find(x => x.k === (game ? 'games' : k));
    $('tool-ico').innerHTML = game ? window.ClassTools.gameIcon(k.slice(6)) : hk ? SVG(hk.icon) : '';
    view('tool', h.label);
    window.ClassTools.open(k, grade, {tree, call, ask, esc, onRoster: n => { grade.students = n; }});
  }

  async function load() {
    try { tree = (await call('/profile/question-bank')).grades; }
    catch (err) { msg('msg', err.message, true); }
  }
  function tile(name, lines, t, attrs) {
    return `<button type="button" class="qb-tile" style="--tc:var(--${t})" ${attrs}><b><bdi>${esc(name)}</bdi></b>${lines.map(l => `<small>${esc(l)}</small>`).join('')}</button>`;
  }

  // a grade on «صفوفي» is a notebook: its students as dots, three figures, and the things done in it most
  const pct = x => x == null ? '—' : `${x}%`;
  function book(g, gi) {
    const a = g.glance || {}, n = g.students || 0, q = g.subjects.reduce((k, s) => k + s.counts.questions, 0);
    const dots = Math.min(n, 30), off = Math.min(a.absent || 0, dots);
    const kids = n ? `<div class="qb-kids" aria-hidden="true">${Array.from({length: dots}, (_, i) => `<i${i >= dots - off ? ' class="a"' : ''}></i>`).join('')}</div>
        <small class="qb-kids-n">${esc(HUB[1].hint(g))}${a.marked ? (a.absent ? ` · غاب ${a.absent} اليوم` : ' · حضروا كلهم اليوم') : ''}</small>` : '<small class="qb-kids-n">لا طلاب بعد</small>';
    const go = (k, label, main) => `<button type="button" class="qb-act${main ? ' main' : ''}" data-go="${g.id}:${k}">${label}</button>`;
    const acts = n ? go('attendance', 'الغياب', 1) + go('marks', 'الدرجات') + go('mquiz', 'اختبار قصير') + go('certificates', 'شهادات')
      : go('students', 'أضف الطلاب', 1) + go('students', 'استيراد من Excel');
    return `<article class="qb-book" style="--tc:var(--${tone(gi)})" data-book="${g.id}">
      <span class="qb-now-tag hidden">الآن</span>
      <button type="button" class="qb-book-open" data-g="${g.id}"><b><bdi>${esc(g.name)}</bdi></b>
        <small>${g.subjects.length ? g.subjects.map(s => `<bdi>${esc(s.name)}</bdi>`).join('، ') : 'لا مواد بعد'}</small></button>
      ${kids}
      <div class="qb-stats"><div><b>${pct(a.rate)}</b><small>الحضور</small></div><div><b>${a.quizzes || 0}</b><small>اختبارات</small></div><div><b>${q}</b><small>أسئلة</small></div></div>
      <div class="qb-acts">${acts}</div></article>`;
  }
  // the period now (جدول حصصي), on the board and as a tag on its grade's notebook
  function nowBox() {
    const box = document.getElementById('qb-now');
    const w = window.MjTimetable && window.MjTimetable.where();
    const p = w && (w.cur || (w.next && w.next.at <= 60 ? w.next : null));
    document.querySelectorAll('.qb-now-tag').forEach(t => t.classList.toggle('hidden', !(w && w.cur && t.parentElement.dataset.book === String(w.cur.grade))));
    if (!box) return;
    if (!p || !tree.some(g => g.id === p.grade)) { box.classList.add('hidden'); return; }
    box.innerHTML = `<div><small>${p === w.cur ? `الحصة ${esc(p.label)} الآن` : `الحصة ${esc(p.label)} بعد ${esc(p.inMins)}`} · ${esc(p.clock)}</small>
      <b><bdi>${esc(p.gname)}</bdi></b>${p.subject ? ` · <bdi>${esc(p.subject)}</bdi>` : ''}${p.room ? ` · <bdi>${esc(p.room)}</bdi>` : ''}</div>
      <a class="btn chalk sm" href="#g${+p.grade}-attendance">حضّر الغياب</a>`;
    box.classList.remove('hidden');
  }
  window.addEventListener('mj-timetable', nowBox);
  setInterval(nowBox, 30000);

  // 1. the grades
  function showGrades() {
    grade = null; cur = null;
    mark(tab === 'grades' ? '' : '#' + tab);
    const live = tree.filter(g => !g.archived);
    $('grades-count').textContent = String(live.length);
    $('tab-n').textContent = String(live.length);
    const gTile = (g, gi) => book(g, gi);
    $('grades').classList.toggle('qb-tree', INST && live.some(g => g.diploma));
    $('grades').innerHTML = live.length ? (INST && live.some(g => g.diploma) ? treeHtml(live, gTile) : live.map(gTile).join(''))
      : `<div class="qb-empty qb-start"><p><b>ابدأ بإضافة أول صف تدرّسه</b> — اكتب اسمه في الأسفل، مثل «أول متوسط» أو «شعبة أ».</p>
          <ol class="qb-start-steps"><li><b>أضف الصف</b><span>ثم افتح الصف لتجد أدواته الثمانية.</span></li>
            <li><b>أضف طلابه</b><span>كتابة أو بالصوت أو من ملف Excel مثل كشف نور.</span></li>
            <li><b>استخدمه كل يوم</b><span>الغياب، والدرجات، والشهادات، والألعاب ولوحة الشرف على شاشة الفصل.</span></li></ol></div>`;
    $('grades').querySelectorAll('[data-g]').forEach(b => { b.onclick = () => showHub(tree.find(g => g.id === Number(b.dataset.g))); });
    $('grades').querySelectorAll('[data-go]').forEach(b => {
      b.onclick = () => { const [id, k] = b.dataset.go.split(':'); grade = tree.find(g => g.id === Number(id)); openTool(k); };
    });
    nowBox();
    showYear(); fillLists();
    view('grades');
  }

  // an institute's order: diploma ← level ← sections; short courses (no diploma) last
  const INST = !!CFG.institute;
  function treeHtml(live, gTile) {
    const order = [], by = new Map();
    live.forEach((g, i) => {
      const d = g.diploma || '';
      if (!by.has(d)) { by.set(d, new Map()); order.push(d); }
      const lv = by.get(d), l = d ? (g.level || '') : '';
      if (!lv.has(l)) lv.set(l, []);
      lv.get(l).push([g, i]);
    });
    order.sort((a, b) => (a === '') - (b === ''));
    return order.map(d => `<div class="qb-dip"><h3 class="qb-dip-h" data-noterms>${d ? `<bdi>${esc(d)}</bdi>` : 'دورات أخرى'}</h3>
      ${[...by.get(d)].map(([l, list]) => `${l ? `<h4 class="qb-lvl-h" data-noterms><bdi>${esc(l)}</bdi></h4>` : ''}<div class="qb-tiles">${list.map(([g, i]) => gTile(g, i)).join('')}</div>`).join('')}</div>`).join('');
  }
  function fillLists() {
    if (!INST) return;
    const uniq = xs => [...new Set(xs.filter(Boolean))];
    const opts = xs => xs.map(x => `<option value="${esc(x)}">`).join('');
    const dl = $('grade-diploma') && document.getElementById('qb-diplomas');
    if (dl) dl.innerHTML = opts(uniq(tree.map(g => g.diploma)));
    const ll = document.getElementById('qb-levels');
    if (ll) ll.innerHTML = opts(uniq(tree.map(g => g.level)));
  }
  async function placeGrade(g) {
    const box = $('hub-sub');
    box.innerHTML = `<form class="qb-place" data-noterms><label class="field">الدبلوم<input type="text" name="diploma" maxlength="60" list="qb-diplomas" value="${esc(g.diploma || '')}" placeholder="اتركه فارغًا لدورة مستقلة"></label>
      <label class="field">المستوى<input type="text" name="level" maxlength="60" list="qb-levels" value="${esc(g.level || '')}" placeholder="مثال: المستوى الأول"></label>
      <div class="row"><button class="btn sm" type="submit">حفظ</button><button class="btn ghost sm" type="button" data-x>إلغاء</button></div></form>`;
    fillLists();
    const f = box.querySelector('form');
    f.querySelector('[data-x]').onclick = () => showHub(g);
    f.diploma.focus();
    f.onsubmit = async e => {
      e.preventDefault();
      try {
        const r = await call(`/profile/question-bank/grades/${g.id}/place`, {method: 'PUT', json: {diploma: f.diploma.value, level: f.level.value}});
        g.diploma = r.diploma; g.level = r.level; showHub(g);
      } catch (err) { msg('msg', err.message, true); }
    };
  }

  // ---------- ترحيل الصفوف: a new school year, and the archive of the past ones ----------
  const ORD = ['أول', 'ثاني', 'ثالث', 'رابع', 'خامس', 'سادس'];
  const ORD_AL = ['الأول', 'الثاني', 'الثالث', 'الرابع', 'الخامس', 'السادس'];
  // «رابع أ» → «خامس أ», «الصف الثالث» → «الصف الرابع»; the last year of a stage stays as it is
  const nextName = n => {
    const top = /متوسط|ثانوي/.test(n) ? 3 : 6;  // three years in the middle and secondary stages, six in the primary
    for (const list of [ORD_AL, ORD]) for (let i = 0; i < top - 1; i++) {
      const re = new RegExp(`(^|\\s)${list[i]}(?=\\s|$)`);
      if (re.test(n)) return n.replace(re, `$1${list[i + 1]}`);
    }
    return n;
  };
  function showYear() {
    const box = $('year'); if (!box) return;
    const live = tree.filter(g => !g.archived), past = tree.filter(g => g.archived);
    const years = [...new Set(past.map(g => g.archived))];
    box.innerHTML = `${live.length ? '<button type="button" class="btn ghost sm" id="qb-year-new">بداية عام دراسي جديد…</button>' : ''}
      ${past.length ? `<details class="qb-archive"><summary>أرشيف الأعوام السابقة (${past.length})</summary>${years.map(y => `<h3>${esc(y)}</h3>
        <div class="qb-tiles">${past.filter(g => g.archived === y).map(g => tile(g.name, [HUB[1].hint(g), 'للعرض والتقارير'], 'fourth', `data-ag="${g.id}"`)).join('')}</div>`).join('')}</details>` : ''}`;
    box.querySelectorAll('[data-ag]').forEach(b => { b.onclick = () => showHub(tree.find(g => g.id === Number(b.dataset.ag))); });
    const btn = box.querySelector('#qb-year-new');
    if (btn) btn.onclick = () => newYear(box);
  }
  async function newYear(box) {
    let label = '';
    try { label = ((await call('/api/school-calendar')).year || '').split(' ')[0]; } catch { /* the teacher writes it */ }
    const live = tree.filter(g => !g.archived);
    box.innerHTML = `<div class="card qb-roll"><h3 style="margin-top:0">بداية عام دراسي جديد</h3>
      <p class="muted">صفوف العام المنتهي تنتقل إلى الأرشيف بكل غيابها ودرجاتها وملاحظاتها، تفتحها وتنزّل تقاريرها في أي وقت ولا تُعدَّل. والصفوف التي تختارها تبدأ من جديد بأسماء طلابها وأزرار الملاحظات والخطط العلاجية (بدون طلاب)، ويتبعها جدول حصصي. بنك الأسئلة يبقى مع الصف في الأرشيف.</p>
      <label class="field" style="max-width:260px">العام المنتهي<input type="text" id="qb-roll-label" maxlength="40" value="${esc(label)}" placeholder="مثال: 1448هـ"></label>
      <div class="qb-roll-rows">${live.map(g => `<div class="qb-roll-row"><label class="check-row"><input type="checkbox" data-carry="${g.id}" checked> <b><bdi>${esc(g.name)}</bdi></b> <span class="muted">${esc(HUB[1].hint(g))}</span></label>
        <label class="field">الاسم في العام الجديد<input type="text" data-name="${g.id}" maxlength="${L.name}" value="${esc(nextName(g.name))}"></label></div>`).join('')}</div>
      <div class="row"><button type="button" class="btn" id="qb-roll-go">ترحيل الصفوف</button><button type="button" class="btn ghost" id="qb-roll-cancel">إلغاء</button></div></div>`;
    box.querySelectorAll('[data-carry]').forEach(c => { c.onchange = () => { box.querySelector(`[data-name="${c.dataset.carry}"]`).disabled = !c.checked; }; });
    box.querySelector('#qb-roll-cancel').onclick = showYear;
    box.querySelector('#qb-roll-go').onclick = async e => {
      const go = e.currentTarget;
      const lab = box.querySelector('#qb-roll-label').value.trim();
      if (!lab) { box.querySelector('#qb-roll-label').focus(); return msg('msg', 'اكتب اسم العام المنتهي، مثل 1448هـ.', true); }
      const grades = live.map(g => ({id: g.id, carry: box.querySelector(`[data-carry="${g.id}"]`).checked, name: box.querySelector(`[data-name="${g.id}"]`).value.trim()}));
      const kept = grades.filter(g => g.carry).length;
      if (!await ask(`تنتقل ${live.length === 1 ? 'الصف' : 'الصفوف'} (${live.length}) إلى أرشيف «${lab}»، ويبدأ ${kept ? `${kept} منها من جديد` : 'العام الجديد بدون صفوف'}. متابعة؟`, {title: 'ترحيل الصفوف؟', ok: 'ترحيل'})) return;
      go.disabled = true;
      try {
        const r = await call('/profile/classes/rollover', {method: 'POST', json: {label: lab, grades}});
        try { localStorage.removeItem('mj-timetable'); } catch { /* */ }
        await load(); showGrades(); msg('msg', '');
        if (window.platformToast) window.platformToast(`رُحّلت الصفوف: ${r.archived} إلى الأرشيف، و${r.carried} تبدأ العام الجديد.`);
      } catch (err) { msg('msg', err.message, true); go.disabled = false; }
    };
  }
  $('grade-add').onsubmit = async e => {
    e.preventDefault(); msg('msg', '');
    const name = $('grade-name').value.trim();
    if (!name) return;
    const place = INST ? {diploma: $('grade-diploma').value.trim(), level: $('grade-level').value.trim()} : {};
    try {
      const body = await call('/profile/question-bank/grades', {method: 'POST', json: {name, ...place}});
      tree.push({students: 0, ...body.grade}); $('grade-name').value = ''; fillLists();
      showGrades();
    } catch (err) { msg('msg', err.message, true); }
  };

  // 2. the subjects of a grade
  function showGrade(g) {
    grade = g; cur = null;
    mark(`#g${g.id}-bank`);
    $('subjects-h').innerHTML = `بنك الأسئلة — <bdi>${esc(g.name)}</bdi>`;
    const t = tone(gIndex(g));
    $('subjects').innerHTML = g.subjects.length ? g.subjects.map(s => tile(s.name,
        [qWord(s.counts.questions), Object.entries(CFG.terms).filter(([k]) => s.counts.terms[k]).map(([k, v]) => `${v.replace('الفصل الدراسي ', '')}: ${s.counts.terms[k]}`).join(' · ')].filter(Boolean),
        t, `data-s="${s.id}"`)).join('')
      : '<p class="muted qb-empty">لا مواد في هذا الصف بعد. اكتب اسم المادة في الأسفل.</p>';
    $('subjects').querySelectorAll('[data-s]').forEach(b => { b.onclick = () => openSubject(Number(b.dataset.s)); });
    view('subjects');
    $('subject-name').focus();
  }
  // the curriculum: a grade of the Saudi general education and one of its subjects (bank_catalog.py)
  const CAT = CFG.catalog || {grades: {}, subjects: {}, stages: {}};
  function fillSubjects(gSel, sSel, keep = '') {
    const subs = CAT.subjects[gSel.value] || {};
    sSel.innerHTML = gSel.value ? '<option value="">— اختر المادة —</option>' + Object.entries(subs).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')
      : '<option value="">— اختر الصف أولًا —</option>';
    sSel.disabled = !gSel.value;
    if (keep && subs[keep]) sSel.value = keep;
  }
  const catOf = (gSel, sSel) => gSel && gSel.value && sSel.value ? `${gSel.value}:${sSel.value}` : '';
  if ($('cat-grade')) {
    $('cat-grade').onchange = () => fillSubjects($('cat-grade'), $('cat-subject'));
    $('cat-subject').onchange = () => {
      const label = (CAT.subjects[$('cat-grade').value] || {})[$('cat-subject').value];
      if (label && !$('subject-name').value.trim()) $('subject-name').value = label;
    };
  }
  $('subject-add').onsubmit = async e => {
    e.preventDefault(); msg('msg', '');
    const name = $('subject-name').value.trim();
    if (!name) return;
    try {
      const catalog = catOf($('cat-grade'), $('cat-subject'));
      const body = await call(`/profile/question-bank/grades/${grade.id}/subjects`, {method: 'POST', json: {name, catalog}});
      if ($('cat-grade')) { $('cat-grade').value = ''; fillSubjects($('cat-grade'), $('cat-subject')); }
      grade.subjects.push({...body.subject, terms: undefined}); $('subject-name').value = '';
      show(body.subject);
    } catch (err) { msg('msg', err.message, true); }
  };
  if ($('grade-place')) $('grade-place').onclick = () => { if (grade) placeGrade(grade); };
  $('grade-rename').onclick = async () => {
    const name = await inlineName($('grade-rename').closest('.qb-view-head'), {value: grade.name, label: 'الاسم الجديد للصف', max: L.name});
    if (!name || name === grade.name) return;
    try { await call(`/profile/question-bank/grades/${grade.id}`, {method: 'PUT', json: {name}}); grade.name = name; showHub(grade); }
    catch (err) { msg('msg', err.message, true); }
  };
  $('grade-delete').onclick = async () => {
    const n = grade.subjects.reduce((t, s) => t + s.counts.questions, 0);
    if (!await ask(`حذف «${grade.name}» بكل مواده (${sWord(grade.subjects.length)}) و${qWord(n)}، وكشف طلابه وحضورهم ودرجاتهم؟ لا يمكن التراجع.`, {title: 'حذف الصف؟', ok: 'حذف', danger: true})) return;
    try {
      await call(`/profile/question-bank/grades/${grade.id}`, {method: 'DELETE'});
      tree = tree.filter(g => g.id !== grade.id); showGrades();
    } catch (err) { msg('msg', err.message, true); }
  };

  // 3. a subject
  async function openSubject(id) {
    try { show((await call(`/profile/question-bank/subjects/${id}`)).subject); }
    catch (err) { msg('msg', err.message, true); }
  }
  function show(subject) {
    cur = subject;
    if (!grade || grade.id !== subject.grade_id) grade = tree.find(g => g.id === subject.grade_id) || grade;
    // the first term with something in it
    term = Object.keys(CFG.terms).find(k => cur.terms[k].units.length) || '1';
    pickTerm(term);
    $('ed-h').innerHTML = `<bdi>${esc(cur.name)}</bdi>`;
    $('ed-sub').innerHTML = `<bdi>${esc(grade.name)}</bdi>`;
    $('saved').textContent = '';
    mark(`#s${cur.id}`);
    view('editor');
    sharedClose(); sharedBar();
  }
  function pickTerm(k) {
    term = k;
    document.querySelectorAll('.qb-terms [data-term]').forEach(b => {
      const on = b.dataset.term === k;
      b.classList.toggle('active', on); b.setAttribute('aria-selected', String(on));
    });
    const first = U().find(u => u.lessons.length);
    lessonId = first ? first.lessons[0].id : null;
    termCounts(); renderTree(); renderLesson();
    if (shared.open) sharedTree();
  }
  function termCounts() {
    for (const k of Object.keys(CFG.terms)) {
      const n = cur.terms[k].units.reduce((t, u) => t + u.lessons.reduce((s, l) => s + l.questions.length, 0), 0);
      document.querySelector(`[data-term-count="${k}"]`).textContent = n ? `(${n})` : '';
    }
  }
  document.querySelectorAll('.qb-terms [data-term]').forEach(b => { b.onclick = () => pickTerm(b.dataset.term); });

  // ---------- saving ----------
  let timer = null, pending = null;
  function save() {
    $('saved').textContent = 'جارٍ الحفظ…';
    clearTimeout(timer);
    timer = setTimeout(flush, 700);
    if (cur) termCounts();
  }
  async function flush() {
    if (!timer) return pending;
    clearTimeout(timer); timer = null;
    if (pending) await pending;
    const s = cur;
    pending = call(`/profile/question-bank/subjects/${s.id}`, {method: 'PUT', json: {terms: s.terms}}).then(body => {
      const g = tree.find(x => x.id === s.grade_id), i = g ? g.subjects.findIndex(x => x.id === s.id) : -1;
      if (i >= 0) g.subjects[i] = {...g.subjects[i], counts: body.subject.counts};
      $('saved').textContent = 'حُفظ'; msg('ed-msg', '');
    }).catch(err => { $('saved').textContent = ''; msg('ed-msg', `لم يُحفظ آخر تعديل: ${err.message}`, true); })
      .finally(() => { pending = null; });
    return pending;
  }
  window.addEventListener('beforeunload', e => { if (timer) { flush(); e.preventDefault(); } });

  // ---------- units and lessons ----------
  function renderTree() {
    const box = $('units');
    box.innerHTML = '';
    U().forEach((u, ui) => {
      const div = document.createElement('div');
      div.className = 'qb-unit';
      div.innerHTML = `<div class="qb-unit-head"><input type="text" class="qb-unit-name" maxlength="${L.name}" aria-label="اسم الوحدة">
        <div class="qb-mini"><button type="button" data-a="up" aria-label="نقل الوحدة للأعلى">↑</button><button type="button" data-a="down" aria-label="نقل الوحدة للأسفل">↓</button><button type="button" data-a="del" aria-label="حذف الوحدة">×</button></div></div>
        <ul class="qb-lessons"></ul><button type="button" class="qb-add-lesson">+ درس</button>`;
      const name = div.querySelector('.qb-unit-name');
      name.value = u.name;
      name.oninput = () => { u.name = name.value; save(); };
      name.onchange = () => { if (!u.name.trim()) { u.name = `الوحدة ${ui + 1}`; name.value = u.name; save(); } };
      const a = k => div.querySelector(`[data-a="${k}"]`);
      a('up').disabled = ui === 0; a('down').disabled = ui === U().length - 1;
      a('up').onclick = () => { [U()[ui - 1], U()[ui]] = [U()[ui], U()[ui - 1]]; save(); renderTree(); };
      a('down').onclick = () => { [U()[ui + 1], U()[ui]] = [U()[ui], U()[ui + 1]]; save(); renderTree(); };
      a('del').onclick = async () => {
        const n = u.lessons.reduce((t, l) => t + l.questions.length, 0);
        if (n && !await ask(`حذف «${u.name}» بدروسها و${qWord(n)}؟`, {title: 'حذف الوحدة؟', ok: 'حذف', danger: true})) return;
        U().splice(ui, 1);
        if (u.lessons.some(l => l.id === lessonId)) lessonId = null;
        save(); renderTree(); renderLesson();
      };
      const ul = div.querySelector('.qb-lessons');
      u.lessons.forEach((le, li) => {
        const item = document.createElement('li');
        item.className = 'qb-lesson-item' + (le.id === lessonId ? ' on' : '');
        item.innerHTML = `<button type="button" class="qb-lesson-btn"><bdi>${esc(le.name)}</bdi><small>${le.questions.length}</small></button>
          <div class="qb-mini"><button type="button" data-a="ren" aria-label="إعادة تسمية الدرس">✎</button><button type="button" data-a="del" aria-label="حذف الدرس">×</button></div>`;
        item.querySelector('.qb-lesson-btn').onclick = () => { lessonId = le.id; renderTree(); renderLesson(); };
        item.querySelector('[data-a="ren"]').onclick = async () => {
          const v = await inlineName(item, {value: le.name, label: 'اسم الدرس', max: L.name});
          if (v && v !== le.name) { le.name = v; save(); renderTree(); renderLesson(); }
        };
        item.querySelector('[data-a="del"]').onclick = async () => {
          if (le.questions.length && !await ask(`حذف «${le.name}» و${qWord(le.questions.length)}؟`, {title: 'حذف الدرس؟', ok: 'حذف', danger: true})) return;
          u.lessons.splice(li, 1);
          if (le.id === lessonId) lessonId = null;
          save(); renderTree(); renderLesson();
        };
        ul.appendChild(item);
      });
      div.querySelector('.qb-add-lesson').onclick = async e => {
        if (u.lessons.length >= L.lessons) return msg('ed-msg', `الحد ${L.lessons} درسًا في الوحدة.`, true);
        const v = await inlineName(e.currentTarget, {value: `الدرس ${u.lessons.length + 1}`, label: 'اسم الدرس', ok: 'إضافة', max: L.name, place: 'before'});
        if (!v) return;
        const le = {id: rid(), name: v, questions: []};
        u.lessons.push(le); lessonId = le.id;
        save(); renderTree(); renderLesson();
      };
      box.appendChild(div);
    });
    if (!U().length) box.innerHTML = '<p class="muted qb-empty">لا وحدات بعد.</p>';
  }
  $('add-unit').onclick = () => {
    if (U().length >= L.units) return msg('ed-msg', `الحد ${L.units} وحدة في الفصل الدراسي.`, true);
    U().push({id: rid(), name: `الوحدة ${U().length + 1}`, lessons: []});
    save(); renderTree();
    const inputs = $('units').querySelectorAll('.qb-unit-name');
    const last = inputs[inputs.length - 1]; last.focus(); last.select();
  };

  // ---------- the questions of the lesson ----------
  const findLesson = () => { if (!cur) return [null, null]; for (const u of U()) for (const l of u.lessons) if (l.id === lessonId) return [u, l]; return [null, null]; };
  function renderLesson() {
    D && D.stop();
    const [u, le] = cur ? findLesson() : [null, null];
    $('no-lesson').classList.toggle('hidden', !!le);
    $('lesson-body').classList.toggle('hidden', !le);
    if (!le) return;
    $('lesson-h').innerHTML = `<bdi>${esc(u.name)}</bdi> ← <bdi>${esc(le.name)}</bdi>`;
    if ($('share')) $('share').classList.toggle('hidden', !(cur.catalog && le.questions.length));
    const counts = Object.keys(CFG.kinds).map(k => [k, le.questions.filter(q => q.kind === k).length]).filter(([, n]) => n);
    $('lesson-count').textContent = le.questions.length ? `${qWord(le.questions.length)}: ${counts.map(([k, n]) => `${CFG.kinds[k]} ${n}`).join('، ')}` : '';
    const box = $('qs');
    box.innerHTML = '';
    le.questions.forEach((q, i) => box.appendChild(questionNode(le, q, i)));
  }
  function withMic(field) {
    if (!D || !D.supported) return;
    const wrap = document.createElement('span');
    wrap.className = 'eb-with-mic';
    field.replaceWith(wrap); wrap.appendChild(field);
    const b = D.micFor(field); if (b) wrap.appendChild(b);
  }
  function questionNode(le, q, i) {
    const li = document.createElement('li');
    li.className = `qb-q kind-${q.kind}`;
    li.innerHTML = `<div class="qb-q-top"><span class="qb-kind">${esc(CFG.kinds[q.kind])}</span>${q.by ? `<small class="muted qb-by">من: ${esc(q.by)}</small>` : ''}
      <select class="qb-level" aria-label="مستوى السؤال"><option value="">المستوى</option>${Object.entries(CFG.levels).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select>
      <div class="qb-mini"><button type="button" data-a="up" aria-label="نقل للأعلى">↑</button><button type="button" data-a="down" aria-label="نقل للأسفل">↓</button><button type="button" data-a="del" aria-label="حذف السؤال">×</button></div></div>
      <label class="qb-text"><span class="sr-only">نص السؤال ${i + 1}</span><textarea rows="2" maxlength="${L.text}" placeholder="${q.kind === 'tf' ? 'اكتب العبارة…' : 'اكتب السؤال…'}"></textarea></label>`;
    const ta = li.querySelector('textarea');
    ta.value = q.text || '';
    ta.oninput = () => { q.text = ta.value; save(); };
    withMic(ta);
    if (window.MathText) MathText.attach(ta);
    const lv = li.querySelector('.qb-level');
    lv.value = q.level || '';
    lv.onchange = () => { q.level = lv.value; save(); };
    const name = `qb-ans-${q.id}`;
    if (q.kind === 'mcq') {
      const box = document.createElement('div');
      box.className = 'qb-choices';
      q.choices.forEach((c, k) => {
        const row = document.createElement('div');
        row.className = 'qb-choice';
        row.innerHTML = `<label class="qb-right" title="الإجابة الصحيحة"><input type="radio" name="${name}"><span class="sr-only">الإجابة الصحيحة</span></label>
          <b aria-hidden="true">${LETTERS[k]})</b><input type="text" maxlength="${L.choice}" aria-label="الخيار ${LETTERS[k]}">${q.choices.length > 2 ? `<button type="button" class="eb-x sm" aria-label="حذف الخيار ${LETTERS[k]}">×</button>` : ''}`;
        const r = row.querySelector('input[type="radio"]'), t = row.querySelector('input[type="text"]');
        r.checked = q.answer === k;
        r.onchange = () => { q.answer = k; save(); };
        t.value = c || '';
        t.oninput = () => { q.choices[k] = t.value; save(); };
        if (window.MathText) MathText.attach(t);
        const x = row.querySelector('.eb-x');
        if (x) x.onclick = () => { q.choices.splice(k, 1); if (q.answer === k) q.answer = null; else if (q.answer > k) q.answer--; save(); renderLesson(); };
        box.appendChild(row);
      });
      if (q.choices.length < L.choices) {
        const add = document.createElement('button');
        add.type = 'button'; add.className = 'btn secondary sm'; add.textContent = '+ خيار';
        add.onclick = () => { q.choices.push(''); save(); renderLesson(); };
        box.appendChild(add);
      }
      const tip = document.createElement('p');
      tip.className = 'qb-tip'; tip.textContent = 'اختر الدائرة بجانب الإجابة الصحيحة (اختياري).';
      box.appendChild(tip);
      li.appendChild(box);
    } else if (q.kind === 'tf') {
      const box = document.createElement('div');
      box.className = 'qb-tf';
      box.innerHTML = `<span>الإجابة:</span><label><input type="radio" name="${name}" value="1"> صح</label><label><input type="radio" name="${name}" value="0"> خطأ</label>`;
      box.querySelectorAll('input').forEach(r => {
        r.checked = q.answer === (r.value === '1');
        r.onchange = () => { q.answer = r.value === '1'; save(); };
      });
      li.appendChild(box);
    } else {
      const box = document.createElement('div');
      box.className = 'qb-essay';
      box.innerHTML = `<label class="eb-lines">أسطر الإجابة <select>${Array.from({length: L.lines + 1}, (_, n) => `<option value="${n}">${n}</option>`).join('')}</select></label>
        <label class="qb-model">الإجابة النموذجية (اختياري)<textarea rows="1" maxlength="${L.text}"></textarea></label>`;
      const sel = box.querySelector('select'), m = box.querySelector('textarea');
      sel.value = String(q.lines ?? 3);
      sel.onchange = () => { q.lines = Number(sel.value); save(); };
      m.value = q.answer || '';
      m.oninput = () => { q.answer = m.value; save(); };
      if (window.MathText) MathText.attach(m);
      li.appendChild(box);
    }
    const a = k => li.querySelector(`.qb-q-top [data-a="${k}"]`);
    a('up').disabled = i === 0; a('down').disabled = i === le.questions.length - 1;
    a('up').onclick = () => { [le.questions[i - 1], le.questions[i]] = [le.questions[i], le.questions[i - 1]]; save(); renderLesson(); };
    a('down').onclick = () => { [le.questions[i + 1], le.questions[i]] = [le.questions[i], le.questions[i + 1]]; save(); renderLesson(); };
    a('del').onclick = async () => {
      if ((q.text || '').trim() && !await ask('حذف هذا السؤال من البنك؟', {title: 'حذف السؤال؟', ok: 'حذف', danger: true})) return;
      le.questions.splice(i, 1); save(); renderLesson(); renderTree();
    };
    return li;
  }
  document.querySelectorAll('[data-qb-add]').forEach(b => {
    b.onclick = () => {
      const [, le] = findLesson();
      if (!le) return;
      if (le.questions.length >= L.questions) return msg('ed-msg', `الحد ${L.questions} سؤال في الدرس.`, true);
      const kind = b.dataset.qbAdd;
      le.questions.push(kind === 'mcq' ? {id: rid(), kind, text: '', choices: ['', '', '', ''], answer: null, level: ''}
        : kind === 'tf' ? {id: rid(), kind, text: '', answer: null, level: ''} : {id: rid(), kind, text: '', lines: 3, answer: '', level: ''});
      renderLesson(); renderTree();
      const last = $('qs').lastElementChild;
      if (last) { last.scrollIntoView({behavior: 'smooth', block: 'center'}); last.querySelector('textarea').focus(); }
    };
  });
  $('voice-off').classList.toggle('hidden', !!(D && D.supported));
  if (window.MathText) MathText.pad($("math"));


  // ---------- the shared banks: «بنك منجزي» and «بنك المدرسة» (shared_bank.py) ----------
  const SRC = {public: 'بنك منجزي', school: 'بنك المدرسة'};
  const rich = t => window.MathText ? MathText.render(t) : esc(t);
  const shared = {open: false, data: null, src: 'public', unit: null, lesson: null, qs: []};
  const subUrl = () => `/profile/question-bank/subjects/${cur.id}`;
  function sharedBar() {
    const bar = $('shared-bar');
    if (!bar) return;
    if (cur.catalog) {
      bar.innerHTML = `<span class="muted">في المنهج: <b>${esc(cur.catalog_label)}</b></span>
        <button type="button" class="btn sm" id="qb-shared-open">أسئلة جاهزة لهذه المادة</button>
        <button type="button" class="btn ghost sm" id="qb-cat-change">تغيير</button>`;
      $('shared-open').onclick = sharedOpen;
      $('cat-change').onclick = () => catForm(true);
    } else catForm(false);
  }
  function catForm(changing) {
    const bar = $('shared-bar');
    const [g, sub] = (cur.catalog || ':').split(':');
    bar.innerHTML = `<span class="muted">${changing ? 'اختر الصف والمادة:' : 'اربط المادة بالمنهج لتظهر لك أسئلة جاهزة' + (CFG.in_school ? ' وأسئلة زملائك في المدرسة' : '') + ':'}</span>
      <select id="qb-link-grade" aria-label="الصف في المنهج"><option value="">— الصف —</option>${Object.entries(CAT.stages).map(([st, sl]) => `<optgroup label="${esc(sl)}">${
        Object.entries(CAT.grades).filter(([k]) => k[0] === st).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</optgroup>`).join('')}</select>
      <select id="qb-link-subject" aria-label="المادة في المنهج" disabled></select>
      <button type="button" class="btn sm" id="qb-link-save">ربط</button>${changing ? '<button type="button" class="btn ghost sm" id="qb-link-cancel">إلغاء</button>' : ''}`;
    $('link-grade').value = g || '';
    fillSubjects($('link-grade'), $('link-subject'), sub);
    $('link-grade').onchange = () => fillSubjects($('link-grade'), $('link-subject'));
    if (changing) $('link-cancel').onclick = sharedBar;
    $('link-save').onclick = async () => {
      const catalog = catOf($('link-grade'), $('link-subject'));
      if (!catalog) return msg('ed-msg', 'اختر الصف والمادة.', true);
      try {
        const r = await call(`${subUrl()}/catalog`, {method: 'PUT', json: {catalog}});
        cur.catalog = r.catalog; cur.catalog_label = r.catalog_label;
        const s = grade.subjects.find(x => x.id === cur.id); if (s) Object.assign(s, {catalog: r.catalog, catalog_label: r.catalog_label});
        msg('ed-msg', ''); sharedBar(); renderLesson(); sharedOpen();
      } catch (err) { msg('ed-msg', err.message, true); }
    };
  }
  function sharedClose() { shared.open = false; if ($('shared')) $('shared').classList.add('hidden'); }
  if ($('shared-close')) $('shared-close').onclick = sharedClose;
  async function sharedOpen() {
    try { shared.data = await call(`${subUrl()}/shared`); }
    catch (err) { return msg('ed-msg', err.message, true); }
    shared.open = true; shared.unit = shared.lesson = null; shared.qs = [];
    if (!shared.data.school && shared.src === 'school') shared.src = 'public';
    $('shared').classList.remove('hidden');
    sharedTree();
    $('shared').scrollIntoView({behavior: 'smooth', block: 'nearest'});
  }
  const countIn = units => (units || []).reduce((t, u) => t + u.lessons.reduce((a, l) => a + l.n, 0), 0);
  function sharedTree() {
    const d = shared.data;
    $('shared-src').innerHTML = Object.keys(SRC).filter(k => d[k]).map(k => `<button type="button" class="seg-btn${k === shared.src ? ' active' : ''}" data-src="${k}">${SRC[k]} <small>(${countIn(d[k][term])})</small></button>`).join('');
    $('shared-src').querySelectorAll('[data-src]').forEach(b => { b.onclick = () => { shared.src = b.dataset.src; shared.unit = shared.lesson = null; sharedTree(); }; });
    const units = d[shared.src]?.[term] || [];
    $('shared-tree').innerHTML = units.length ? units.map(u => `<div class="qb-shared-unit"><b>${esc(u.name)}</b><ul>${u.lessons.map(l =>
      `<li><button type="button" class="qb-lesson-btn${l.id === shared.lesson ? ' on' : ''}" data-u="${u.id}" data-l="${l.id}"><bdi>${esc(l.name)}</bdi><small>${l.n}</small></button></li>`).join('')}</ul></div>`).join('')
      : `<p class="muted">${shared.src === 'school' ? `لا أسئلة في بنك المدرسة لهذه المادة في ${esc(CFG.terms[term])} بعد. شارك دروسك بزر «شارك مع مدرستي» ليجدها زملاؤك.` : `لا أسئلة جاهزة لهذه المادة في ${esc(CFG.terms[term])} بعد؛ نضيفها تباعًا.`}</p>`;
    $('shared-tree').querySelectorAll('[data-l]').forEach(b => { b.onclick = () => sharedLesson(b.dataset.u, b.dataset.l); });
    if (!shared.lesson) $('shared-qs').innerHTML = units.length ? '<p class="muted">اختر درسًا لترى أسئلته وتضيفها لبنكك.</p>' : '';
  }
  async function sharedLesson(unitId, lessonId) {
    shared.unit = unitId; shared.lesson = lessonId;
    sharedTree();
    $('shared-qs').innerHTML = '<p class="muted">جارٍ التحميل…</p>';
    try { shared.qs = (await call(`${subUrl()}/shared/${shared.src}/${term}/${unitId}/${lessonId}`)).questions; }
    catch (err) { $('shared-qs').innerHTML = ''; return msg('ed-msg', err.message, true); }
    sharedQs();
  }
  function answerOf(q) {
    if (q.kind === 'mcq') return q.answer != null ? `${LETTERS[q.answer]}) ${q.choices[q.answer]}` : '';
    if (q.kind === 'tf') return q.answer == null ? '' : q.answer ? 'صح' : 'خطأ';
    return q.answer || '';
  }
  function sharedQs() {
    const mine = q => shared.src === 'school' && (CFG.head || (q.by && q.by === CFG.me));
    $('shared-qs').innerHTML = `<div class="row between"><label class="check"><input type="checkbox" id="qb-pick-all" checked> تحديد الكل (${shared.qs.length})</label>
      <span class="row"><button type="button" class="btn sm" id="qb-take">أضف المحدد لبنكي</button></span></div>
      <ol class="qb-shared-list">${shared.qs.map(q => `<li><label class="check"><input type="checkbox" data-pick="${q.id}" checked>
        <span><span class="qb-kind">${esc(CFG.kinds[q.kind])}</span> ${rich(q.text)}${q.kind === 'mcq' ? `<span class="qb-shared-choices">${q.choices.map((c, k) => `<span${k === q.answer ? ' class="ok"' : ''}>${LETTERS[k]}) ${rich(c)}</span>`).join('')}</span>` : ''}
        ${q.kind !== 'mcq' && answerOf(q) ? `<small class="muted">الإجابة: ${rich(answerOf(q))}</small>` : ''}${q.by ? `<small class="muted"> · من: ${esc(q.by)}</small>` : ''}</span></label>
        ${mine(q) ? `<button type="button" class="eb-x sm" data-drop="${q.id}" aria-label="حذف من بنك المدرسة">×</button>` : ''}</li>`).join('')}</ol>`;
    const boxes = () => [...$('shared-qs').querySelectorAll('[data-pick]')];
    $('pick-all').onchange = e => boxes().forEach(b => { b.checked = e.target.checked; });
    $('take').onclick = async () => {
      const ids = boxes().filter(b => b.checked).map(b => b.dataset.pick);
      if (!ids.length) return msg('ed-msg', 'حدد سؤالًا واحدًا على الأقل.', true);
      const btn = $('take'); btn.disabled = true;
      try {
        await flush();
        const r = await call(`${subUrl()}/take`, {method: 'POST', json: {src: shared.src, term, unit: shared.unit, lesson: shared.lesson, ids: ids.length === shared.qs.length ? undefined : ids}});
        cur.terms = r.subject.terms;
        const g = tree.find(x => x.id === cur.grade_id), i = g ? g.subjects.findIndex(x => x.id === cur.id) : -1;
        if (i >= 0) g.subjects[i] = {...g.subjects[i], counts: r.subject.counts};
        const name = shared.data[shared.src][term].flatMap(u => u.lessons).find(l => l.id === shared.lesson)?.name;
        const [, le] = (() => { for (const u of U()) for (const l of u.lessons) if (l.name === name) return [u, l]; return [null, null]; })();
        if (le) lessonId = le.id;
        termCounts(); renderTree(); renderLesson();
        msg('ed-msg', r.added ? `أُضيف ${qWord(r.added)} إلى بنكك في «${name || 'الدرس'}». تقدر تعدّلها كما تشاء.` : 'هذه الأسئلة موجودة في بنكك من قبل.');
      } catch (err) { msg('ed-msg', err.message, true); }
      finally { btn.disabled = false; }
    };
    $('shared-qs').querySelectorAll('[data-drop]').forEach(b => { b.onclick = async () => {
      if (!await ask('حذف هذا السؤال من بنك المدرسة؟ يبقى في بنوك من أضافه منهم.', {title: 'حذف من بنك المدرسة؟', ok: 'حذف', danger: true})) return;
      try {
        await call(`${subUrl()}/shared/school/${term}/${b.dataset.drop}`, {method: 'DELETE'});
        shared.data = await call(`${subUrl()}/shared`);
        const still = shared.data.school[term].some(u => u.lessons.some(l => l.id === shared.lesson));
        if (still) sharedLesson(shared.unit, shared.lesson); else { shared.lesson = null; sharedTree(); }
      } catch (err) { msg('ed-msg', err.message, true); }
    }; });
  }
  if ($('share')) $('share').onclick = async () => {
    const [u, le] = findLesson();
    if (!le) return;
    if (!await ask(`مشاركة أسئلة «${le.name}» (${qWord(le.questions.length)}) مع معلمي مدرستك في «${cur.catalog_label}»؟ يظهر اسمك عليها، ويقدرون نسخها لبنوكهم.`, {title: 'مشاركة مع المدرسة؟', ok: 'شارك'})) return;
    try {
      await flush();
      const r = await call(`${subUrl()}/share`, {method: 'POST', json: {term, unit: u.id, lesson: le.id}});
      msg('ed-msg', r.added ? `أُضيف إلى بنك المدرسة: ${qWord(r.added)}، باسمك.` : 'أسئلة هذا الدرس موجودة في بنك المدرسة من قبل.');
      if (shared.open) sharedOpen();
    } catch (err) { msg('ed-msg', err.message, true); }
  };

  // ---------- the subject's name, deleting it ----------
  $('subject-rename').onclick = async () => {
    const name = await inlineName($('subject-rename').closest('.qb-view-head'), {value: cur.name, label: 'الاسم الجديد للمادة', max: L.name});
    if (!name || name === cur.name) return;
    try {
      await flush();
      await call(`/profile/question-bank/subjects/${cur.id}`, {method: 'PUT', json: {name}});
      cur.name = name;
      const s = grade.subjects.find(x => x.id === cur.id); if (s) s.name = name;
      $('ed-h').innerHTML = `<bdi>${esc(name)}</bdi>`; view('editor');
    } catch (err) { msg('ed-msg', err.message, true); }
  };
  $('subject-delete').onclick = async () => {
    const n = Object.values(cur.terms).reduce((t, x) => t + x.units.reduce((a, u) => a + u.lessons.reduce((s, l) => s + l.questions.length, 0), 0), 0);
    if (!await ask(`حذف مادة «${cur.name}» من «${grade.name}» بكل وحداتها و${qWord(n)}؟ لا يمكن التراجع.`, {title: 'حذف المادة؟', ok: 'حذف', danger: true})) return;
    clearTimeout(timer); timer = null;
    try {
      await call(`/profile/question-bank/subjects/${cur.id}`, {method: 'DELETE'});
      grade.subjects = grade.subjects.filter(s => s.id !== cur.id);
      showGrade(grade);
    } catch (err) { msg('ed-msg', err.message, true); }
  };
  $('voice-off').classList.toggle('hidden', !!(D && D.supported));

  $('back').onclick = () => { const up = current === 'tool' && toolKey.startsWith('games-') ? 'games' : PARENT[current]; if (up) goTo(up); };

  async function route() {
    const t = location.hash.match(/^#(schedule|calendar)$/);
    tab = t ? t[1] : 'grades';
    const g = location.hash.match(/^#g(\d+)(?:-([\w-]+))?$/), s = location.hash.match(/^#s(\d+)$/);
    if (s) {
      const sid = Number(s[1]), owner = tree.find(x => x.subjects.some(y => y.id === sid));
      if (owner) { grade = owner; return openSubject(sid); }
    }
    const found = g && tree.find(x => x.id === Number(g[1]));
    if (!found) return showGrades();
    grade = found;
    if (g[2] && HUB.some(h => h.k === g[2].split('-')[0])) await openTool(g[2]); else showHub(found);
  }
  window.addEventListener('popstate', async () => {
    await flush(); if (window.ClassTools) await ClassTools.leave();
    routing = true;
    try { await route(); } finally { routing = false; }
  });
  $('tabs').addEventListener('click', e => {
    const a = e.target.closest('[data-tab]'); if (!a) return;
    e.preventDefault();
    if (a.dataset.tab === tab) return;
    showTab(a.dataset.tab); mark(tab === 'grades' ? '' : '#' + tab);
  });
  load().then(route).finally(() => { routing = false; });
})();
