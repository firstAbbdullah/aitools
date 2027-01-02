(() => {
  const TOOL = 'curriculum_planner';
  const KEY = 'cp-draft-v1';
  const DAYS = ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس'];
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const FIELDS = ['subject', 'stage', 'teacher', 'organization', 'term', 'title', 'start', 'weeks', 'calendar'];
  const maxWeeks = () => +$('cp-weeks').max || 30;
  const state = {file: null, logo: null, grid: [], cal: null, lessons: [], dragFrom: null, days: [0, 1, 2, 3, 4]};
  // the subject's teaching days: the grid keeps five days per week, only these are shown, moved and exported
  const cleanDays = v => { const d = [...new Set((Array.isArray(v) ? v : []).map(Number))].filter(x => x >= 0 && x < 5).sort(); return d.length ? d : [0, 1, 2, 3, 4]; };
  const ND = () => state.days.length;

  function nextSunday() {
    const d = new Date();
    d.setDate(d.getDate() + (7 - d.getDay()) % 7);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  }
  function weekCount() { return Math.max(1, Math.min(maxWeeks(), parseInt($('cp-weeks').value, 10) || 10)); }

  function save() {
    try {
      const fields = Object.fromEntries(FIELDS.map(f => [f, $('cp-' + f).value]));
      localStorage.setItem(KEY, JSON.stringify({fields, grid: state.grid, lessons: state.lessons, days: state.days}));
    } catch (_) { /* storage unavailable */ }
  }
  function restore() {
    try {
      const d = JSON.parse(localStorage.getItem(KEY) || 'null');
      if (!d) return false;
      FIELDS.forEach(f => { if (d.fields?.[f] != null && d.fields[f] !== '') $('cp-' + f).value = d.fields[f]; });
      state.grid = Array.isArray(d.grid) ? d.grid.map(w => DAYS.map((_, i) => String(w?.[i] ?? ''))) : [];
      state.lessons = Array.isArray(d.lessons) ? d.lessons : [];
      state.days = cleanDays(d.days);
      return true;
    } catch (_) { return false; }
  }

  function resizeGrid() {
    const n = weekCount();
    while (state.grid.length < n) state.grid.push(['', '', '', '', '']);
    const dropped = state.grid.slice(n).some(w => w.some(Boolean));
    if (dropped && !confirm('تقليل عدد الأسابيع سيحذف الدروس المكتوبة في الأسابيع الأخيرة. هل تريد المتابعة؟')) {
      $('cp-weeks').value = state.grid.length;
      return false;
    }
    state.grid.length = n;
    return true;
  }

  let timer = null, seq = 0;
  function refreshDates() {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const my = ++seq;
      const body = {start_date: $('cp-start').value, weeks: weekCount(), calendar: $('cp-calendar').value};
      try {
        const res = await fetch(`/tools/${TOOL}/action/weeks`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
        const data = await res.json().catch(() => ({}));
        if (my !== seq) return;
        if (!res.ok) throw new Error(data.detail || 'تعذر حساب تواريخ الأسابيع');
        state.cal = data;
        $('cp-notes').innerHTML = (data.notes || []).map(n => `<div class="alert">${esc(n)}</div>`).join('');
      } catch (err) {
        if (my !== seq) return;
        state.cal = null;
        $('cp-notes').innerHTML = `<div class="alert error">${esc(err.message)}</div>`;
      }
      renderGrid();
    }, 250);
  }

  // the week that holds today (Sunday to the Saturday after), and the review classes, drawn apart
  const isoToday = () => { const t = new Date(); return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`; };
  function isThisWeek(wk, today) {
    if (!wk.start_iso || !wk.end_iso) return false;
    const end = new Date(`${wk.end_iso}T12:00:00`);
    end.setDate(end.getDate() + 2);
    return today >= wk.start_iso && today <= end.toISOString().slice(0, 10);
  }
  const isReview = t => /^\s*مراجعة(?:\s|$)/.test(t || '');
  function renderGrid() {
    const weeks = state.cal?.weeks || [];
    const today = isoToday();
    $('cp-grid').innerHTML = state.grid.map((row, w) => {
      const wk = weeks[w];
      const dates = wk ? `<small class="cp-wk-dates">من ${esc(wk.start)}<br>إلى ${esc(wk.end)}</small>` : '';
      const now = wk && isThisWeek(wk, today);
      const days = state.days.map((d, k) => [row[d], d, k]).map(([txt, d, k]) => `
        <div class="cp-day">
          <div class="cp-day-head">${DAYS[d]}${wk ? `<small>${esc(wk.days[d])}</small>` : ''}${wk?.off?.[d] ? `<small class="cp-off-tag">${esc(wk.off[d])}</small>` : ''}</div>
          <div class="cp-cell${wk?.off?.[d] ? ' cp-off' : ''}${isReview(txt) ? ' cp-rev' : ''}" data-i="${w * ND() + k}">
            <textarea rows="3" placeholder="—" aria-label="${esc(`${wk?.label || 'الأسبوع ' + (w + 1)} - ${DAYS[d]}`)}">${esc(txt)}</textarea>
            <button type="button" class="cp-handle" draggable="true" title="اسحب لتبديل الخانة">⠿</button>
            <button type="button" class="cp-insert" title="إدراج يوم فارغ هنا وإزاحة ما بعده">⤵</button>
          </div>
        </div>`).join('');
      const label = wk?.label || 'الأسبوع ' + (w + 1);
      return `<div class="cp-week${now ? ' cp-now' : ''}"><div class="cp-week-head" role="heading" aria-level="4" aria-label="${esc(label + (now ? '، هذا الأسبوع' : ''))}">
        <span class="cp-wk-k" aria-hidden="true">الأسبوع</span><span class="cp-wk-n" aria-hidden="true">${w + 1}</span>${dates}${now ? '<span class="cp-wk-now" aria-hidden="true">هذا الأسبوع</span>' : ''}</div>
        <div class="cp-days" style="--cp-n:${ND()}">${days}</div></div>`;
    }).join('');
    renderSum();
  }
  function renderSum() {
    const weeks = state.cal?.weeks || [];
    const n = state.grid.length * ND();
    const off = weeks.slice(0, state.grid.length).reduce((a, w) => a + state.days.filter(d => w.off?.[d]).length, 0);
    const per = ND() === 1 ? 'يوم واحد' : ND() === 2 ? 'يومين' : `${ND()} أيام`;
    $('cp-sum').innerHTML = `<strong>${n}</strong> حصة في الفصل (${per} × ${state.grid.length} أسبوع${off ? `، بعد خصم الإجازات: <b>${n - off}</b>` : ''})`;
    document.querySelectorAll('#cp-days input').forEach(x => { x.checked = state.days.includes(+x.value); });
    if (!$('cp-pane-paste').hidden) pasteSummary();  // the classes the typed lessons will share
  }

  // the teaching-day cells in order, week by week; the other days keep what they had
  const flat = () => state.grid.flatMap(row => state.days.map(d => row[d]));
  function setFlat(cells) {
    const nd = ND(), old = state.grid;
    state.grid = [];
    for (let i = 0; i < cells.length; i += nd) {
      const row = old[i / nd] ? [...old[i / nd]] : ['', '', '', '', ''];
      state.days.forEach((d, k) => { row[d] = cells[i + k] ?? ''; });
      state.grid.push(row);
    }
  }
  const cellAt = i => [Math.floor(i / ND()), state.days[i % ND()]];

  const grid = $('cp-grid');
  grid.addEventListener('input', e => {
    const cell = e.target.closest('.cp-cell');
    if (!cell || e.target.tagName !== 'TEXTAREA') return;
    cell.classList.toggle('cp-rev', isReview(e.target.value));
    const [w, d] = cellAt(+cell.dataset.i);
    state.grid[w][d] = e.target.value.slice(0, 300);
    save();
  });
  grid.addEventListener('click', e => {
    const btn = e.target.closest('.cp-insert');
    if (!btn) return;
    const i = +btn.closest('.cp-cell').dataset.i;
    const cells = flat();
    let j = cells.indexOf('', i);
    if (j === -1) {
      if (state.grid.length >= maxWeeks()) return alert('لا توجد خانة فارغة بعد هذا اليوم لإزاحة الدروس إليها.');
      cells.push(...Array(ND()).fill(''));
      j = cells.indexOf('', i);
      $('cp-weeks').value = cells.length / ND();
    }
    cells.splice(j, 1);
    cells.splice(i, 0, '');
    setFlat(cells);
    save();
    if (state.grid.length !== (state.cal?.weeks || []).length) refreshDates(); else renderGrid();
  });
  grid.addEventListener('dragstart', e => {
    const cell = e.target.closest('.cp-cell');
    if (!cell) return;
    state.dragFrom = +cell.dataset.i;
    cell.classList.add('dragging');
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', String(state.dragFrom));
  });
  grid.addEventListener('dragend', () => {
    state.dragFrom = null;
    grid.querySelectorAll('.dragging,.drag-over').forEach(el => el.classList.remove('dragging', 'drag-over'));
  });
  grid.addEventListener('dragover', e => {
    const cell = e.target.closest('.cp-cell');
    if (!cell || state.dragFrom == null) return;
    e.preventDefault();
    grid.querySelectorAll('.drag-over').forEach(el => el !== cell && el.classList.remove('drag-over'));
    cell.classList.add('drag-over');
  });
  grid.addEventListener('drop', e => {
    const cell = e.target.closest('.cp-cell');
    if (!cell || state.dragFrom == null) return;
    e.preventDefault();
    const a = state.dragFrom, b = +cell.dataset.i;
    if (a !== b) {
      const cells = flat();
      [cells[a], cells[b]] = [cells[b], cells[a]];
      setFlat(cells);
      save();
      renderGrid();
    }
    state.dragFrom = null;
  });

  FIELDS.filter(f => !['start', 'weeks', 'calendar'].includes(f)).forEach(f => $('cp-' + f).addEventListener('input', save));
  $('cp-start').addEventListener('change', () => { save(); refreshDates(); });
  $('cp-calendar').addEventListener('change', () => { save(); refreshDates(); });
  $('cp-weeks').addEventListener('change', () => { if (resizeGrid()) { save(); } refreshDates(); });
  // التقويم الدراسي: a term sets the first Sunday and the number of school weeks (holiday weeks are skipped by the server)
  (async () => {
    const pick = $('cp-term-pick');
    try {
      const cal = await (await fetch('/api/school-calendar')).json();
      cal.terms.forEach((t, i) => { pick.insertAdjacentHTML('beforeend', `<option value="${i}">${esc(t.name)} — ${esc(cal.year)}</option>`); });
      pick.onchange = () => {
        const t = cal.terms[+pick.value]; if (!t) return;
        $('cp-start').value = t.start;
        $('cp-weeks').value = Math.min(maxWeeks(), t.weeks.length);
        if (!$('cp-term').value) $('cp-term').value = t.name;
        if (resizeGrid()) save();
        refreshDates();
      };
    } catch (_) { pick.closest('label').remove(); }
  })();
  // lessons written on a holiday move to the next school day, the rest shifting with them
  function avoidOff() {
    const weeks = state.cal?.weeks || [];
    const off = i => { const [w, d] = cellAt(i); return !!weeks[w]?.off?.[d]; };
    const cells = flat();
    let moved = 0;
    for (let i = 0; i < cells.length; i++) {
      if (off(i) && cells[i]) { cells.splice(i, 0, ''); moved++; }
    }
    while (cells.length > state.grid.length * ND() && !cells[cells.length - 1]) cells.pop();
    if (cells.length > maxWeeks() * ND()) { alert('لا تتسع الأسابيع لإزاحة الدروس؛ زد عدد الأسابيع أو احذف بعض الدروس.'); return; }
    while (cells.length % ND()) cells.push('');
    setFlat(cells);
    $('cp-weeks').value = state.grid.length;
    save(); refreshDates();
    if (window.platformToast) window.platformToast(moved ? `نُقلت ${moved} خانة عن أيام الإجازة.` : 'لا توجد دروس في أيام الإجازة.');
  }
  const avoidBtn = document.createElement('button');
  avoidBtn.type = 'button'; avoidBtn.className = 'btn ghost sm'; avoidBtn.id = 'cp-avoid'; avoidBtn.textContent = 'إزاحة الدروس عن الإجازات';
  avoidBtn.onclick = avoidOff;
  $('cp-clear').after(avoidBtn);
  $('cp-clear').onclick = () => {
    if (!confirm('سيتم تفريغ جميع خانات الجدول. هل تريد المتابعة؟')) return;
    state.grid = state.grid.map(() => ['', '', '', '', '']);
    save();
    renderGrid();
  };

  // ----- PDF import -----
  const drop = $('cp-drop'), input = $('cp-file');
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
    $('cp-file-list').innerHTML = `<li>${esc(f.name)} <button title="إزالة">✕</button></li>`;
    $('cp-file-list').querySelector('button').onclick = () => { state.file = null; $('cp-file-list').innerHTML = ''; $('cp-run').disabled = true; };
    $('cp-run').disabled = false;
  }
  function showError(msg) { $('cp-error').innerHTML = msg ? `<div class="alert error">${esc(msg)}</div>` : ''; }
  function busy(btn, on, text) {
    btn.disabled = on;
    if (on) { btn.dataset.html = btn.innerHTML; btn.innerHTML = `<span class="spinner"></span> ${text}`; }
    else if (btn.dataset.html) btn.innerHTML = btn.dataset.html;
  }
  const hasContent = () => state.grid.some(w => w.some(Boolean));

  $('cp-run').onclick = async () => {
    showError('');
    const s = +$('cp-from').value || 0, e = +$('cp-to').value || 0;
    if (s && e && e < s) return showError('صفحة النهاية يجب أن تكون بعد صفحة البداية');
    if (hasContent() && !confirm('سيتم استبدال محتوى الجدول الحالي بالدروس المستخرجة. هل تريد المتابعة؟')) return;
    const fd = new FormData();
    fd.append('files', state.file);
    fd.append('start_page', $('cp-from').value);
    fd.append('end_page', $('cp-to').value);
    fd.append('weeks', weekCount());
    fd.append('days_per_lesson', $('cp-dpl').value);
    fd.append('days', state.days.join(','));
    fd.append('review', $('cp-review').checked ? '1' : '0');
    busy($('cp-run'), true, 'جارٍ قراءة الملف...');
    $('cp-status').textContent = 'قد تستغرق القراءة دقيقة إذا كانت الصفحات مصوّرة.';
    try {
      const res = await fetch(`/tools/${TOOL}/process`, {method: 'POST', body: fd});
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || 'تعذر استخراج الدروس');
      state.lessons = body.lessons || [];
      state.source = body.source || '';
      state.grid = (body.grid || []).map(w => DAYS.map((_, i) => String(w?.[i] ?? '')));
      $('cp-weeks').value = state.grid.length || weekCount();
      if (state.lessons.length) distributeNow();  // here the holidays of the calendar are known: none gets a lesson
      $('cp-warnings').innerHTML = (body.warnings || []).map(w => `<div class="alert">${esc(w)}</div>`).join('');
      renderLessons();
      save();
      refreshDates();
      $('cp-plan').scrollIntoView({behavior: 'smooth'});
    } catch (err) { showError(err.message); }
    finally { busy($('cp-run'), false); $('cp-status').textContent = ''; }
  };

  // the text read from the file beside the lessons found in it: lines that became lessons or units are marked
  const fold = v => String(v || '').replace(/[\u064B-\u065F\u0670\u0640]/g, '').replace(/[أإآٱ]/g, 'ا').replace(/ى/g, 'ي')
    .replace(/ة/g, 'ه').replace(/\s+/g, ' ').trim().toLowerCase();
  function renderSource() {
    const box = $('cp-source'), cmp = $('cp-cmp');
    const lines = String(state.source || '').split('\n');
    const lessons = state.lessons.map(l => fold(l.title)), units = [...new Set(state.lessons.map(l => l.unit).filter(Boolean))].map(fold);
    const found = new Map();
    box.innerHTML = state.source ? lines.map((line, i) => {
      const page = line.match(/^\[صفحة (\d+)\]$/);
      if (page) return `<div class="cp-src-page">صفحة ${page[1]}</div>`;
      if (!line.trim()) return '<div class="cp-src-gap"></div>';
      const f = fold(line);
      const li = lessons.findIndex((t, k) => t && !found.has(k) && f.includes(t));
      if (li >= 0) found.set(li, i);
      const kind = li >= 0 ? 'lesson' : units.some(u => u && f.includes(u)) ? 'unit' : '';
      return `<div class="cp-src-line${kind ? ' hit-' + kind : ''}" data-line="${i}" dir="auto">${esc(line)}</div>`;
    }).join('') : '<p class="muted">يظهر هنا النص المقروء من الملف بعد سحب الدروس منه.</p>';
    state.sourceAt = found;
    $('cp-source-note').textContent = state.source ? `— ${found.size} من ${state.lessons.length} درسًا مُعلَّمة` : '';
    const wasEmpty = cmp.classList.contains('no-source') || !cmp.dataset.ready;
    cmp.classList.toggle('no-source', !state.source);
    cmp.dataset.ready = '1';
    if (!state.source) { cmp.dataset.view = 'b'; window.PlatformCompare?.setView(cmp, 'b'); }  // compare.js may load later
    else if (wasEmpty || cmp.dataset.auto) { cmp.dataset.auto = '1'; window.PlatformCompare?.setView(cmp, 'split'); }  // phones: setView shows the lessons
  }
  function renderLessons() {
    $('cp-lessons').classList.toggle('hidden', !state.lessons.length);
    $('cp-count').textContent = state.lessons.length;
    let unit = null;
    $('cp-lesson-list').innerHTML = state.lessons.map((l, i) => {
      const head = l.unit && l.unit !== unit ? `<small>${esc(l.unit)}: </small>` : '';
      unit = l.unit;
      return `<li data-i="${i}">${head}${state.source ? `<button type="button" class="cp-src-link" data-src="${i}">${esc(l.title)}</button>` : esc(l.title)}</li>`;
    }).join('');
    renderSource();
  }
  $('cp-lesson-list').addEventListener('click', e => {
    const b = e.target.closest('[data-src]');
    if (!b) return;
    const at = state.sourceAt?.get(+b.dataset.src);
    const line = at == null ? null : $('cp-source').querySelector(`[data-line="${at}"]`);
    if (!line) return window.platformToast?.('لم يُعثر على هذا الدرس بالنص نفسه في المصدر (ربما نُظّف عنوانه).', 'warn');
    const cmp = $('cp-cmp');
    if (cmp.dataset.view === 'b') window.PlatformCompare?.setView(cmp, 'a', true);
    $('cp-source').querySelectorAll('.flash').forEach(x => x.classList.remove('flash'));
    line.classList.add('flash');
    $('cp-source').scrollTop = Math.max(0, line.offsetTop - 40);
  });

  // ----- the lessons typed or pasted, one a line; a line with «الوحدة …» or «الفصل …» heads the lessons under it
  const PASTE_KEY = KEY + ':paste';
  const UNIT_LINE = /^(?:ال)?(?:وحد[ةه]|فصل|باب)(?:\s|[:：\-–]|$)/;
  function parsePaste(text) {
    const out = [];
    let unit = '';
    String(text || '').split(/\r?\n/).forEach(raw => {
      const line = raw.replace(/^\s*(?:[•·▪◦●○■□*\-–—]+|\(?[0-9٠-٩]{1,3}[).\-–:]\s*|[0-9٠-٩]{1,3}\s+)/, '').replace(/\s+/g, ' ').trim().slice(0, 300);
      if (!line) return;
      if (UNIT_LINE.test(fold(line))) { unit = line; return; }
      if (out.length < 300) out.push({title: line, unit});
    });
    return out;
  }
  const count = (n, one, two, few, many) => n === 1 ? one : n === 2 ? two : n <= 10 ? `${n} ${few}` : `${n} ${many}`;
  function openSlots() {
    const weeks = state.cal?.weeks || [];
    let n = 0;
    for (let w = 0; w < weekCount(); w++) state.days.forEach(d => { if (!weeks[w]?.off?.[d]) n++; });
    return n;
  }
  function pasteSummary() {
    const list = parsePaste($('cp-paste').value);
    const units = new Set(list.map(l => l.unit).filter(Boolean)).size;
    $('cp-paste-run').disabled = !list.length;
    if (!list.length) { $('cp-paste-sum').textContent = ''; return; }
    const review = units && $('cp-review').checked ? '، مع حصة مراجعة بعد كل وحدة' : '';
    $('cp-paste-sum').innerHTML = `<b>${count(list.length, 'درس واحد', 'درسان', 'دروس', 'درسًا')}</b>` +
      (units ? ` في ${count(units, 'وحدة واحدة', 'وحدتين', 'وحدات', 'وحدة')}` : '') +
      ` — تتوزع على ${openSlots()} حصة${review}`;
  }
  function showSource(src) {
    const paste = src === 'paste';
    document.querySelectorAll('[data-cp-src]').forEach(b => {
      const on = b.dataset.cpSrc === src;
      b.classList.toggle('active', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    $('cp-pane-paste').hidden = !paste;
    $('cp-pane-pdf').hidden = paste;
    $('cp-import').classList.toggle('src-paste', paste);
    $('cp-paste-run').classList.toggle('hidden', !paste);
    try { localStorage.setItem(PASTE_KEY + ':tab', src); } catch (_) { /* storage unavailable */ }
    if (paste) pasteSummary();
  }
  document.querySelectorAll('[data-cp-src]').forEach(b => b.addEventListener('click', () => showSource(b.dataset.cpSrc)));
  $('cp-paste').addEventListener('input', () => {
    pasteSummary();
    try { localStorage.setItem(PASTE_KEY, $('cp-paste').value); } catch (_) { /* storage unavailable */ }
  });
  $('cp-review').addEventListener('change', () => { if (!$('cp-pane-paste').hidden) pasteSummary(); });
  $('cp-paste-run').onclick = () => {
    const list = parsePaste($('cp-paste').value);
    if (!list.length) return;
    if (hasContent() && !confirm('سيتم استبدال محتوى الجدول الحالي بالدروس المكتوبة. هل تريد المتابعة؟')) return;
    showError('');
    state.lessons = list;
    state.source = '';
    renderLessons();
    distributeNow();
    $('cp-plan').scrollIntoView({behavior: 'smooth'});
  };
  try {
    $('cp-paste').value = localStorage.getItem(PASTE_KEY) || '';
    if (localStorage.getItem(PASTE_KEY + ':tab') === 'paste') showSource('paste');
  } catch (_) { /* storage unavailable */ }

  $('cp-redistribute').onclick = () => {
    if (!state.lessons.length) return;
    if (hasContent() && !confirm('سيتم إعادة توزيع الدروس المستخرجة واستبدال تعديلاتك على الجدول. هل تريد المتابعة؟')) return;
    distributeNow();
  };
  // the same order as curriculum_planner.sequence: 0 = spread over every class of the term, and a review class
  // after the last lesson of each unit when asked and when there is room
  const reviewTitle = u => 'مراجعة ' + String(u).trim().split(/\s*[:：]\s*/)[0].slice(0, 60);
  function lessonSequence(slots, want) {
    const L = state.lessons, n = L.length;
    let ends = $('cp-review').checked ? L.map((l, i) => l.unit && (i + 1 === n || L[i + 1].unit !== l.unit) ? i : -1).filter(i => i >= 0) : [];
    if (n + ends.length > slots) ends = [];
    const free = Math.max(n, slots - ends.length);
    const counts = want <= 0
      ? L.map((_, i) => Math.floor(free / n) + (i < free % n ? 1 : 0))
      : L.map(() => Math.max(1, Math.min(want, Math.floor(free / n))));
    return L.flatMap((l, i) => [...Array(counts[i]).fill(l.title), ...(ends.includes(i) ? [reviewTitle(l.unit)] : [])]);
  }
  function distributeNow() {
    const all = weekCount() * ND();
    const weeks = state.cal?.weeks || [];
    // classes on a holiday of the calendar stay empty
    const open = [...Array(all).keys()].filter(i => !weeks[Math.floor(i / ND())]?.off?.[state.days[i % ND()]]);
    const slots = open.length || all;
    const want = +$('cp-dpl').value || 0;
    const seqList = lessonSequence(slots, want >= 5 ? ND() : want);
    $('cp-warnings').innerHTML = '';
    const cells = Array(all).fill('');
    const at = k => (open.length ? open[k] : k);
    if (seqList.length <= slots) seqList.forEach((t, i) => { cells[at(i)] = t; });
    else {
      const base = Math.floor(seqList.length / slots), extra = seqList.length % slots;
      let pos = 0;
      for (let i = 0; i < slots; i++) {
        const take = base + (i < extra ? 1 : 0);
        cells[at(i)] = [...new Set(seqList.slice(pos, pos + take))].join('\n');
        pos += take;
      }
      $('cp-warnings').innerHTML = '<div class="alert">عدد الدروس أكبر من الحصص المتاحة، فتم وضع أكثر من درس في بعض الحصص.</div>';
    }
    state.grid = state.grid.map(() => ['', '', '', '', '']);
    setFlat(cells);
    save();
    renderGrid();
  }

  // ----- logo & export -----
  $('cp-logo-btn').onclick = () => $('cp-logo').click();
  $('cp-logo').onchange = () => {
    const f = $('cp-logo').files[0];
    if (!f) return;
    if (f.size > 5 * 1048576) return alert('حجم الشعار يجب ألا يتجاوز 5 ميجابايت');
    const r = new FileReader();
    r.onload = () => { state.logo = r.result; $('cp-logo-preview').src = r.result; toggleLogo(true); };
    r.readAsDataURL(f);
  };
  $('cp-logo-clear').onclick = () => { state.logo = null; $('cp-logo').value = ''; toggleLogo(false); };
  function toggleLogo(on) { $('cp-logo-preview').classList.toggle('hidden', !on); $('cp-logo-clear').classList.toggle('hidden', !on); }
  // signed-in users: start with the logo saved in their profile (still replaceable or removable here)
  document.addEventListener('profile:logo', e => { if (!state.logo) { state.logo = e.detail; $('cp-logo-preview').src = e.detail; toggleLogo(true); } });

  document.querySelectorAll('[data-cp-export]').forEach(btn => btn.onclick = async () => {
    const fmt = btn.dataset.cpExport;
    if (!$('cp-start').value) return alert('يرجى تحديد تاريخ بداية الأسبوع الأول');
    const header = {subject: $('cp-subject').value, stage: $('cp-stage').value, teacher: $('cp-teacher').value,
      organization: $('cp-organization').value,
      term: $('cp-term').value, title: $('cp-title').value, start_date: $('cp-start').value,
      weeks: weekCount(), calendar: $('cp-calendar').value, days: state.days};
    busy(btn, true, 'جارٍ التجهيز...');
    try {
      const res = await fetch(`/tools/${TOOL}/export/${fmt}`, {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({header, grid: state.grid, logo: state.logo})});
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || 'تعذر تجهيز الملف');
      const blob = await res.blob();
      const name = (res.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/)?.[1] || `curriculum-plan.${fmt}`;
      const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(blob), download: name});
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    } catch (err) { alert(err.message); }
    finally { busy(btn, false); }
  });

  // choosing the teaching days: lessons already written stay on their days; days taken off keep theirs, hidden
  $('cp-days').addEventListener('change', e => {
    const picked = [...document.querySelectorAll('#cp-days input:checked')].map(x => +x.value);
    if (!picked.length) { e.target.checked = true; return window.platformToast?.('اختر يومًا واحدًا على الأقل.', 'warn'); }
    state.days = cleanDays(picked);
    save(); renderGrid();
  });
  document.querySelectorAll('[data-cp-days]').forEach(b => b.onclick = () => {
    state.days = b.dataset.cpDays === 'all' ? [0, 1, 2, 3, 4] : [state.days[0]];
    save(); renderGrid();
  });

  if (!restore()) $('cp-weeks').value = $('cp-weeks').value || 10;
  if (!$('cp-start').value) $('cp-start').value = nextSunday();
  state.grid.length = Math.min(state.grid.length, weekCount());
  resizeGrid();
  renderLessons();
  renderGrid();
  window.onToolOpen(TOOL, () => { if (!state.cal) refreshDates(); });

  // lessons sent from «صفوفي» (a subject's units and lessons in the question bank)
  try {
    const h = JSON.parse(sessionStorage.getItem('cp-handoff') || 'null');
    sessionStorage.removeItem('cp-handoff');
    if (h && Array.isArray(h.lessons) && h.lessons.length
        && (!hasContent() || confirm('سيتم وضع دروس المادة من بنك الأسئلة في الجدول بدل محتواه الحالي. هل تريد المتابعة؟'))) {
      $('cp-subject').value = String(h.subject || '').slice(0, 150);
      $('cp-stage').value = String(h.stage || '').slice(0, 150);
      $('cp-term').value = String(h.term || '').slice(0, 150);
      state.lessons = h.lessons.slice(0, 300).map(l => ({title: String(l.title || '').slice(0, 300), unit: String(l.unit || '').slice(0, 300)}));
      state.source = '';
      $('cp-warnings').innerHTML = '';
      renderLessons();
      distributeNow();
      refreshDates();
      setTimeout(() => $('cp-plan')?.scrollIntoView({behavior: 'smooth'}), 400);
    }
  } catch (_) { /* nothing sent */ }

  // drafts, reopening from "ملفاتي" and quick preview (workflow.js)
  const header = () => ({subject: $('cp-subject').value, stage: $('cp-stage').value, teacher: $('cp-teacher').value,
    organization: $('cp-organization').value, term: $('cp-term').value, title: $('cp-title').value,
    start_date: $('cp-start').value, weeks: weekCount(), calendar: $('cp-calendar').value, days: state.days});
  (window.WORK_TOOLS = window.WORK_TOOLS || []).push({
    id: TOOL, formats: ['pdf', 'xlsx'],
    title: () => $('cp-title').value.trim() || $('cp-subject').value.trim(),
    collect: () => (state.grid.some(w => w.some(Boolean)) || $('cp-subject').value.trim()
      ? {header: header(), grid: state.grid, lessons: state.lessons, logo: state.logo} : null),
    apply: d => {
      const h = d.header || {};
      const map = {subject: 'subject', stage: 'stage', teacher: 'teacher', organization: 'organization', term: 'term',
        title: 'title', start_date: 'start', calendar: 'calendar'};
      Object.entries(map).forEach(([k, id]) => { if (h[k] != null && h[k] !== '') $('cp-' + id).value = h[k]; });
      state.grid = (Array.isArray(d.grid) ? d.grid : []).map(w => DAYS.map((_, i) => String(w?.[i] ?? '')));
      state.lessons = Array.isArray(d.lessons) ? d.lessons : [];
      state.days = cleanDays(h.days);
      $('cp-weeks').value = Math.max(1, Math.min(maxWeeks(), state.grid.length || +h.weeks || 10));
      resizeGrid();
      save();
      renderLessons();
      renderGrid();
      refreshDates();
    },
  });
})();
